"""Turn a FHIR R4 patient record (a Bundle, e.g. from Synthea) into the short
patient summary TrialSprint screens. Plain code, no model call.

Synthea writes whole lives, often decades in the past and often ending in the
patient's death. To screen "today", the record is read as of a snapshot date
(by default the last visit before hospice care or death), only facts known by
then are used, and every date is shifted so the snapshot falls on the current
date. The summary says so in its first line.

Only what eligibility rules usually ask about is kept: age, sex, active
disorders, cancer diagnoses and stage, treatments, current medications, the
latest key labs, smoking status and city. Anything missing from the record is
written as "not recorded", so the screener marks the rule missing instead of
assuming.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

EXAMPLE_PATH = Path(__file__).resolve().parent / "data" / "synthea_nsclc_patient.json"

# LOINC code -> (label, unit shown, factor applied to the value)
LABS = {
    "718-7": ("hemoglobin", "g/dL", 1),
    "6690-2": ("white blood cells", "x10^9/L", 1),       # 10*3/uL is the same number
    "751-8": ("ANC", "x10^9/L", 1),
    "777-3": ("platelets", "x10^9/L", 1),
    "38483-4": ("creatinine", "mg/dL", 1),
    "2160-0": ("creatinine", "mg/dL", 1),
    "33914-3": ("eGFR", "mL/min/1.73 m2", 1),
    "1975-2": ("total bilirubin", "mg/dL", 1),
    "1920-8": ("AST", "U/L", 1),
    "1742-6": ("ALT", "U/L", 1),
    "1751-7": ("albumin", "g/dL", 1),
}
SMOKING = "72166-2"
CANCER_WORDS = ("carcinoma", "cancer", "neoplasm", "malignan", "lymphoma", "leukemia", "melanoma", "sarcoma", "tumor")
TREATMENT_WORDS = ("chemotherapy", "radiation", "radiotherapy", "immunotherapy", "resection", "lobectomy",
                   "pneumonectomy", "mastectomy", "excision of", "transplant", "surgery", "teletherapy")
STATES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
          "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
          "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
          "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
          "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
          "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
          "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
          "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
          "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
          "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia"}


class FhirError(ValueError):
    pass


def _date(s: str | None) -> dt.date | None:
    if not s:
        return None
    try:
        return dt.date.fromisoformat(s[:10])
    except ValueError:
        return None


def _text(concept: dict | None) -> str:
    concept = concept or {}
    t = concept.get("text") or next((c.get("display") for c in concept.get("coding", []) if c.get("display")), "")
    return t.strip()


def _clean(t: str) -> str:
    """'Non-small cell lung cancer (disorder)' -> 'Non-small cell lung cancer'."""
    return re.sub(r"\s*\((disorder|finding|situation|procedure|regime/therapy)\)\s*$", "", t).strip()


def _codes(concept: dict | None) -> set[str]:
    return {c.get("code") for c in (concept or {}).get("coding", []) if c.get("code")}


def _resources(bundle: dict) -> dict[str, list[dict]]:
    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
        raise FhirError("Expected a FHIR Bundle (resourceType 'Bundle').")
    out: dict[str, list[dict]] = {}
    for e in bundle.get("entry") or []:
        r = (e or {}).get("resource") or {}
        if r.get("resourceType"):
            out.setdefault(r["resourceType"], []).append(r)
    if not out.get("Patient"):
        raise FhirError("The bundle has no Patient resource.")
    return out


def _proc_date(p: dict) -> dt.date | None:
    return _date((p.get("performedPeriod") or {}).get("start") or p.get("performedDateTime"))


def snapshot_date(res: dict[str, list[dict]]) -> dt.date:
    """Last visit before hospice care or death (or the latest dated fact)."""
    patient = res["Patient"][0]
    cutoff = _date(patient.get("deceasedDateTime"))
    for p in res.get("Procedure", []):
        if "hospice" in _text(p.get("code")).lower():
            d = _proc_date(p)
            if d and (cutoff is None or d < cutoff):
                cutoff = d
    visits = [_date((e.get("period") or {}).get("start")) for e in res.get("Encounter", [])]
    visits = [d for d in visits if d and (cutoff is None or d < cutoff)]
    if visits:
        return max(visits)
    dates = [_date(o.get("effectiveDateTime")) for o in res.get("Observation", [])]
    dates = [d for d in dates if d and (cutoff is None or d < cutoff)]
    if dates:
        return max(dates)
    raise FhirError("The record has no dated visits or observations to take a snapshot from.")


def summarize(bundle: dict, today: dt.date | None = None) -> dict:
    """Return {"summary": text, "meta": {...}} for a FHIR Bundle."""
    res = _resources(bundle)
    patient = res["Patient"][0]
    as_of = snapshot_date(res)
    today = today or dt.date.today()
    shift = today - as_of
    show = lambda d: (d + shift).strftime("%B %Y")  # noqa: E731  shifted month and year

    birth = _date(patient.get("birthDate"))
    age = (as_of.year - birth.year - ((as_of.month, as_of.day) < (birth.month, birth.day))) if birth else None
    sex = {"male": "male", "female": "female"}.get((patient.get("gender") or "").lower(), "not recorded")

    # disorders active on the snapshot date
    cancers, others = [], []
    for c in res.get("Condition", []):
        name = _text(c.get("code"))
        onset, end = _date(c.get("onsetDateTime")), _date(c.get("abatementDateTime"))
        if not name.endswith("(disorder)") or not onset or onset > as_of or (end and end <= as_of):
            continue
        item = (onset, _clean(name))
        (cancers if any(w in name.lower() for w in CANCER_WORDS) else others).append(item)
    cancers.sort(); others.sort()

    sessions: dict[str, list[dt.date]] = {}  # repeated sessions of one treatment become one line
    for p in res.get("Procedure", []):
        name, d = _text(p.get("code")), _proc_date(p)
        if d and d <= as_of and any(w in name.lower() for w in TREATMENT_WORDS) and "dental" not in name.lower():
            sessions.setdefault(_clean(name), []).append(d)
    treatments = sorted((min(ds), max(ds), len(ds), n) for n, ds in sessions.items())

    meds: dict[str, tuple[dt.date, str]] = {}
    for m in res.get("MedicationRequest", []):
        name, d = _text(m.get("medicationCodeableConcept")), _date(m.get("authoredOn"))
        if name and d and d <= as_of and (name not in meds or d > meds[name][0]):
            meds[name] = (d, m.get("status") or "")
    current = sorted(n for n, (_, st) in meds.items() if st == "active")
    past = sorted(n for n, (_, st) in meds.items() if st != "active")

    labs: dict[str, tuple[dt.date, str]] = {}
    smoking = None
    for o in res.get("Observation", []):
        d = _date(o.get("effectiveDateTime"))
        if not d or d > as_of:
            continue
        codes = _codes(o.get("code"))
        if SMOKING in codes:
            if smoking is None or d > smoking[0]:
                smoking = (d, _clean(_text(o.get("valueCodeableConcept"))))
            continue
        q = o.get("valueQuantity") or {}
        for code in codes & LABS.keys():
            label, unit, k = LABS[code]
            if q.get("value") is not None and (label not in labs or d > labs[label][0]):
                v = float(q["value"]) * k
                labs[label] = (d, f"{label} {v:.3g} {unit}" if v < 100 else f"{label} {round(v)} {unit}")

    addr = (patient.get("address") or [{}])[0]
    state = STATES.get((addr.get("state") or "").upper(), addr.get("state") or "")
    country = {"US": "USA"}.get(addr.get("country") or "", addr.get("country") or "")
    city = ", ".join(x for x in (addr.get("city"), state, country) if x)

    years = round(shift.days / 365.25)
    lines = [f"Synthetic patient from Synthea (not a real person), converted from a FHIR R4 record. "
             f"Dates shifted by {years} years so the record is current.",
             f"Age: {age if age is not None else 'not recorded'}. Sex: {sex}."]
    lines.append("Diagnosis: " + ("; ".join(f"{n} (diagnosed {show(d)})" for d, n in cancers) if cancers
                                  else "no cancer diagnosis recorded") + ".")
    lines.append("Biomarkers: not recorded in the FHIR record.")
    def when(first, last, n):
        if n == 1:
            return show(first)
        return f"{n} sessions, {show(first)} to {show(last)}" if show(first) != show(last) else f"{n} sessions, {show(first)}"
    lines.append("Prior treatments: " + ("; ".join(f"{n} ({when(a, b, k)})" for a, b, k, n in treatments) if treatments
                                         else "none recorded") + ".")
    if current or past:
        lines.append("Medications: " + "; ".join(([f"current: {', '.join(current)}"] if current else [])
                                                 + ([f"past: {', '.join(past)}"] if past else [])) + ".")
    if labs:
        newest = max(d for d, _ in labs.values())
        lines.append(f"Key labs (latest, {show(newest)}): " + ", ".join(v for _, v in sorted(labs.values(), key=lambda x: x[1])) + ".")
    lines.append("ECOG performance status: not recorded in the FHIR record.")
    lines.append("Brain imaging result: not recorded in the FHIR record.")
    if others:
        lines.append("Other active conditions: " + ", ".join(n for _, n in others) + ".")
    if smoking:
        lines.append(f"Smoking: {smoking[1]}.")
    if city:
        lines.append(f"City: {city}.")

    counts = {k: len(v) for k, v in sorted(res.items())}
    return {"summary": "\n".join(lines),
            "meta": {"snapshot_original": as_of.isoformat(), "snapshot_shown": today.isoformat(),
                     "shift_years": years, "resources": counts, "resources_total": sum(counts.values()),
                     "facts": len(cancers) + len(others) + len(treatments) + len(meds) + len(labs) + bool(smoking)}}


def example() -> dict:
    """The committed Synthea lung-cancer patient (trimmed bundle)."""
    return summarize(json.loads(EXAMPLE_PATH.read_text()))
