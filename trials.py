"""Fetch recruiting studies from ClinicalTrials.gov (API v2), cached on disk."""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

API_URL = "https://clinicaltrials.gov/api/v2/studies"
CACHE_DIR = Path(__file__).resolve().parent / "cache" / "trials"


def _cache_path(condition: str, n: int) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", condition.lower()).strip("-") or "all"
    return CACHE_DIR / f"{slug}_{n}.json"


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
    }


async def fetch_trials(condition: str, n: int = 25) -> tuple[list[dict], bool]:
    """Return (trials, from_cache)."""
    path = _cache_path(condition, n)
    if path.exists():
        return json.loads(path.read_text()), True

    params = {
        "query.cond": condition,
        "filter.overallStatus": "RECRUITING",
        "pageSize": min(n * 2, 1000),  # extra headroom: some studies lack criteria text
        "format": "json",
    }
    async with httpx.AsyncClient(timeout=30) as http:
        resp = await http.get(API_URL, params=params)
        resp.raise_for_status()
        studies = resp.json().get("studies", [])

    trials = [t for t in (_extract(s) for s in studies) if t][:n]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(trials, indent=1))
    return trials, False
