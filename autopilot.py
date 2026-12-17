"""Autopilot interview: agents that do a trial coordinator's follow-up work.

  questioner      picks the next question: the one that could unlock the most
                  closest matches (impact.py; rule-based, no model call)
  chart agent     answers it from the patient's chart, and must quote the chart
  grounding check code, not a model: the quote must appear in the chart word for
                  word, or the answer is treated as "not documented"
  screener        re-checks only the criteria the answer touches (matcher.py)

The loop in main.py stops when no question could unlock another closest
match, when the chart cannot answer anything left, or after max_rounds.
"""
from __future__ import annotations

import re

import llm

CHART_SYSTEM = """You are a chart agent. You answer one screening question about a patient using ONLY the chart you are given.

Rules:
- Use only facts written in the chart. Never infer, assume or use typical values.
- A "no" counts only if the chart states it explicitly (e.g. "No history of seizures"). That something is not mentioned is NOT a no: then that part is not documented.
- Questions that ask for a judgement the chart does not state (e.g. "any condition that could affect compliance or the results") are not documented unless the chart states that judgement.
- If the question asks several things and the chart explicitly answers at least one part, set "documented" to true, answer those parts, and say plainly which parts are not documented.
- If the chart answers no part of the question, set "documented" to false.
- "quote" must be copied word for word from the chart (one sentence or phrase that supports the answer).
- Keep "answer" short and factual, written as a statement about the patient.

Reply with JSON only:
{"documented": true or false, "answer": "...", "quote": "exact text from the chart"}"""


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def grounded(quote: str, chart: str) -> bool:
    """The quote must appear in the chart word for word (ignoring case and spacing)."""
    q = _norm(quote).strip(" .\"'")
    return len(q) >= 8 and q in _norm(chart)


async def ask_chart(chart: str, question: str) -> dict:
    """Ask the chart agent; returns {documented, answer, quote, grounded, model}."""
    with llm.agent("chart agent", question[:80]):
        data, model = await llm.chat_json(
            [{"role": "system", "content": CHART_SYSTEM},
             {"role": "user", "content": f"CHART:\n{chart}\n\nQUESTION: {question}"}],
            max_tokens=4000,
            reasoning_effort="none",
        )
    documented = bool(data.get("documented")) and bool(str(data.get("answer", "")).strip())
    answer = str(data.get("answer", "")).strip()
    quote = str(data.get("quote", "")).strip()
    ok = documented and grounded(quote, chart)
    llm.trace({"agent": "grounding check", "note": question[:80], "model": "rule (no model)", "s": 0, "cost": 0,
               "tokens": 0, "effort": "",
               "result": "quote found in chart" if ok else ("not documented" if not documented else "quote NOT in chart: rejected")})
    return {
        "documented": ok,
        "answer": answer if ok else "Not documented in the chart.",
        "quote": quote if ok else "",
        "rejected": documented and not ok,  # the agent claimed an answer it could not quote
        "model": model,
    }
