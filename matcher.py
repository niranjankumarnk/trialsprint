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

import logging
import re

import llm

log = logging.getLogger("trialsprint.matcher")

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

Confidence: "high" if the answer follows directly from explicit patient facts
(or the information is plainly absent). "low" if the criterion is ambiguous,
needs clinical interpretation, the patient fact is borderline, or you are unsure
which status applies.

Return ONLY a JSON object, no prose:
{"status": "met" | "not_met" | "unknown" | "not_applicable",
 "confidence": "high" | "low",
 "reason": "one sentence citing the patient fact, or what is missing",
 "question": "if unknown: one plain-language question to ask the patient or care team; otherwise empty string"}"""

SECOND_PASS_EFFORT = "high"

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


ULN_PAT = r"\bULN\b|upper limits? of (the )?normal"


def uln_mismatch(patient: str, criterion_text: str) -> bool:
    """Criterion thresholds are relative to the lab's upper limit of normal, but the
    patient summary only has absolute values. Converting would need the ULN."""
    return bool(re.search(ULN_PAT, criterion_text, re.I)) and not re.search(ULN_PAT, patient, re.I)


def _result(verdict, reason, question, model, not_applicable=False, confidence="high") -> dict:
    return {
        "verdict": verdict,
        "reason": reason,
        "question": question,
        "model": model,
        "not_applicable": not_applicable,
        "confidence": confidence,
        "first_pass": None,
        "second_pass": None,
        "passes": None,  # "agreed" / "disagreed" when a second pass ran
        "changed": False,
    }


async def _ask(patient: str, criterion: dict, effort: str | None = None) -> dict:
    """One model judgement of one criterion, converted to a verdict."""
    user = (
        f"PATIENT SUMMARY:\n{patient}\n\n"
        f"CRITERION TYPE: {criterion['type']}\n"
        f"CRITERION: {criterion['text']}"
    )
    data, model = await llm.chat_json(
        [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        max_tokens=8000 if effort else 1500,
        reasoning_effort=effort,
        timeout=150 if effort else None,
    )
    status = str(data.get("status", "")).strip().lower().replace(" ", "_").replace("-", "_")
    verdict = VERDICTS.get((criterion["type"], status), "unknown")
    reason = str(data.get("reason", "")).strip() or "No reason given."
    question = str(data.get("question", "") or "").strip() if verdict == "unknown" else ""
    if verdict == "unknown" and not question:
        question = f"Can you confirm: {criterion['text']}"
    # Missing or odd confidence counts as low, so it gets the second look.
    confidence = "high" if str(data.get("confidence", "")).strip().lower() == "high" else "low"
    return _result(verdict, reason, question, model, status == "not_applicable", confidence)


def _summary(r: dict) -> dict:
    return {k: r[k] for k in ("verdict", "confidence", "model", "reason")}


async def match_criterion(patient: str, criterion: dict) -> dict:
    """First pass with default reasoning; low-confidence answers get one second
    pass with higher reasoning effort. If the passes disagree, the verdict is
    "unknown" with a question (see combine_passes)."""
    scale = scale_mismatch(patient, criterion["text"])
    if scale:
        return _result(
            "unknown",
            f"The criterion uses {scale}, but the patient summary only reports a different scale; scales are not converted.",
            f"What is the patient's {scale} score?",
            "rule:scale-mismatch",
        )
    if uln_mismatch(patient, criterion["text"]):
        return _result(
            "unknown",
            "The criterion is stated relative to the upper limit of normal (ULN), but the patient summary "
            "gives absolute values without the lab's ULN; values are not converted.",
            "What are these lab values expressed as a multiple of the upper limit of normal (x ULN), "
            "or what are the lab's reference upper limits?",
            "rule:unit-mismatch",
        )

    try:
        first = await _ask(patient, criterion)
    except Exception as exc:  # noqa: BLE001
        return _result(
            "unknown",
            f"Could not be evaluated (model error: {type(exc).__name__}).",
            "Review this criterion manually.",
            "error",
        )
    first["first_pass"] = _summary(first)
    if first["confidence"] == "high":
        return first

    try:
        second = await _ask(patient, criterion, effort=SECOND_PASS_EFFORT)
    except Exception as exc:  # noqa: BLE001
        first["second_pass"] = {"error": type(exc).__name__}
        return first
    return combine_passes(first, second, criterion)


def combine_passes(first: dict, second: dict, criterion: dict) -> dict:
    """Both passes must agree. If they disagree the verdict is "unknown" and the
    criterion gets a question, rather than trusting either pass."""
    agreed = first["verdict"] == second["verdict"]
    if agreed:
        out = dict(second)
    else:
        question = second.get("question") or first.get("question") or \
            f"Can you confirm whether this applies to the patient: {criterion['text']}"
        out = _result(
            "unknown",
            f"The two checks disagreed ({first['verdict']} vs {second['verdict']}), so this needs confirmation. "
            f"First: {first['reason']} Second: {second['reason']}",
            question,
            second["model"],
            confidence="low",
        )
    out["first_pass"] = _summary(first)
    out["second_pass"] = _summary(second)
    out["passes"] = "agreed" if agreed else "disagreed"
    out["changed"] = out["verdict"] != first["verdict"]
    log.info(
        "second pass | %s | 1st %s (%s) / 2nd %s (%s) -> %s | %.70s",
        criterion["type"], first["verdict"], first["model"], second["verdict"], second["model"],
        out["passes"].upper(), criterion["text"],
    )
    return out


def second_pass_report(results: list[dict | None]) -> dict:
    """How often the second pass ran, changed the verdict, and which models served it."""
    from collections import Counter

    done = [r for r in results if r]
    second = [r for r in done if r.get("second_pass") and "verdict" in r["second_pass"]]
    changed = [r for r in second if r["changed"]]
    return {
        "criteria": len(done),
        "second_pass_runs": len(second),
        "second_pass_errors": sum(1 for r in done if r.get("second_pass") and "error" in r["second_pass"]),
        "agreed": sum(1 for r in second if r.get("passes") == "agreed"),
        "disagreed_set_to_unknown": sum(1 for r in second if r.get("passes") == "disagreed"),
        "changed": len(changed),
        "changed_share": round(len(changed) / len(second), 3) if second else 0.0,
        "transitions": dict(Counter(f"{r['first_pass']['verdict']}->{r['verdict']}" for r in changed)),
        "first_pass_models": dict(Counter(r["first_pass"]["model"] for r in done if r.get("first_pass"))),
        "second_pass_models": dict(Counter(r["second_pass"]["model"] for r in second)),
        "same_model_both_passes": sum(1 for r in second if r["first_pass"]["model"] == r["second_pass"]["model"]),
    }
