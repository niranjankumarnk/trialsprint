"""What answering a question could change: which trials it could turn into
closest matches.

Best case only: every unknown criterion a question covers is assumed to come
back favourable ("pass"). The page says "up to" and "if the answers are
favourable"; an answer can just as well rule trials out. No model calls.
"""
from __future__ import annotations

from scoring import score_trial

PLAN_SIZE = 3  # questions in the headline plan


def _score(trial: dict, criteria: list[dict], results: list[dict | None], flip: set[int] = frozenset()) -> dict:
    rows = []
    for ci, (c, r) in enumerate(zip(criteria, results)):
        if not r:
            continue
        if ci in flip and r["verdict"] == "unknown":
            r = {**r, "verdict": "pass", "not_applicable": False}
        rows.append({"criterion": c, **r})
    return score_trial(trial, rows)


def unlocks(trials, criteria, results, members) -> list[int]:
    """Trials (indices) that are not closest matches now but would be if every
    criterion in `members` [(trial, criterion), ...] came back favourable."""
    by_trial: dict[int, set[int]] = {}
    for ti, ci in members:
        by_trial.setdefault(ti, set()).add(ci)
    out = []
    for ti, cis in sorted(by_trial.items()):
        now = _score(trials[ti], criteria[ti], results[ti])
        if now["tier"] in ("closest match", "not eligible"):
            continue
        if _score(trials[ti], criteria[ti], results[ti], cis)["tier"] == "closest match":
            out.append(ti)
    return out


def plan(trials, criteria, results, groups: list[dict], size: int = PLAN_SIZE) -> dict:
    """Greedy: pick up to `size` questions (groups with "id" and "members") that
    together could unlock the most closest matches. Stops when nothing more helps."""
    chosen: list[str] = []
    members: list[tuple[int, int]] = []
    unlocked: list[int] = []
    for _ in range(size):
        best = None
        for g in groups:
            if g["id"] in chosen:
                continue
            got = unlocks(trials, criteria, results, members + g["members"])
            if len(got) > len(unlocked) and (best is None or len(got) > len(best[1])):
                best = (g, got)
        if best is None:
            break
        chosen.append(best[0]["id"])
        members += best[0]["members"]
        unlocked = best[1]
    return {"question_ids": chosen, "unlocks": len(unlocked), "trials": unlocked}
