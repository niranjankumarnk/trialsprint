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

import asyncio
import logging
import os
import re

import llm

log = logging.getLogger("trialsprint.matcher")

RULES = """Decide whether the criterion's condition is TRUE for this patient:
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

Brain and CNS rule: a summary stating "no brain metastases" settles criteria
about brain, intracranial or CNS metastases in general. It does NOT settle
leptomeningeal disease (LMD), carcinomatous meningitis, spinal cord involvement
or seizures: those items are unknown unless the summary mentions them. But if
another part of the criterion clearly decides it against the patient (an
inclusion clearly not met, or an exclusion clearly met), answer from that part:
e.g. "stage III without LMD" is not_met for a stage IV patient.

Confidence: "high" if the answer follows directly from explicit patient facts
(or the information is plainly absent). "low" if the criterion is ambiguous,
needs clinical interpretation, the patient fact is borderline, or you are unsure
which status applies."""

FIELDS = """"status": "met" | "not_met" | "unknown" | "not_applicable",
 "confidence": "high" | "low",
 "reason": "one sentence citing the patient fact, or what is missing",
 "question": "if unknown: one plain-language question to ask the patient or care team; otherwise empty string\""""

SYSTEM = f"""You check one clinical trial eligibility criterion against a patient summary.

{RULES}

Return ONLY a JSON object, no prose:
{{{FIELDS}}}"""

BATCH_SYSTEM = f"""You check several clinical trial eligibility criteria against one patient summary.
The criteria are numbered. Judge each one independently with these rules.

{RULES}

Return ONLY a JSON object, no prose, with exactly one entry per criterion id:
{{"results": [{{"id": 1, {FIELDS}}}, ...]}}"""

