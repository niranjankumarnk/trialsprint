"""Compare your labels in eval/criteria.csv with the app's verdicts.

    .venv/bin/python scripts/eval.py

Fill the my_label column with pass / fail / unknown (p / f / u also work) for
the patient in eval/patient.txt. Rows without a label are skipped. A criterion
for a cohort the patient is clearly not in is labelled "pass": the app reports
"not applicable" as a pass. Optional columns label_reason and label_confidence
(high / low) are shown next to disagreements, and agreement is also reported
separately for high- and low-confidence labels. The script
runs the current matcher on every labelled criterion (one model call each, plus
any second passes), then prints accuracy, a confusion table and every
disagreement. The app's answers are saved to eval/last_run.json.

    --mode single   one call per criterion
    --mode batch    10 criteria per call (the app default)
    --mode both     run both and compare them against your labels
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from matcher import chunks, match_batch, match_criterion  # noqa: E402

LABELS = {"pass": "pass", "p": "pass", "fail": "fail", "f": "fail", "unknown": "unknown", "u": "unknown", "?": "unknown"}
CLASSES = ["pass", "fail", "unknown"]


def load_rows(path: Path) -> tuple[list[dict], list[str]]:
    rows, problems = [], []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            raw = (row.get("my_label") or "").strip().lower()
            if not raw:
                continue
            if raw not in LABELS:
                problems.append(f"row {row['id']}: unrecognised label {raw!r} (use pass/fail/unknown)")
                continue
            row["label"] = LABELS[raw]
            rows.append(row)
    return rows, problems


async def run_mode(mode: str, patient: str, rows: list[dict]) -> list[dict]:
    crits = [{"type": r["type"], "text": r["criterion"]} for r in rows]
    if mode == "single":
        return list(await asyncio.gather(*(match_criterion(patient, c) for c in crits)))
    results: list[dict] = [None] * len(crits)  # type: ignore[list-item]

    async def batch(idx: list[int]) -> None:
        for i, r in zip(idx, await match_batch(patient, [crits[i] for i in idx])):
            results[i] = r

    await asyncio.gather(*(batch(g) for g in chunks(list(range(len(crits))), 10)))
    return results


async def amain(csv_path: Path, mode: str) -> None:
    rows, problems = load_rows(csv_path)
    for p in problems:
        print("WARNING", p)
    if not rows:
        print("No labelled rows yet. Fill the my_label column in eval/criteria.csv (pass / fail / unknown).")
        return
    patient = (ROOT / "eval" / "patient.txt").read_text()
    modes = ["single", "batch"] if mode == "both" else [mode]
    all_out = {}
    for m in modes:
        results = await run_mode(m, patient, rows)
        print(f"\n==================== mode: {m} ====================")
        all_out[m] = report(rows, results)
    if len(modes) > 1:
        print("\nSummary: " + "   ".join(f"{m} {a}/{len(rows)}" for m, (a, _) in all_out.items()))
    (ROOT / "eval" / "last_run.json").write_text(json.dumps({m: out for m, (_, out) in all_out.items()}, indent=1))


def report(rows: list[dict], results: list[dict]) -> tuple[int, list[dict]]:
    agree = sum(r["label"] == a["verdict"] for r, a in zip(rows, results))
    errors = sum(a["model"] == "error" for a in results)
    print(f"\nLabelled rows: {len(rows)}   agreement: {agree}/{len(rows)} = {agree / len(rows):.1%}"
          + (f"   (model errors: {errors})" if errors else ""))
    for conf in ("high", "low"):
        pairs = [(r, a) for r, a in zip(rows, results) if (r.get("label_confidence") or "").strip().lower() == conf]
        if pairs:
            hit = sum(r["label"] == a["verdict"] for r, a in pairs)
            print(f"  on your {conf}-confidence labels: {hit}/{len(pairs)}")

    confusion = Counter((r["label"], a["verdict"]) for r, a in zip(rows, results))
    print("\nrows = your label, columns = app verdict")
    print(f"{'':>10}" + "".join(f"{c:>10}" for c in CLASSES))
    for lab in CLASSES:
        print(f"{lab:>10}" + "".join(f"{confusion[(lab, c)]:>10}" for c in CLASSES))
    for lab in CLASSES:
        n = sum(r["label"] == lab for r in rows)
        if n:
            hit = confusion[(lab, lab)]
            print(f"  recall on your '{lab}': {hit}/{n}")

    disagreements = [(r, a) for r, a in zip(rows, results) if r["label"] != a["verdict"]]
    print(f"\nDisagreements ({len(disagreements)}):")
    for r, a in disagreements:
        second = a.get("second_pass") or {}
        models = a["model"] if not a.get("first_pass") else (
            f"1st {a['first_pass']['model']} ({a['first_pass']['verdict']})"
            + (f", 2nd {second['model']} ({second['verdict']})" if second.get("model") else ""))
        print(f"\n#{r['id']} {r['nct_id']} [{r['type']}] {r['criterion']}")
        conf = (r.get("label_confidence") or "").strip()
        print(f"   you: {r['label']}{f' ({conf} confidence)' if conf else ''}   app: {a['verdict']}   ({models})")
        if r.get("label_reason"):
            print(f"   your reason: {r['label_reason']}")
        print(f"   app reason: {a['reason']}")
        if r.get("notes"):
            print(f"   your notes: {r['notes']}")

    out = [{"id": r["id"], "nct_id": r["nct_id"], "type": r["type"], "criterion": r["criterion"],
            "my_label": r["label"], "label_reason": r.get("label_reason", ""),
            "label_confidence": r.get("label_confidence", ""), **a} for r, a in zip(rows, results)]
    return agree, out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", type=Path, default=ROOT / "eval" / "criteria.csv")
    ap.add_argument("--mode", choices=["single", "batch", "both"], default="batch")
    args = ap.parse_args()
    asyncio.run(amain(args.csv, args.mode))
