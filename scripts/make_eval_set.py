"""Create eval/criteria.csv: 40 criteria sampled across trials, with a blank label column.

    .venv/bin/python scripts/make_eval_set.py [--n 40] [--seed 7]

Samples from the cached criteria splits of the cached trial list, at most one
criterion per trial, balanced between inclusion and exclusion. The app's own
verdicts are deliberately NOT in the file, so labels are not anchored on them.
The patient the labels refer to is written to eval/patient.txt.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from criteria import split_criteria  # noqa: E402
from trials import fetch_trials, prefilter  # noqa: E402


def default_patient() -> str:
    html = (ROOT / "static" / "index.html").read_text()
    return re.search(r'<textarea id="patient">(.*?)</textarea>', html, re.S).group(1)


async def amain(args) -> None:
    patient = default_patient()
    fetched, _ = await fetch_trials(args.condition, args.trials)
    trials, _, _ = prefilter(fetched, patient)
    splits = await asyncio.gather(*(split_criteria(t["nct_id"], t["eligibility"]) for t in trials))

    rng = random.Random(args.seed)
    order = list(range(len(trials)))
    rng.shuffle(order)
    rows, want = [], {"inclusion": args.n // 2, "exclusion": args.n - args.n // 2}
    for ti in order:
        crits = [(ci, c) for ci, c in enumerate(splits[ti]) if want.get(c["type"], 0) > 0]
        if not crits:
            continue
        ci, c = rng.choice(crits)
        want[c["type"]] -= 1
        rows.append({"id": len(rows) + 1, "nct_id": trials[ti]["nct_id"], "criterion_index": ci,
                     "type": c["type"], "criterion": c["text"], "my_label": "", "notes": ""})
        if len(rows) == args.n:
            break

    out = ROOT / "eval"
    out.mkdir(exist_ok=True)
    (out / "patient.txt").write_text(patient)
    with open(out / "criteria.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} criteria from {len({r['nct_id'] for r in rows})} trials to {out / 'criteria.csv'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--condition", default="non-small cell lung cancer")
    ap.add_argument("--trials", type=int, default=300)
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    asyncio.run(amain(ap.parse_args()))
