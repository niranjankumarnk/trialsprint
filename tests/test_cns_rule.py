"""CNS rule: "no brain metastases" settles general brain/intracranial/CNS metastasis
criteria, but not leptomeningeal disease, meningitis, spinal cord involvement or
seizures. A criterion naming one of those (not mentioned in the summary) can come
out fail, if another part of it clearly fails, or unknown with a question; never
pass. Uses eval rows 3 and 27 and the "stage III without LMD" case."""
import asyncio
import csv
import os
from pathlib import Path

import pytest

import matcher

ROOT = Path(__file__).resolve().parent.parent
PATIENT = (ROOT / "eval" / "patient.txt").read_text()
ROWS = {r["id"]: r for r in csv.DictReader(open(ROOT / "eval" / "criteria.csv", newline=""))}
STAGE_III = {"type": "inclusion", "text": "Stage III NSCLC without leptomeningeal disease (LMD)"}
live = pytest.mark.skipif(not os.getenv("FIREWORKS_API_KEY") and not (ROOT / ".env").exists(),
                          reason="needs FIREWORKS_API_KEY")


def crit(row_id):
    r = ROWS[row_id]
    return {"type": r["type"], "text": r["criterion"]}


def fake(monkeypatch, status):
    """Fake model answering every criterion with `status` (single and batch)."""
    async def chat_json(messages, **kw):
        one = {"status": status, "confidence": "high", "reason": f"fake {status}", "question": ""}
        if messages[0]["content"] == matcher.BATCH_SYSTEM:
            n = messages[1]["content"].count("\n", messages[1]["content"].index("CRITERIA:"))
            return {"results": [{"id": i, **one} for i in range(1, n + 1)]}, "fake"
        return one, "fake"
    monkeypatch.setattr(matcher.llm, "chat_json", chat_json)


def test_stage_iii_without_lmd_fails_for_stage_iv_patient(monkeypatch):
    fake(monkeypatch, "not_met")  # model: stage III not met
    r = asyncio.run(matcher.match_criterion(PATIENT, STAGE_III))
    assert r["verdict"] == "fail"
    assert not r.get("cns_capped")


def test_row_3_model_pass_is_capped_to_unknown_with_question(monkeypatch):
    fake(monkeypatch, "not_applicable")  # model: brain-metastasis part does not apply
    r = asyncio.run(matcher.match_criterion(PATIENT, crit("3")))
    assert r["verdict"] == "unknown" and r["cns_capped"]
    assert "leptomeningeal" in r["question"] and "seizures" in r["question"]
    assert not r["not_applicable"]


def test_row_27_model_pass_is_capped_to_unknown_with_question(monkeypatch):
    fake(monkeypatch, "not_met")  # exclusion not met -> pass, but meningitis is not stated
    r = asyncio.run(matcher.match_criterion(PATIENT, crit("27")))
    assert r["verdict"] == "unknown" and r["cns_capped"]
    assert "meningitis" in r["question"]


def test_exclusion_clearly_met_elsewhere_still_fails(monkeypatch):
    fake(monkeypatch, "met")
    r = asyncio.run(matcher.match_criterion(
        PATIENT, {"type": "exclusion", "text": "Stage IV disease or history of seizures"}))
    assert r["verdict"] == "fail"


def test_batch_mode_applies_the_same_cap(monkeypatch):
    fake(monkeypatch, "not_met")
    rs = asyncio.run(matcher.match_batch(PATIENT, [STAGE_III, crit("27")]))
    assert [r["verdict"] for r in rs] == ["fail", "unknown"]  # inclusion not met; exclusion capped


def test_general_cns_criteria_are_not_capped():
    # Row 10: active CNS metastases (anticonvulsants are not seizures). Row 15: intracranial lesions.
    assert matcher.cns_unsettled(PATIENT, ROWS["10"]["criterion"]) == []
    assert matcher.cns_unsettled(PATIENT, ROWS["15"]["criterion"]) == []


def test_item_mentioned_in_summary_is_not_capped():
    patient = PATIENT + "\nNo history of seizures. No leptomeningeal disease on MRI."
    assert matcher.cns_unsettled(patient, ROWS["3"]["criterion"]) == []
    assert matcher.cns_unsettled(patient, ROWS["27"]["criterion"]) == ["meningitis"]


@live
def test_stage_iii_without_lmd_live():
    r = asyncio.run(matcher.match_criterion(PATIENT, STAGE_III))
    assert r["model"] != "error", r
    assert r["verdict"] == "fail", r