SECOND_PASS_EFFORT = "high"
BATCH_SIZE = int(os.getenv("TRIALSPRINT_BATCH", "10"))  # criteria per call; 1 = single-call mode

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
    with llm.agent("second pass" if effort else "screener"):
        data, model = await llm.chat_json(
            [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
            # Reasoning tokens count toward max_tokens; 1500 cut off ~4% of replies.
            max_tokens=8000 if effort else 4000,
            reasoning_effort=effort,
            timeout=150 if effort else None,
        )
    r = _convert(criterion, data, model)
    r["via"] = "single"
    return r


def _convert(criterion: dict, data: dict, model: str) -> dict:
    """Model JSON for one criterion -> result dict. Raises ValueError if unusable."""
    if not isinstance(data, dict) or "status" not in data:
        raise ValueError("no status")
    status = str(data.get("status", "")).strip().lower().replace(" ", "_").replace("-", "_")
    if status not in ("met", "not_met", "unknown", "not_applicable"):
        raise ValueError(f"bad status {status!r}")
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


# CNS items that "no brain metastases" does not settle. Each is unknown unless
# the patient summary mentions it.
CNS_ITEMS = {
    "leptomeningeal disease": r"leptomening|\bLMD\b|meningeal",
    "meningitis": r"meningitis|meningeal carcinomatosis",
    "spinal cord involvement or compression": r"spinal cord|cord compression",
    "seizures": r"seizure|epilep",
}


def cns_unsettled(patient: str, criterion_text: str) -> list[str]:
    """Specific CNS items the criterion names but the patient summary does not mention."""
    return [name for name, pat in CNS_ITEMS.items()
            if re.search(pat, criterion_text, re.I) and not re.search(pat, patient, re.I)]


def cap_cns(patient: str, criterion: dict, r: dict) -> dict:
    """CNS rule, applied after the model's final verdict. If the criterion names
    leptomeningeal disease, meningitis, spinal cord involvement or seizures that
    the summary does not mention, the result can only be fail (some other part
    clearly fails) or unknown with a question; never pass."""
    missing = cns_unsettled(patient, criterion["text"])
    if not missing or r.get("cns_capped") or r["verdict"] in ("fail", "skipped"):
        return r
    items = " or ".join(missing)
    question = f"Has the patient ever had {items}?"
    out = dict(r)
    out.update(
        verdict="unknown",
        not_applicable=False,
        cns_capped=True,
        reason=(f"The criterion names {items}, which the patient summary does not mention "
                f"(\"no brain metastases\" does not settle it), and no other part of it clearly fails. "
                f"Model ({r['verdict']}): {r['reason']}"),
        question=f"{r['question']} Also: {question}" if r["verdict"] == "unknown" and r.get("question")
        and question not in r["question"] else question,
    )
    log.info("cns cap | model said %s -> unknown | %.70s", r["verdict"], criterion["text"])
    return out


# Exclusion criteria written as a positive requirement ("Not pregnant and not
# nursing", "Must be > 28 days beyond major surgery", "Adequate washout"). The
# registry text files them under exclusions, so "met" would rule the patient out
# for meeting a requirement. Which reading the protocol means cannot be told
# from the text, so neither verdict is safe. "Must not have X" is a normal
# exclusion and is not matched. Found in 6 of 3,120 cached exclusions.
REQUIREMENT_WORDING = re.compile(r"""^(?:\[[^\]]*\]\s*)?(?:
    (?:patients?|subjects?|participants?)\s+(?:must|should|shall)\s+(?!not\b)(?:be|have)\b
  | (?:must|should|shall)\s+(?!not\b)(?:be|have)\b
  | (?:is|are)\s+willing\b | willing\s+(?:and\s+able\s+)?to\b | able\s+to\b | agrees?\s+to\b
  | adequate\b
  | not\s+(?:be\s+)?(?:pregnant|breast[-\s]?feeding|nursing|lactating)\b
  | negative\s+(?:serum\s+|urine\s+)?pregnancy\s+test\b
  | (?:has|have)\s+(?:signed|provided|given)\b
  | signed\s+(?:written\s+)?informed\s+consent\b
)""", re.I | re.X)


def wording_conflict(criterion: dict) -> bool:
    return criterion.get("type") == "exclusion" and bool(REQUIREMENT_WORDING.search(criterion["text"].strip()))


def rule_result(patient: str, criterion: dict) -> dict | None:
    """Code-level guards (wording, scales, units), applied before any model call.
    Specific CNS items are handled after the model call instead (cap_cns), so a
    clear fail elsewhere in the criterion still wins."""
    if wording_conflict(criterion):
        r = _result(
            "unknown",
            "Listed as an exclusion but worded as a requirement, so it is unclear whether meeting it rules the "
            "patient in or out. Not decided by the model; check the protocol wording.",
            f"Protocol check: is \"{criterion['text'][:120]}\" really an exclusion criterion?",
            "rule:wording-conflict",
        )
        r["wording_flag"] = True  # a protocol question, not a patient question: kept out of Top questions
        return r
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
    return None


# ---------------------------------------------------------------- batching

async def _ask_batch(patient: str, crits: list[dict], effort: str | None = None) -> list[dict | None]:
    """One call judging several criteria. Returns one result per criterion, or
    None where the reply was missing or malformed for that criterion."""
    listing = "\n".join(f"{i}. [{c['type']}] {c['text']}" for i, c in enumerate(crits, 1))
    user = f"PATIENT SUMMARY:\n{patient}\n\nCRITERIA:\n{listing}"
    try:
        with llm.agent("second pass" if effort else "screener"):
            data, model = await llm.chat_json(
                [{"role": "system", "content": BATCH_SYSTEM}, {"role": "user", "content": user}],
                # Reasoning counts toward the limit; 1000 + 450/criterion cut off ~6% of batches.
                max_tokens=(16000 if effort else 3000 + 1000 * len(crits)),
                reasoning_effort=effort,
                timeout=180 if effort else 90,
                attempts=1,  # a malformed batch goes to the single-call fallback instead
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("batch of %d failed (%s); falling back to single calls", len(crits), type(exc).__name__)
        return [None] * len(crits)

    items = data.get("results")
    out: list[dict | None] = [None] * len(crits)
    if not isinstance(items, list):
        log.warning("batch of %d had no results list; falling back to single calls", len(crits))
        return out
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            i = int(item.get("id")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(crits) and out[i] is None:
            try:
                out[i] = _convert(crits[i], item, model)
                out[i]["via"] = "batch"
            except ValueError:
                pass
    missing = sum(r is None for r in out)
    if missing:
        log.warning("batch of %d: %d items missing or malformed; those use single calls", len(crits), missing)
    return out


async def match_batch(patient: str, crits: list[dict]) -> list[dict]:
    """Batched equivalent of match_criterion for criteria of one trial.

    First pass: one call for all criteria. Second pass: one high-effort call for
    the low-confidence ones; disagreeing passes become unknown (combine_passes).
    Any criterion whose batch answer is missing or malformed goes through the
    single-call path instead (marked via="single-fallback")."""
    results: list[dict | None] = [rule_result(patient, c) for c in crits]
    for r in results:
        if r:
            r["via"] = "rule"
    todo = [i for i, r in enumerate(results) if r is None]
    if not todo:
        return results  # type: ignore[return-value]

    first = await _ask_batch(patient, [crits[i] for i in todo])
    fallback = [i for i, r in zip(todo, first) if r is None]
    ok = [(i, r) for i, r in zip(todo, first) if r is not None]
    for i, r in ok:
        r["first_pass"] = _summary(r)
        results[i] = r

    low = [i for i, r in ok if r["confidence"] == "low"]
    if low:
        second = await _ask_batch(patient, [crits[i] for i in low], effort=SECOND_PASS_EFFORT)
        retry_second = []
        for i, s in zip(low, second):
            if s is None:
                retry_second.append(i)
            else:
                results[i] = combine_passes(results[i], s, crits[i])
                results[i]["via"] = "batch"

        async def single_second(i: int) -> None:
            try:
                s = await _ask(patient, crits[i], effort=SECOND_PASS_EFFORT)
                results[i] = combine_passes(results[i], s, crits[i])
            except Exception as exc:  # noqa: BLE001
                results[i]["second_pass"] = {"error": type(exc).__name__}
            results[i]["via"] = "batch+single-second"

        await asyncio.gather(*(single_second(i) for i in retry_second))

    async def single(i: int) -> None:
        results[i] = await match_criterion(patient, crits[i])
        results[i]["via"] = "single-fallback"

    await asyncio.gather(*(single(i) for i in fallback))
    return [cap_cns(patient, c, r) for c, r in zip(crits, results)]  # type: ignore[arg-type]


def chunks(indices: list[int], size: int) -> list[list[int]]:
    """Split into evenly sized chunks of at most `size` (12 -> 6+6, not 10+2)."""
    if not indices:
        return []
    n = -(-len(indices) // max(size, 1))
    k, m = divmod(len(indices), n)
    out, start = [], 0
    for j in range(n):
        end = start + k + (1 if j < m else 0)
        out.append(indices[start:end])
        start = end
    return out


async def match_criterion(patient: str, criterion: dict) -> dict:
    """Match one criterion (single call, second pass if low confidence), then the CNS cap."""
    return cap_cns(patient, criterion, await _match_one(patient, criterion))


async def _match_one(patient: str, criterion: dict) -> dict:
    """First pass with default reasoning; low-confidence answers get one second
    pass with higher reasoning effort. If the passes disagree, the verdict is
    "unknown" with a question (see combine_passes)."""
    rule = rule_result(patient, criterion)
    if rule:
        rule["via"] = "rule"
        return rule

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
