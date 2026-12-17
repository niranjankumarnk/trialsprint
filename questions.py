"""Merge 'unknown' questions that ask for the same information, and rank them.

Grouping is done by the model in chunks; groups from different chunks are then
grouped again by their merged question, so this scales to thousands of questions.
"""
from __future__ import annotations

import asyncio
import re

import llm

CHUNK = 200

SYSTEM = """You merge questions that ask for the same piece of patient information.

You get a numbered list of questions. Group together the ones that would be
answered by the same fact about the patient (e.g. "Any hepatitis B?" and
"Does the patient have active HBV or HCV infection?" ask about hepatitis status;
"Karnofsky score?" and "What is the KPS?" are the same). Merge questions about
the same underlying fact even if their time windows or thresholds differ
("any other cancer in the past 3 years?" and "ever had another cancer?" are
both cancer history); the merged question must then ask for enough detail to
answer all of them (e.g. "Has the patient ever had another cancer? If so, which
and when?"). Do not merge questions about different facts just because they are
on a similar topic (hepatitis status and HIV status are different facts).

Return ONLY a JSON object:
{"groups": [{"question": "one clear, plain-language question covering the group", "ids": [1, 4, 9]}]}
Every id must appear in exactly one group."""


def _norm(q: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", q.lower()).strip()


async def _group_call(questions: list[str]) -> list[dict]:
    listing = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
    try:
        with llm.agent("question merger", f"{len(questions)} questions"):
            data, _ = await llm.chat_json(
                [{"role": "system", "content": SYSTEM}, {"role": "user", "content": listing}],
                max_tokens=8000,
                reasoning_effort="none",
            )
        raw = data.get("groups", [])
    except Exception:  # noqa: BLE001
        raw = []
    seen: set[int] = set()
    groups = []
    for g in raw if isinstance(raw, list) else []:
        if not isinstance(g, dict):
            continue
        ids = [i - 1 for i in g.get("ids", []) if isinstance(i, int) and 1 <= i <= len(questions) and i - 1 not in seen]
        if not ids:
            continue
        seen.update(ids)
        groups.append({"question": str(g.get("question") or questions[ids[0]]).strip(), "ids": ids})
    # Anything the model dropped stays as its own group.
    groups += [{"question": questions[i], "ids": [i]} for i in range(len(questions)) if i not in seen]
    return groups


async def group_questions(questions: list[str]) -> list[dict]:
    """Return [{question, ids}] where ids index into `questions`."""
    if not questions:
        return []
    # Exact duplicates first (cheap, no model call).
    uniq: dict[str, int] = {}
    uniq_q: list[str] = []
    members: list[list[int]] = []
    for i, q in enumerate(questions):
        k = _norm(q)
        if k not in uniq:
            uniq[k] = len(uniq_q)
            uniq_q.append(q)
            members.append([])
        members[uniq[k]].append(i)

    if len(uniq_q) <= CHUNK:
        groups = await _group_call(uniq_q)
    else:
        chunks = [uniq_q[s : s + CHUNK] for s in range(0, len(uniq_q), CHUNK)]
        parts = await asyncio.gather(*(_group_call(c) for c in chunks))
        first = [
            {"question": g["question"], "ids": [ci * CHUNK + i for i in g["ids"]]}
            for ci, part in enumerate(parts)
            for g in part
        ]
        merged = await group_questions([g["question"] for g in first])
        groups = [
            {"question": m["question"], "ids": [i for gi in m["ids"] for i in first[gi]["ids"]]}
            for m in merged
        ]
    return [{"question": g["question"], "ids": [o for u in g["ids"] for o in members[u]]} for g in groups]
