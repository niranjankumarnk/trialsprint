"""Compare one criterion against the patient summary.

The model only judges whether the criterion's condition is true for the patient
("met" / "not_met" / "unknown"). Turning that into pass/fail is done here in
code, so exclusion criteria cannot be flipped by mistake:
  inclusion met -> pass, inclusion not_met -> fail
  exclusion met -> fail, exclusion not_met -> pass
  not_applicable (patient clearly outside the criterion's subgroup) -> pass
  anything unknown -> unknown

Scale mismatch rule: if a criterion is stated on a different clinical scale or
unit than the patient summary uses (e.g. Karnofsky vs ECOG), the verdict is
"unknown" and the question asks for the value on the criterion's scale. Never
convert. Named scales are enforced in code (scale_mismatch) before any model
call; other unit mismatches are enforced by the prompt.
"""
from __future__ import annotations

import re

import llm

SYSTEM = """You check one clinical trial eligibility criterion against a patient summary.

Decide whether the criterion's condition is TRUE for this patient:
- "met": the summary clearly states facts showing the condition is true.
- "not_met": the summary clearly states facts showing the condition is false.
- "unknown": the summary does not contain the information needed.
- "not_applicable": the criterion only applies to a subgroup or cohort
  (e.g. "[Module 2 - AML/MDS] ...", "women of childbearing potential must ...")
  and the summary clearly shows the patient is NOT in that subgroup.

Strict rule: never guess. If the summary does not mention it, the answer is
"unknown". Absence of a mention is NOT evidence (e.g. if the summary does not
mention hepatitis B, "history of hepatitis B" is unknown, not not_met).
Simple arithmetic and standard definitions are fine (age 62 meets "18 or older";
ECOG 1 meets "ECOG 0-1"; "non-squamous adenocarcinoma" is NSCLC).

Scale and unit rule: if the criterion uses a different scale or unit than the
patient summary (e.g. Karnofsky vs ECOG, mg/dL vs umol/L, "x ULN" vs an absolute
value without the lab's upper limit of normal), the status MUST be "unknown"
and the question must ask for the value on the criterion's scale or unit.
Never convert between clinical scales or units.

Return ONLY a JSON object, no prose:
{"status": "met" | "not_met" | "unknown" | "not_applicable",
 "reason": "one sentence citing the patient fact, or what is missing",
 "question": "if unknown: one plain-language question to ask the patient or care team; otherwise empty string"}"""

VERDICTS = {
    ("inclusion", "met"): "pass",
    ("inclusion", "not_met"): "fail",
    ("exclusion", "met"): "fail",
    ("exclusion", "not_met"): "pass",
    ("inclusion", "not_applicable"): "pass",
    ("exclusion", "not_applicable"): "pass",
}

# Clinical scales that measure the same thing differently. Never converted.
SCALES = {
    "Karnofsky performance status (KPS)": [r"karnofsky", r"\bKPS\b"],
    "ECOG performance status": [r"\bECOG\b", r"\bzubrod\b"],
    "Lansky play-performance score": [r"\blansky\b"],
    "WHO performance status": [r"\bWHO\s+(performance|PS)\b"],
}


def _scales_in(text: str) -> set[str]:
    return {name for name, pats in SCALES.items() if any(re.search(p, text, re.I) for p in pats)}


def scale_mismatch(patient: str, criterion_text: str) -> str | None:
    """Return the scale to ask about if the criterion only uses scales the patient lacks.

    "ECOG 0-1 or KPS >= 70" with an ECOG patient is fine (one scale matches).
    "KPS > 80" with an ECOG-only patient is a mismatch.
    """
    wanted = _scales_in(criterion_text)
    if not wanted:
        return None
    have = _scales_in(patient)
    if wanted & have or not have:
        # Either a scale matches, or the patient has no scale at all (plain
        # missing info, the model will return unknown).
        return None
    return sorted(wanted)[0]


def _result(verdict, reason, question, model, not_applicable=False) -> dict:
    return {
        "verdict": verdict,
        "reason": reason,
        "question": question,
        "model": model,
        "not_applicable": not_applicable,
    }


async def match_criterion(patient: str, criterion: dict) -> dict:
    scale = scale_mismatch(patient, criterion["text"])
    if scale:
        return _result(
            "unknown",
            f"The criterion uses {scale}, but the patient summary only reports a different scale; scales are not converted.",
            f"What is the patient's {scale} score?",
            "rule:scale-mismatch",
        )

    user = (
        f"PATIENT SUMMARY:\n{patient}\n\n"
        f"CRITERION TYPE: {criterion['type']}\n"
        f"CRITERION: {criterion['text']}"
    )
    try:
        data, model = await llm.chat_json(
            [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
            max_tokens=1500,
        )
    except Exception as exc:  # noqa: BLE001
        return _result(
            "unknown",
            f"Could not be evaluated (model error: {type(exc).__name__}).",
            "Review this criterion manually.",
            "error",
        )

    status = str(data.get("status", "")).strip().lower().replace(" ", "_").replace("-", "_")
    verdict = VERDICTS.get((criterion["type"], status), "unknown")
    reason = str(data.get("reason", "")).strip() or "No reason given."
    question = str(data.get("question", "") or "").strip() if verdict == "unknown" else ""
    if verdict == "unknown" and not question:
        question = f"Can you confirm: {criterion['text']}"
    return _result(verdict, reason, question, model, status == "not_applicable")
