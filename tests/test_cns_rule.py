"""CNS rule: "no brain metastases" settles general brain/intracranial/CNS metastasis
criteria, but not leptomeningeal disease, carcinomatous meningitis, spinal cord
involvement or seizures, which stay unknown unless the summary mentions them.
Uses eval rows 3 and 27. No network: rules run before any model call."""
import asyncio
import csv
from pathlib import Path

import matcher

ROOT = Path(__file__).resolve().parent.parent
PATIENT = (ROOT / "eval" / "patient.txt").read_text()
ROWS = {r["id"]: r for r in csv.DictReader(open(ROOT / "eval" / "criteria.csv", newline=""))}


def crit(row_id):
    r = ROWS[row_id]
    return {"type": r["type"], "text": r["criterion"]}


def no_model(monkeypatch):
    async def fail(*a, **k):
        raise AssertionError("model must not be called for a rule-settled criterion")
    monkeypatch.setattr(matcher.llm, "chat_json", fail)


def test_row_3_seizures_and_lmd_stay_unknown(monkeypatch):
    no_model(monkeypatch)
    assert "brain metastases" in PATIENT and "seizure" not in PATIENT.lower()
    r = asyncio.run(matcher.match_criterion(PATIENT, crit("3")))
    assert r["verdict"] == "unknown" and r["model"] == "rule:cns-specific"
    assert "leptomeningeal" in r["question"] and "seizures" in r["question"]


def test_row_27_carcinomatous_meningitis_stays_unknown(monkeypatch):
    no_model(monkeypatch)
    r = asyncio.run(matcher.match_criterion(PATIENT, crit("27")))
    assert r["verdict"] == "unknown" and r["model"] == "rule:cns-specific"
    assert "carcinomatous meningitis" in r["question"]


def test_rows_3_and_27_in_batch_mode_skip_the_model(monkeypatch):
    no_model(monkeypatch)
    rs = asyncio.run(matcher.match_batch(PATIENT, [crit("3"), crit("27")]))
    assert [r["verdict"] for r in rs] == ["unknown", "unknown"]
    assert all(r["via"] == "rule" for r in rs)


def test_general_cns_criteria_are_left_to_the_brain_metastases_rule():
    # Row 10: active CNS metastases (anticonvulsants are not seizures). Row 15: intracranial lesions.
    assert matcher.cns_unsettled(PATIENT, ROWS["10"]["criterion"]) == []
    assert matcher.cns_unsettled(PATIENT, ROWS["15"]["criterion"]) == []


def test_item_mentioned_in_summary_is_not_forced_unknown():
    patient = PATIENT + "\nNo history of seizures. No leptomeningeal disease on MRI."
    assert matcher.cns_unsettled(patient, ROWS["3"]["criterion"]) == []
    assert matcher.cns_unsettled(patient, ROWS["27"]["criterion"]) == ["carcinomatous meningitis"]
