"""Split a trial's eligibility text into single criteria tagged inclusion/exclusion."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import llm

CACHE_DIR = Path(__file__).resolve().parent / "cache" / "criteria"
MAX_CRITERIA = 60  # keep one huge protocol from dominating a run

SYSTEM = """You split clinical trial eligibility text into single, self-contained criteria.

Return ONLY a JSON object, no prose, in exactly this shape:
{"criteria": [{"type": "inclusion", "text": "..."}, {"type": "exclusion", "text": "..."}]}

Rules:
- "type" is "inclusion" or "exclusion", taken from the section the criterion sits in.
- One criterion per item. Keep the original wording; trim bullets and numbering.
- If a bullet has sub-bullets that are options or details of it (e.g. a list of
  allowed histologies or lab thresholds), fold them into that one criterion's text.
- If the text has separate cohorts, modules, parts or arms with their own
  criteria, prefix each cohort-specific criterion with its label in square
  brackets, e.g. "[Module 2 - AML/MDS] Diagnosis of AML or MDS".
- Skip headings, notes and boilerplate that are not criteria.
- Keep the order of the source text."""


def _cache_path(nct_id: str, text: str) -> Path:
    # Prompt is part of the key so prompt changes invalidate old splits.
    digest = hashlib.sha256((SYSTEM + text).encode()).hexdigest()[:12]
    return CACHE_DIR / f"{nct_id}_{digest}.json"


def _clean(raw: dict) -> list[dict]:
    out = []
    for item in raw.get("criteria", []):
        if not isinstance(item, dict):
            continue
        ctype = str(item.get("type", "")).strip().lower()
        text = str(item.get("text", "")).strip()
        if ctype in ("inclusion", "exclusion") and text:
            out.append({"type": ctype, "text": text})
    return out[:MAX_CRITERIA]


async def split_criteria(nct_id: str, eligibility_text: str) -> list[dict]:
    path = _cache_path(nct_id, eligibility_text)
    if path.exists():
        cached = json.loads(path.read_text())
        llm.trace({"agent": "criteria splitter", "note": nct_id, "model": "cache (no model)", "s": 0, "cost": 0,
                   "tokens": 0, "effort": "", "result": f"{len(cached)} criteria from cache"})
        return cached

    with llm.agent("criteria splitter", nct_id):
        data, _model = await llm.chat_json(
            [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": eligibility_text},
            ],
            max_tokens=12000,
            reasoning_effort="none",  # mechanical task; reasoning ate the whole budget on long protocols
        )
    criteria = _clean(data)
    if criteria:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(criteria, indent=1))
    return criteria
