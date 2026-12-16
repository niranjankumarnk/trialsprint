"""Benchmark a full screening at several concurrency limits.

    .venv/bin/python scripts/bench.py --trials 300 --steps 20 40 80

1. Fetch trials and drop by registry age/sex (no model calls).
2. Warm the criteria-split cache so every step measures the same work.
3. For each concurrency step, screen all kept trials from scratch and record
   wall time, calls, rate-limit responses, timeouts, errors, latency and cost.
Results are written to bench/results.json.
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
from criteria import split_criteria  # noqa: E402
from matcher import second_pass_report  # noqa: E402
from trials import fetch_trials, prefilter  # noqa: E402


def default_patient() -> str:
    html = (ROOT / "static" / "index.html").read_text()
    return re.search(r'<textarea id="patient">(.*?)</textarea>', html, re.S).group(1)


async def drain(q: asyncio.Queue) -> None:
    while True:
        await q.get()


async def screen_all(trials: list[dict], patient: str, concurrency: int) -> dict:
    llm.set_concurrency(concurrency)
    state = main.RunState(id=f"bench-{concurrency}", patient=patient, condition="bench")
    state.trials = trials
    state.criteria = [[] for _ in trials]
    state.results = [[] for _ in trials]
    token = llm.current_run_stats.set(state.stats)
    q: asyncio.Queue = asyncio.Queue()
    drainer = asyncio.create_task(drain(q))
    started = time.perf_counter()
    try:
        await asyncio.gather(*(main.screen_trial(state, i, q) for i in range(len(trials))))
    finally:
        took = time.perf_counter() - started
        drainer.cancel()
        llm.current_run_stats.reset(token)

    verdicts = Counter(r["verdict"] for r in state.all_results() if r)
    ranking = state.ranking()
    s = state.stats.to_dict()
    return {
        "concurrency": concurrency,
        "seconds": round(took, 1),
        "trials": len(trials),
        "criteria": sum(len(c) for c in state.criteria),
        "verdicts": dict(verdicts),
        "possibly_eligible": sum(r["status"] == "possibly eligible" for r in ranking),
        "calls": s["calls"],
        "calls_per_second": round(s["calls"] / took, 2),
        "rate_limited_429": s["rate_limited"],
        "timeouts": s["timeouts"],
        "errors": s["errors"],
        "avg_latency_s": s["avg_latency_s"],
        "p95_latency_s": s["p95_latency_s"],
        "max_latency_s": s["max_latency_s"],
        "cost_usd": s["cost_usd"],
        "calls_per_model": s["calls_per_model"],
        "second_pass": second_pass_report(state.all_results()),
    }


async def amain(args) -> None:
    patient = default_patient()
    fetched, cached = await fetch_trials(args.condition, args.trials)
    kept, dropped, fields = prefilter(fetched, patient)
    print(f"fetched {len(fetched)} trials (cache={cached}); patient {fields}; "
          f"dropped {len(dropped)} by age/sex before any model call; screening {len(kept)}")
    for d in dropped:
        print(f"  dropped {d['nct_id']}: {d['reason']}")

    t = time.perf_counter()
    llm.set_concurrency(20)
    splits = await asyncio.gather(*(split_criteria(tr["nct_id"], tr["eligibility"]) for tr in kept),
                                  return_exceptions=True)
    bad = sum(isinstance(x, Exception) or not x for x in splits)
    print(f"criteria splits ready in {time.perf_counter() - t:.1f}s ({bad} trials without criteria)")

    out = {"condition": args.condition, "fetched": len(fetched), "dropped_by_age_sex": len(dropped),
           "screened": len(kept), "patient_fields": fields, "steps": []}
    for c in args.steps:
        print(f"\n--- concurrency {c} ---", flush=True)
        r = await screen_all(kept, patient, c)
        out["steps"].append(r)
        print(json.dumps({k: v for k, v in r.items() if k not in ("second_pass", "calls_per_model")}), flush=True)

    best = min(out["steps"], key=lambda r: (r["errors"] > 0, r["seconds"]))
    out["best_concurrency"] = best["concurrency"]
    path = ROOT / "bench" / "results.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    print(f"\nbest: concurrency {best['concurrency']} ({best['seconds']}s). Wrote {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--condition", default="non-small cell lung cancer")
    ap.add_argument("--trials", type=int, default=300)
    ap.add_argument("--steps", type=int, nargs="+", default=[20, 40, 80])
    asyncio.run(amain(ap.parse_args()))
