"""Scale mismatch rule: never convert between clinical scales.

Offline tests check the code-level guard. Live tests (need FIREWORKS_API_KEY)
check the full matcher, including the prompt rule for unit mismatches.
"""
import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from matcher import match_criterion, scale_mismatch  # noqa: E402

PATIENT = (
    "Invented demo patient. Age 62, female. NSCLC adenocarcinoma stage IV. "
    "ECOG performance status: 1. Creatinine 80 umol/L. AST 28 U/L."
)
live = pytest.mark.skipif(not os.getenv("FIREWORKS_API_KEY") and not Path(".env").exists(),
                          reason="needs FIREWORKS_API_KEY")


def test_karnofsky_vs_ecog_is_mismatch():
    assert scale_mismatch(PATIENT, "Karnofsky Performance Status > 80") is not None


def test_kps_abbreviation_is_mismatch():
    assert scale_mismatch(PATIENT, "KPS >= 70%") is not None


def test_either_scale_allowed_is_not_mismatch():
    assert scale_mismatch(PATIENT, "ECOG 0-1 or Karnofsky >= 70") is None


def test_same_scale_is_not_mismatch():
    assert scale_mismatch(PATIENT, "ECOG performance status 0 to 1") is None


def test_patient_without_any_scale_is_left_to_model():
    assert scale_mismatch("Age 62, female.", "Karnofsky > 80") is None


def test_karnofsky_gt_80_verdict_is_unknown_with_question():
    r = asyncio.run(match_criterion(PATIENT, {"type": "inclusion", "text": "Karnofsky Performance Status > 80"}))
    assert r["verdict"] == "unknown"
    assert "karnofsky" in r["question"].lower()


@live
def test_unit_mismatch_live_is_unknown():
    r = asyncio.run(match_criterion(PATIENT, {"type": "inclusion", "text": "Serum creatinine <= 1.5 mg/dL"}))
    assert r["model"] != "error", r  # a model error also yields "unknown"; don't count it as a pass
    assert r["verdict"] == "unknown", r
    assert r["question"]


def test_uln_criterion_without_patient_uln_is_unknown():
    r = asyncio.run(match_criterion(PATIENT, {"type": "inclusion", "text": "AST <= 2.5 x upper limit of normal (ULN)"}))
    assert r["verdict"] == "unknown", r
    assert r["model"] == "rule:unit-mismatch"


def test_uln_guard_off_when_patient_gives_uln():
    from matcher import uln_mismatch
    assert not uln_mismatch(PATIENT + " AST 0.7 x ULN.", "AST <= 2.5 x ULN")


@live
def test_matched_criterion_reports_first_pass_model():
    r = asyncio.run(match_criterion(PATIENT, {"type": "inclusion", "text": "ECOG performance status 0-1"}))
    assert r["model"] != "error", r
    assert r["verdict"] == "pass"
    assert r["first_pass"]["model"]
    assert r["confidence"] in ("high", "low")
