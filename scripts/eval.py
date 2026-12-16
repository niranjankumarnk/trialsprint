"""Compare your labels in eval/criteria.csv with the app's verdicts.

    .venv/bin/python scripts/eval.py

Fill the my_label column with pass / fail / unknown (p / f / u also work) for
the patient in eval/patient.txt. Rows without a label are skipped. The script
runs the current matcher on every labelled criterion (one model call each, plus
any second passes), then prints accuracy, a confusion table and every
disagreement. The app's answers are saved to eval/last_run.json.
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

from matcher import match_criterion  # noqa: E402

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


async def amain(csv_path: Path) -> None:
    rows, problems = load_rows(csv_path)
    for p in problems:
        print("WARNING", p)
    if not rows:
        print("No labelled rows yet. Fill the my_label column in eval/criteria.csv (pass / fail / unknown).")
        return
    patient = (ROOT / "eval" / "patient.txt").read_text()
    results = await asyncio.gather(*(
        match_criterion(patient, {"type": r["type"], "text": r["criterion"]}) for r in rows
    ))

    agree = sum(r["label"] == a["verdict"] for r, a in zip(rows, results))
    errors = sum(a["model"] == "error" for a in results)
    print(f"\nLabelled rows: {len(rows)}   agreement: {agree}/{len(rows)} = {agree / len(rows):.1%}"
          + (f"   (model errors: {errors})" if errors else ""))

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
        print(f"   you: {r['label']}   app: {a['verdict']}   ({models})")
        print(f"   app reason: {a['reason']}")
        if r.get("notes"):
            print(f"   your notes: {r['notes']}")

    out = [{"id": r["id"], "nct_id": r["nct_id"], "type": r["type"], "criterion": r["criterion"],
            "my_label": r["label"], **a} for r, a in zip(rows, results)]
    (ROOT / "eval" / "last_run.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", type=Path, default=ROOT / "eval" / "criteria.csv")
    asyncio.run(amain(ap.parse_args().csv))
