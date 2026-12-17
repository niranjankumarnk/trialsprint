"""Run-to-run consistency: screen the same example patient several times and
compare trial tiers and criterion verdicts across the runs.

    .venv/bin/uvicorn main:app --port 8001          # normal mode, with your .env
    .venv/bin/python scripts/consistency.py --runs 3 --example 1

Costs about $0.45 per 50-trial run. Writes bench/consistency.json.
The model is "auto" with temperature 0, but routing can pick different models
and replies are not guaranteed identical, so this measures how stable the
results are in practice.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


def example_patient(n: int) -> str:
    sys.path.insert(0, str(ROOT / "scripts"))
    from record_demo_runs import example_patients  # same source the demo runs use
    return example_patients()[n]


def one_run(base: str, patient: str, example: int, trials: int) -> dict:
    body = {"patient": patient, "condition": "non-small cell lung cancer", "max_trials": trials,
            "mode": "batch", "example": example, "label": "consistency check"}
    criteria, verdicts, done = {}, {}, None
    with httpx.stream("POST", base + "/run", json=body, timeout=None) as r:
        r.raise_for_status()
        ev = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                d = json.loads(line[6:])
                if ev == "error":
                    sys.exit(f"run failed: {d}")
                if ev == "trials":
                    ids = [t["nct_id"] for t in d["trials"]]
                elif ev == "criteria":
                    criteria[ids[d["trial"]]] = [c["text"] for c in d["criteria"]]
                elif ev == "criterion":
                    verdicts[(ids[d["trial"]], d["index"])] = d["verdict"]
                elif ev == "done":
                    done = d
    tiers = {s["nct_id"]: s.get("tier", s["status"]) for s in done["ranking"]}
    return {"tiers": tiers, "verdicts": verdicts, "criteria": criteria,
            "cost": done["stats"]["cost_usd"], "secs": done["stats"]["elapsed_s"], "counts": done["tiers"]}


def main(args) -> None:
    patient = example_patient(args.example)
    runs = []
    for i in range(args.runs):
        r = one_run(args.base, patient, args.example, args.trials)
        runs.append(r)
        print(f"run {i + 1}: {r['secs']} s, ${r['cost']:.3f}, tiers {r['counts']}", flush=True)

    trial_ids = sorted(set.intersection(*(set(r["tiers"]) for r in runs)))
    same_tier = [t for t in trial_ids if len({r["tiers"][t] for r in runs}) == 1]
    changed = {t: [r["tiers"][t] for r in runs] for t in trial_ids if t not in same_tier}

    # Criteria compared only where all runs split the trial the same way (splits are cached, so normally all).
    keys = [k for k in runs[0]["verdicts"]
            if all(k in r["verdicts"] for r in runs)
            and all(r["criteria"].get(k[0]) == runs[0]["criteria"].get(k[0]) for r in runs)
            and all(r["verdicts"][k] != "skipped" for r in runs)]
    same_verdict = [k for k in keys if len({r["verdicts"][k] for r in runs}) == 1]
    flips = Counter(" / ".join(sorted({r["verdicts"][k] for r in runs})) for k in keys if k not in same_verdict)

    out = {
        "example": args.example, "runs": args.runs, "trials_per_run": args.trials,
        "cost_usd": round(sum(r["cost"] for r in runs), 3),
        "tier_counts_per_run": [r["counts"] for r in runs],
        "trials_compared": len(trial_ids), "trials_same_tier": len(same_tier),
        "trials_same_tier_share": round(len(same_tier) / len(trial_ids), 3) if trial_ids else None,
        "trials_that_changed_tier": changed,
        "criteria_compared": len(keys), "criteria_same_verdict": len(same_verdict),
        "criteria_same_verdict_share": round(len(same_verdict) / len(keys), 3) if keys else None,
        "verdict_flips": dict(flips.most_common()),
    }
    (ROOT / "bench").mkdir(exist_ok=True)
    (ROOT / "bench" / "consistency.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "trials_that_changed_tier"}, indent=1))
    print("trials that changed tier:", json.dumps(changed, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8001")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--example", type=int, default=1)
    ap.add_argument("--trials", type=int, default=50)
    main(ap.parse_args())
