"""Rank trials from per-criterion verdicts.

Tiers (shown in the page):
  closest match           no fails, at most CLOSEST_MAX_UNKNOWN unknowns and a
                          pass share of at least CLOSEST_MIN_PASS_SHARE
                          (shown as "Closest matches"; called "strong match" before 2026-12-16)
  needs more information  no fails, but more unknowns or fewer passes
  not eligible            at least one fail
`status` keeps the older two values ("possibly eligible" / "not eligible").
"""
from __future__ import annotations

import os

# Proposed on the saved 294-trial run (median possibly-eligible trial: 10
# unknowns): <=4 unknowns and >=40% passes gives 11 closest matches, 100 needing
# more information, 183 not eligible.
CLOSEST_MAX_UNKNOWN = int(os.getenv("TRIALSPRINT_CLOSEST_MAX_UNKNOWN", "4"))
CLOSEST_MIN_PASS_SHARE = float(os.getenv("TRIALSPRINT_CLOSEST_MIN_PASS_SHARE", "0.4"))

TIER_ORDER = {"closest match": 0, "needs more information": 1, "not eligible": 2, "no criteria": 3}


def tier(status: str, n_unknown: int, pass_share: float) -> str:
    if status != "possibly eligible":
        return status
    if n_unknown <= CLOSEST_MAX_UNKNOWN and pass_share >= CLOSEST_MIN_PASS_SHARE:
        return "closest match"
    return "needs more information"


def score_trial(trial: dict, results: list[dict]) -> dict:
    """results: list of {criterion, verdict, reason, question, model}.

    "skipped" criteria (not checked because an exclusion already failed) are
    counted separately and left out of the total."""
    n_skipped = sum(r["verdict"] == "skipped" for r in results)
    results = [r for r in results if r["verdict"] != "skipped"]
    n_pass = sum(r["verdict"] == "pass" for r in results)
    n_fail = sum(r["verdict"] == "fail" for r in results)
    n_unknown = sum(r["verdict"] == "unknown" for r in results)
    total = len(results)
    # Criteria for a cohort the patient is clearly not in count as "pass" but are
    # left out of the pass share, so they cannot inflate the ranking.
    n_na = sum(bool(r.get("not_applicable")) for r in results)
    applicable = total - n_na
    status = "not eligible" if n_fail else ("possibly eligible" if total else "no criteria")
    pass_share = round((n_pass - n_na) / applicable, 3) if applicable else 0.0
    return {
        "nct_id": trial["nct_id"],
        "status": status,
        "tier": tier(status, n_unknown, pass_share),
        "pass": n_pass,
        "fail": n_fail,
        "unknown": n_unknown,
        "total": total,
        "not_applicable": n_na,
        "skipped": n_skipped,
        "pass_share": pass_share,
        "failed": [r["criterion"]["text"] for r in results if r["verdict"] == "fail"],
        "unknown_questions": [r["question"] for r in results if r["verdict"] == "unknown"],
    }


def rank(scores: list[dict]) -> list[dict]:
    """Closest matches first, then needs more information (each by pass share, then
    fewest unknowns), then not eligible."""
    def key(s: dict):
        return (TIER_ORDER.get(s.get("tier", s["status"]), 9), -s["pass_share"], s["unknown"], s["fail"])

    ranked = sorted(scores, key=key)
    for i, s in enumerate(ranked, 1):
        s["rank"] = i
    return ranked


def tier_counts(scores: list[dict]) -> dict:
    out = {t: 0 for t in ("closest match", "needs more information", "not eligible")}
    for s in scores:
        if s.get("tier") in out:
            out[s["tier"]] += 1
    return out
