"""Compare batched vs single-call matching on the same cached trials.

    .venv/bin/python scripts/compare_batch.py --trials 25 --modes single batch single

Uses the first N trials of the cached 300-trial list (no registry calls) and
cached criteria splits, so only matching calls are made. Each mode screens all
trials from scratch at the same concurrency. Running "single" twice gives the
run-to-run noise floor for "how many verdicts differ".
Writes bench/batch_compare.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import llm  # noqa: E402
import main  # noqa: E402
import matcher  # noqa: E402
from trials import prefilter  # noqa: E402

TRIALS_CACHE = ROOT / "cache" / "trials" / "non-small-cell-lung-cancer_300_v2.json"


def default_patient() -> str:
    html = (ROOT / "static" / "index.html").read_text()
    return re.search(r'<textarea id="patient">(.*?)</textarea>', html, re.S).group(1)


async def drain(q: asyncio.Queue) -> None:
    while True:
        await q.get()


async def screen(trials: list[dict], patient: str, mode: str) -> tuple[dict, main.RunState]:
    matcher.BATCH_SIZE = 1 if mode == "single" else 10
    state = main.RunState(id=mode, patient=patient, condition="compare")
    state.trials = trials
    state.criteria = [[] for _ in trials]
    state.results = [[] for _ in trials]
    token = llm.current_run_stats.set(state.stats)
    q: asyncio.Queue = asyncio.Queue()
    drainer = asyncio.create_task(drain(q))
    t = time.perf_counter()
    try:
        await asyncio.gather(*(main.screen_trial(state, i, q) for i in range(len(trials))))
    finally:
        took = time.perf_counter() - t
        drainer.cancel()
        llm.current_run_stats.reset(token)
    s = state.stats.to_dict()
    done = [r for r in state.all_results() if r]
    return {
        "mode": mode,
        "seconds": round(took, 1),
        "requests": s["requests"],
        "successful_calls": s["calls"],
        "rate_limit_retries": s["rate_limited"],
        "truncated_replies": s["truncated"],
        "timeout_retries": s["timeouts"],
        "errors": s["errors"],
        "cost_usd": s["cost_usd"],
        "criteria_checked": sum(r["verdict"] != "skipped" for r in done),
        "checks_per_second": round(sum(r["verdict"] != "skipped" for r in done) / took, 1),
        "verdicts": dict(Counter(r["verdict"] for r in done)),
        "via": dict(Counter(r.get("via", "-") for r in done)),
        "possibly_eligible": sum(x["status"] == "possibly eligible" for x in state.ranking()),
        "second_pass": {k: v for k, v in matcher.second_pass_report(done).items()
                        if k in ("second_pass_runs", "agreed", "disagreed_set_to_unknown")},
        "calls_per_model": s["calls_per_model"],
    }, state


def diff(a: main.RunState, b: main.RunState) -> dict:
    """Verdict differences on criteria that both runs actually checked."""
    both = differ = only_one_skipped = 0
    transitions: Counter = Counter()
    examples: list[dict] = []
    trial_status_differs = 0
    for ti in range(len(a.trials)):
        for ci, (ra, rb) in enumerate(zip(a.results[ti], b.results[ti])):
            if not ra or not rb:
                continue
            if (ra["verdict"] == "skipped") != (rb["verdict"] == "skipped"):
                only_one_skipped += 1
                continue
            if ra["verdict"] == "skipped":
                continue
            both += 1
            if ra["verdict"] != rb["verdict"]:
                differ += 1
                transitions[f"{ra['verdict']}->{rb['verdict']}"] += 1
                c = a.criteria[ti][ci]
                examples.append({"nct_id": a.trials[ti]["nct_id"], "type": c["type"], "criterion": c["text"],
                                 "a": ra["verdict"], "a_reason": ra["reason"], "a_via": ra.get("via"),
                                 "b": rb["verdict"], "b_reason": rb["reason"], "b_via": rb.get("via")})
        trial_status_differs += a.score(ti)["status"] != b.score(ti)["status"]
    return {"criteria_checked_by_both": both, "verdicts_differ": differ,
            "differ_share": round(differ / both, 3) if both else 0.0,
            "transitions": dict(transitions), "skipped_in_only_one_run": only_one_skipped,
            "trials_with_different_status": trial_status_differs, "examples": examples}


async def amain(args) -> None:
    patient = default_patient()
    trials, dropped, _ = prefilter(json.loads(TRIALS_CACHE.read_text())[: args.trials], patient)
    print(f"{len(trials)} cached trials ({len(dropped)} dropped by age/sex); concurrency {llm.MAX_CONCURRENCY}")
    runs = []
    for mode in args.modes:
        print(f"\n--- {mode} ---", flush=True)
        r, state = await screen(trials, patient, mode)
        runs.append((r, state))
        print(json.dumps({k: v for k, v in r.items() if k != "calls_per_model"}), flush=True)

    out = {"trials": len(trials), "concurrency": llm.MAX_CONCURRENCY, "runs": [r for r, _ in runs], "diffs": {}}
    singles = [(i, s) for i, (r, s) in enumerate(runs) if r["mode"] == "single"]
    batches = [(i, s) for i, (r, s) in enumerate(runs) if r["mode"] == "batch"]
    if singles and batches:
        out["diffs"]["single_vs_batch"] = diff(singles[0][1], batches[0][1])
    if len(singles) > 1:
        out["diffs"]["single_vs_single (noise floor)"] = diff(singles[0][1], singles[1][1])
    print("\n" + json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "examples"} for k, v in out["diffs"].items()}, indent=1))
    path = ROOT / "bench" / "batch_compare.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    print(f"wrote {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=25)
    ap.add_argument("--modes", nargs="+", default=["single", "batch", "single"], choices=["single", "batch"])
    asyncio.run(amain(ap.parse_args()))
