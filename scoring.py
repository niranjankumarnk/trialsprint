"""Rank trials from per-criterion verdicts."""
from __future__ import annotations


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
    return {
        "nct_id": trial["nct_id"],
        "status": "not eligible" if n_fail else ("possibly eligible" if total else "no criteria"),
        "pass": n_pass,
        "fail": n_fail,
        "unknown": n_unknown,
        "total": total,
        "not_applicable": n_na,
        "skipped": n_skipped,
        "pass_share": round((n_pass - n_na) / applicable, 3) if applicable else 0.0,
        "failed": [r["criterion"]["text"] for r in results if r["verdict"] == "fail"],
        "unknown_questions": [r["question"] for r in results if r["verdict"] == "unknown"],
    }


def rank(scores: list[dict]) -> list[dict]:
    """Possibly-eligible first (highest pass share, then fewest unknowns), not-eligible last."""
    def key(s: dict):
        return (s["status"] != "possibly eligible", -s["pass_share"], s["unknown"], s["fail"])

    ranked = sorted(scores, key=key)
    for i, s in enumerate(ranked, 1):
        s["rank"] = i
    return ranked
