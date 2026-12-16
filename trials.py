"""Fetch recruiting studies from ClinicalTrials.gov (API v2), cached on disk,
and pre-filter them on the registry's structured age and sex fields."""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

API_URL = "https://clinicaltrials.gov/api/v2/studies"
CACHE_DIR = Path(__file__).resolve().parent / "cache" / "trials"
CACHE_VERSION = "v2"  # v2 adds structured age/sex fields


def _cache_path(condition: str, n: int) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", condition.lower()).strip("-") or "all"
    return CACHE_DIR / f"{slug}_{n}_{CACHE_VERSION}.json"


def _extract(study: dict) -> dict | None:
    p = study.get("protocolSection", {})
    ident = p.get("identificationModule", {})
    elig = p.get("eligibilityModule", {})
    text = (elig.get("eligibilityCriteria") or "").strip()
    if not ident.get("nctId") or not text:
        return None
    phases = p.get("designModule", {}).get("phases") or []
    return {
        "nct_id": ident["nctId"],
        "title": ident.get("briefTitle") or ident.get("officialTitle") or "",
        "phase": ", ".join(ph.replace("PHASE", "Phase ").replace("EARLY_Phase ", "Early Phase ") for ph in phases) or "N/A",
        "eligibility": text,
        "url": f"https://clinicaltrials.gov/study/{ident['nctId']}",
        "min_age": elig.get("minimumAge"),
        "max_age": elig.get("maximumAge"),
        "sex": elig.get("sex") or "ALL",
    }


async def fetch_trials(condition: str, n: int = 25) -> tuple[list[dict], bool]:
    """Return (trials, from_cache)."""
    path = _cache_path(condition, n)
    if path.exists():
        return json.loads(path.read_text()), True

    trials: list[dict] = []
    token = None
    async with httpx.AsyncClient(timeout=60) as http:
        while len(trials) < n:
            params = {
                "query.cond": condition,
                "filter.overallStatus": "RECRUITING",
                "pageSize": min(n * 2, 1000),  # headroom: some studies lack criteria text
                "format": "json",
            }
            if token:
                params["pageToken"] = token
            resp = await http.get(API_URL, params=params)
            resp.raise_for_status()
            body = resp.json()
            trials += [t for t in (_extract(s) for s in body.get("studies", [])) if t]
            token = body.get("nextPageToken")
            if not token:
                break

    trials = trials[:n]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(trials, indent=1))
    return trials, False


# ------------------------------------------------------------- age/sex filter

_UNIT_YEARS = {"year": 1, "month": 1 / 12, "week": 1 / 52, "day": 1 / 365, "hour": 1 / 8760, "minute": 1 / 525600}


def registry_age_years(value: str | None) -> float | None:
    """'18 Years' -> 18.0, '6 Months' -> 0.5, None/'N/A' -> None."""
    if not value:
        return None
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*([a-z]+)", value, re.I)
    if not m:
        return None
    unit = m.group(2).lower().rstrip("s")
    return float(m.group(1)) * _UNIT_YEARS.get(unit, 1)


def patient_age_sex(summary: str) -> tuple[int | None, str | None]:
    """Parse age and sex from a free-text summary with plain regexes (no model call)."""
    age = None
    for pat in (
        r"\bage[:\s]+(\d{1,3})\b",
        r"\b(\d{1,3})[- ]?(?:years?|yrs?)[- ]old\b",
        r"\b(\d{1,3})\s*(?:y/?o)\b",
        r"\b(\d{1,3})\s*[MF]\b",
    ):
        m = re.search(pat, summary, re.I)
        if m:
            age = int(m.group(1))
            break
    sex = None
    m = re.search(r"\bsex[:\s]+(female|male|f|m)\b", summary, re.I)
    if m:
        sex = "FEMALE" if m.group(1).lower().startswith("f") else "MALE"
    elif re.search(r"\b(female|woman)\b", summary, re.I):
        sex = "FEMALE"
    elif re.search(r"\b(male|man)\b", summary, re.I):
        sex = "MALE"
    elif m := re.search(r"\b\d{1,3}\s*([MF])\b", summary):
        sex = "FEMALE" if m.group(1) == "F" else "MALE"
    return age, sex


def prefilter(trials: list[dict], summary: str) -> tuple[list[dict], list[dict], dict]:
    """Drop trials the patient cannot enter by the registry's structured age and sex
    fields. Returns (kept, dropped, patient_fields). If age or sex cannot be parsed,
    that field is not used for filtering."""
    age, sex = patient_age_sex(summary)
    kept, dropped = [], []
    for t in trials:
        reason = None
        lo, hi = registry_age_years(t.get("min_age")), registry_age_years(t.get("max_age"))
        if age is not None and lo is not None and age < lo:
            reason = f"minimum age {t['min_age']}"
        elif age is not None and hi is not None and age > hi:
            reason = f"maximum age {t['max_age']}"
        elif sex and t.get("sex", "ALL") not in ("ALL", sex):
            reason = f"sex {t['sex'].lower()} only"
        if reason:
            dropped.append({"nct_id": t["nct_id"], "title": t["title"], "reason": reason})
        else:
            kept.append(t)
    return kept, dropped, {"age": age, "sex": sex}
