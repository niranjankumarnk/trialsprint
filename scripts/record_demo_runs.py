"""Record the example-patient runs that the public demo replays.

    .venv/bin/uvicorn main:app --port 8001          # normal mode, with your .env
    .venv/bin/python scripts/record_demo_runs.py --base http://localhost:8001

For each example patient on the page, runs POST /run (50 trials, batched),
then gzips the saved run into demo_runs/exampleN_50trials.json.gz. Costs about
$0.50 per example. Optionally copies an existing saved run as well:
    --extra runs/<file>.json --extra-label "All 294 trials (example 1)"
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "demo_runs"
LABELS = {1: "Example 1: stage IV, after treatment", 2: "Example 2: stage III, EGFR, untreated",
          3: "Example 3: stage IV squamous, 2 prior lines"}


def example_patients() -> dict[int, str]:
    html = (ROOT / "static" / "index.html").read_text()
    out = {1: re.search(r'<textarea id="patient">(.*?)</textarea>', html, re.S).group(1)}
    for n in (2, 3):
        out[n] = json.loads(re.search(rf'\b{n}: ("(?:[^"\\]|\\.)*")', html).group(1))
    return out


def tiers_from_events(events: list[dict]) -> dict:
    """Tier counts with the current scoring rules, rebuilt from a saved run's events."""
    sys.path.insert(0, str(ROOT))
    from scoring import score_trial, tier_counts
    trials, crits, results = [], {}, {}
    for ev in events:
        d = ev["data"]
        if ev["event"] == "trials":
            trials = d["trials"]
        elif ev["event"] == "criteria":
            crits[d["trial"]] = d["criteria"]
        elif ev["event"] == "criterion":
            results.setdefault(d["trial"], {})[d["index"]] = d
    scores = [score_trial(t, [{"criterion": c, **results[ti][ci]} for ci, c in enumerate(crits.get(ti, []))
                              if ci in results.get(ti, {})]) for ti, t in enumerate(trials)]
    return tier_counts(scores)


def gzip_to(src: Path, dest: Path, label: str | None = None, example: int | None = None) -> None:
    saved = json.loads(src.read_text())
    saved["meta"]["tiers"] = tiers_from_events(saved["events"])
    if label:
        saved["meta"]["label"] = label
    if example is not None:
        saved["meta"]["example"] = example
    dest.write_bytes(gzip.compress(json.dumps(saved).encode(), compresslevel=9))
    print(f"  wrote {dest.relative_to(ROOT)} ({dest.stat().st_size / 1e6:.2f} MB)")


def main(args) -> None:
    OUT.mkdir(exist_ok=True)
    patients = example_patients()
    total_cost = 0.0
    for n in args.examples:
        print(f"example {n}: {LABELS[n]}", flush=True)
        body = {"patient": patients[n], "condition": "non-small cell lung cancer", "max_trials": 50,
                "mode": "batch", "example": n, "label": LABELS[n]}
        done = None
        with httpx.stream("POST", args.base + "/run", json=body, timeout=None) as r:
            r.raise_for_status()
            ev = None
            for line in r.iter_lines():
                if line.startswith("event: "):
                    ev = line[7:]
                elif line.startswith("data: ") and ev in ("done", "error"):
                    d = json.loads(line[6:])
                    if ev == "error":
                        sys.exit(f"run failed: {d}")
                    done = d
        st = done["stats"]
        total_cost += st["cost_usd"]
        print(f"  {st['elapsed_s']} s, {st['requests']} requests, ${st['cost_usd']:.3f}, tiers {done['tiers']}")
        gzip_to(ROOT / "runs" / done["saved_as"], OUT / f"example{n}_50trials.json.gz")
    if args.extra:
        gzip_to(ROOT / args.extra, OUT / "full_294trials_example1.json.gz", label=args.extra_label, example=None)
    print(f"total cost: ${total_cost:.2f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8001")
    ap.add_argument("--examples", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--extra", help="an existing saved run (path relative to the repo) to include")
    ap.add_argument("--extra-label", default="All 294 trials (example 1)")
    main(ap.parse_args())
