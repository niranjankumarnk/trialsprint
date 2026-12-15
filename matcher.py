"""Compare one criterion against the patient summary.

The model only judges whether the criterion's condition is true for the patient
("met" / "not_met" / "unknown"). Turning that into pass/fail is done here in
code, so exclusion criteria cannot be flipped by mistake:
  inclusion met -> pass, inclusion not_met -> fail
  exclusion met -> fail, exclusion not_met -> pass
  not_applicable (patient clearly outside the criterion's subgroup) -> pass
  anything unknown -> unknown
"""
from __future__ import annotations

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


async def match_criterion(patient: str, criterion: dict) -> dict:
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
        return {
            "verdict": "unknown",
            "reason": f"Could not be evaluated (model error: {type(exc).__name__}).",
            "question": "Review this criterion manually.",
            "model": "error",
            "not_applicable": False,
        }

    status = str(data.get("status", "")).strip().lower().replace(" ", "_").replace("-", "_")
    verdict = VERDICTS.get((criterion["type"], status), "unknown")
    reason = str(data.get("reason", "")).strip() or "No reason given."
    question = str(data.get("question", "") or "").strip() if verdict == "unknown" else ""
    if verdict == "unknown" and not question:
        question = f"Can you confirm: {criterion['text']}"
    return {
        "verdict": verdict,
        "reason": reason,
        "question": question,
        "model": model,
        "not_applicable": status == "not_applicable",
    }
