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


# ------------------------------------------------------------- trial sites

NCT_RE = re.compile(r"^NCT\d{8}$")
_LOC_FIELDS = "NCTId,LocationFacility,LocationCity,LocationState,LocationCountry,LocationStatus,LocationGeoPoint"
_loc_cache: dict[str, list[dict]] = {}  # in memory: site lists change rarely, and a restart refetches


def _sites(study: dict) -> list[dict]:
    out = []
    for loc in study.get("protocolSection", {}).get("contactsLocationsModule", {}).get("locations", []) or []:
        g = loc.get("geoPoint") or {}
        if g.get("lat") is None or g.get("lon") is None:
            continue  # no coordinates: cannot be placed on the map
        out.append({"facility": loc.get("facility") or "", "city": loc.get("city") or "", "state": loc.get("state") or "",
                    "country": loc.get("country") or "", "status": loc.get("status") or "",
                    "lat": round(float(g["lat"]), 4), "lon": round(float(g["lon"]), 4)})
    return out


async def fetch_locations(ids: list[str]) -> dict[str, list[dict]]:
    """Trial sites with coordinates, by NCT id, from ClinicalTrials.gov. No model call."""
    ids = list(dict.fromkeys(i for i in ids if NCT_RE.match(i)))
    missing = [i for i in ids if i not in _loc_cache]
    async with httpx.AsyncClient(timeout=60) as http:
        for k in range(0, len(missing), 100):  # keep each URL a sensible length
            chunk, token = missing[k:k + 100], None
            while True:
                params = {"filter.ids": ",".join(chunk), "fields": _LOC_FIELDS, "pageSize": 100, "format": "json"}
                if token:
                    params["pageToken"] = token
                resp = await http.get(API_URL, params=params)
                resp.raise_for_status()
                body = resp.json()
                for st in body.get("studies", []):
                    nid = st.get("protocolSection", {}).get("identificationModule", {}).get("nctId")
                    if nid:
                        _loc_cache[nid] = _sites(st)
                token = body.get("nextPageToken")
                if not token:
                    break
            for i in chunk:
                _loc_cache.setdefault(i, [])  # unknown to the registry: remember as no sites
    return {i: _loc_cache.get(i, []) for i in ids}


# A few cities for the patient's home when no trial site is in the same city.
# (lat, lon); the example patients live in Boston, Chicago and Houston.
CITY_COORDS = {
    "boston": (42.3601, -71.0589), "chicago": (41.8781, -87.6298), "houston": (29.7604, -95.3698),
    "new york": (40.7128, -74.0060), "los angeles": (34.0522, -118.2437), "san francisco": (37.7749, -122.4194),
    "seattle": (47.6062, -122.3321), "philadelphia": (39.9526, -75.1652), "atlanta": (33.7490, -84.3880),
    "miami": (25.7617, -80.1918), "dallas": (32.7767, -96.7970), "denver": (39.7392, -104.9903),
    "washington": (38.9072, -77.0369), "baltimore": (39.2904, -76.6122), "pittsburgh": (40.4406, -79.9959),
    "cleveland": (41.4993, -81.6944), "detroit": (42.3314, -83.0458), "minneapolis": (44.9778, -93.2650),
    "nashville": (36.1627, -86.7816), "phoenix": (33.4484, -112.0740), "san diego": (32.7157, -117.1611),
    "chelsea": (42.3918, -71.0328), "toronto": (43.6532, -79.3832), "london": (51.5074, -0.1278),
}


def patient_city(summary: str) -> str | None:
    """'City: Boston, Massachusetts, USA.' -> 'Boston, Massachusetts, USA'."""
    m = re.search(r"^\s*(?:city|location|lives in)\s*[:\-]\s*(.+?)\.?\s*$", summary, re.I | re.M)
    return m.group(1).strip() if m else None


def locate_city(city: str | None, sites: dict[str, list[dict]]) -> dict | None:
    """Coordinates for the patient's city: a trial site in the same city first
    (the registry's own geocoding), then the small table above."""
    if not city:
        return None
    name = city.split(",")[0].strip().lower()
    for lst in sites.values():
        for st in lst:
            if st["city"].strip().lower() == name:
                return {"label": city, "lat": st["lat"], "lon": st["lon"], "source": "registry"}
    if name in CITY_COORDS:
        lat, lon = CITY_COORDS[name]
        return {"label": city, "lat": lat, "lon": lon, "source": "table"}
    return None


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
