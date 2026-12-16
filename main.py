"""TrialSprint API.

POST /run        streams screening progress (SSE)
POST /questions  top merged questions for the unknowns of a run
POST /answer     adds an answer to the patient summary and re-runs only the
                 affected criteria (SSE)
GET  /stats      totals since server start
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

import llm
import matcher
from criteria import split_criteria
from matcher import chunks, match_batch, match_criterion, second_pass_report
from questions import group_questions
from scoring import rank, score_trial
from trials import fetch_trials, prefilter

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
STATIC = Path(__file__).resolve().parent / "static"
TOP_QUESTIONS = 5
MAX_RUNS_KEPT = 5
app = FastAPI(title="TrialSprint")


# ---------------------------------------------------------------- run state

@dataclass
class RunState:
    id: str
    patient: str
    condition: str
    trials: list[dict] = field(default_factory=list)
    criteria: list[list[dict]] = field(default_factory=list)
    results: list[list[dict | None]] = field(default_factory=list)
    stats: llm.Stats = field(default_factory=llm.Stats)
    elapsed: float = 0.0
    checked: int = 0
    groups: dict[str, dict] = field(default_factory=dict)

    def score(self, ti: int) -> dict:
        rows = [{"criterion": c, **r} for c, r in zip(self.criteria[ti], self.results[ti]) if r]
        return score_trial(self.trials[ti], rows)

    def all_results(self) -> list[dict | None]:
        return [r for rs in self.results for r in rs]

    def ranking(self) -> list[dict]:
        return rank([self.score(i) for i in range(len(self.trials))])


RUNS: OrderedDict[str, RunState] = OrderedDict()


def get_run(run_id: str) -> RunState:
    if run_id not in RUNS:
        raise HTTPException(404, "Unknown run_id (the server keeps the last few runs in memory).")
    return RUNS[run_id]


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def stream(state: RunState, work):
    """Run `work(q)` and stream whatever it puts on the queue as SSE, then a ranking."""
    q: asyncio.Queue = asyncio.Queue()
    started = time.perf_counter()
    token = llm.current_run_stats.set(state.stats)  # tasks created below inherit this

    def payload() -> dict:
        d = state.stats.to_dict()
        d["elapsed_s"] = round(state.elapsed + time.perf_counter() - started, 1)
        d["criteria_checked"] = state.checked
        return d

    async def runner():
        try:
            await work(q)
        except Exception as exc:  # noqa: BLE001
            await q.put(("error", {"message": f"{type(exc).__name__}: {exc}"}))
        finally:
            await q.put((None, None))

    task = asyncio.create_task(runner())
    try:
        while True:
            event, data = await q.get()
            if event is None:
                break
            data["stats"] = payload()
            yield sse(event, data)
        took = time.perf_counter() - started
        state.elapsed += took
        llm.GLOBAL_STATS.total_time += took
        started = time.perf_counter()  # payload() reads this; avoid counting `took` twice
        if state.trials:
            yield sse("done", {"ranking": state.ranking(), "stats": payload(),
                               "second_pass": second_pass_report(state.all_results())})
    finally:
        task.cancel()  # client disconnected: stop outstanding work
        try:
            llm.current_run_stats.reset(token)
        except ValueError:
            pass


SKIPPED = {
    "verdict": "skipped",
    "reason": "Not checked: an exclusion criterion already failed, so the trial is not eligible.",
    "question": "",
    "model": "-",
    "not_applicable": False,
    "confidence": "high",
    "first_pass": None,
    "second_pass": None,
    "changed": False,
}


async def check_items(state: RunState, ti: int, cis: list[int], q: asyncio.Queue) -> None:
    """Check criteria `cis` of trial `ti`: in batches of matcher.BATCH_SIZE per call,
    or one call per criterion when BATCH_SIZE is 1. Streams each result."""

    async def emit(ci: int, r: dict) -> None:
        state.results[ti][ci] = r
        state.checked += 1
        await q.put(("criterion", {"trial": ti, "index": ci, **r}))

    async def one(ci: int) -> None:
        await emit(ci, await match_criterion(state.patient, state.criteria[ti][ci]))

    async def batch(group: list[int]) -> None:
        rs = await match_batch(state.patient, [state.criteria[ti][ci] for ci in group])
        for ci, r in zip(group, rs):
            await emit(ci, r)

    if matcher.BATCH_SIZE <= 1:
        await asyncio.gather(*(one(ci) for ci in cis))
    else:
        await asyncio.gather(*(batch(g) for g in chunks(cis, matcher.BATCH_SIZE)))


async def screen_trial(state: RunState, ti: int, q: asyncio.Queue) -> None:
    trial = state.trials[ti]
    try:
        crits = await split_criteria(trial["nct_id"], trial["eligibility"])
    except Exception as exc:  # noqa: BLE001
        crits = []
        await q.put(("trial_error", {"trial": ti, "error": f"criteria split failed: {type(exc).__name__}"}))
    state.criteria[ti] = crits
    state.results[ti] = [None] * len(crits)
    await q.put(("criteria", {"trial": ti, "criteria": crits}))

    # Exclusions first: one failed exclusion settles the trial, so the
    # inclusion criteria are then skipped instead of sent to the model.
    excl = [ci for ci, c in enumerate(crits) if c["type"] == "exclusion"]
    incl = [ci for ci, c in enumerate(crits) if c["type"] != "exclusion"]
    await check_items(state, ti, excl, q)
    if any(state.results[ti][ci]["verdict"] == "fail" for ci in excl):
        for ci in incl:
            state.results[ti][ci] = SKIPPED
            await q.put(("criterion", {"trial": ti, "index": ci, **SKIPPED}))
    else:
        await check_items(state, ti, incl, q)
    await q.put(("trial_done", {"trial": ti, "score": state.score(ti)}))


# ---------------------------------------------------------------- endpoints

class RunRequest(BaseModel):
    patient: str = Field(..., min_length=10)
    condition: str = "non-small cell lung cancer"
    max_trials: int = Field(50, ge=1, le=500)


@app.post("/run")
async def run(req: RunRequest):
    state = RunState(id=uuid.uuid4().hex[:12], patient=req.patient, condition=req.condition)
    RUNS[state.id] = state
    while len(RUNS) > MAX_RUNS_KEPT:
        RUNS.popitem(last=False)

    async def work(q: asyncio.Queue):
        await q.put(("status", {"message": f"Fetching recruiting trials for '{req.condition}'..."}))
        fetched, cached = await fetch_trials(req.condition, req.max_trials)
        trials, dropped, fields = prefilter(fetched, req.patient)
        await q.put(("prefilter", {"fetched": len(fetched), "kept": len(trials), "dropped": dropped,
                                   "patient_age": fields["age"], "patient_sex": fields["sex"]}))
        state.trials = trials
        state.criteria = [[] for _ in trials]
        state.results = [[] for _ in trials]
        await q.put(("trials", {
            "run_id": state.id,
            "cached": cached,
            "trials": [{k: t[k] for k in ("nct_id", "title", "phase", "url")} for t in trials],
        }))
        await asyncio.gather(*(screen_trial(state, i, q) for i in range(len(trials))))
        llm.GLOBAL_STATS.runs += 1

    return StreamingResponse(stream(state, work), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class QuestionsRequest(BaseModel):
    run_id: str


@app.post("/questions")
async def top_questions(req: QuestionsRequest):
    """Merge the unknowns' questions across still-possible trials; return the top 5."""
    state = get_run(req.run_id)
    items: list[tuple[int, int]] = []
    texts: list[str] = []
    for ti in range(len(state.trials)):
        if state.score(ti)["fail"]:
            continue  # answering cannot help a trial that already failed
        for ci, r in enumerate(state.results[ti]):
            if r and r["verdict"] == "unknown" and r["question"]:
                items.append((ti, ci))
                texts.append(r["question"])

    token = llm.current_run_stats.set(state.stats)
    try:
        groups = await group_questions(texts)
    finally:
        llm.current_run_stats.reset(token)

    groups.sort(key=lambda g: (-len(g["ids"]), g["question"]))
    state.groups = {}
    out = []
    for g in groups[:TOP_QUESTIONS]:
        gid = uuid.uuid4().hex[:8]
        members = [items[i] for i in g["ids"]]
        state.groups[gid] = {"question": g["question"], "members": members}
        out.append({
            "id": gid,
            "question": g["question"],
            "count": len(members),
            "trials": len({ti for ti, _ in members}),
            "examples": [texts[i] for i in g["ids"][:3]],
        })
    return {"questions": out, "unknowns_considered": len(texts)}


class AnswerRequest(BaseModel):
    run_id: str
    question_id: str
    answer: str = Field(..., min_length=1)


@app.post("/answer")
async def answer(req: AnswerRequest):
    state = get_run(req.run_id)
    group = state.groups.get(req.question_id)
    if not group:
        raise HTTPException(404, "Unknown question_id; refresh the top questions.")

    async def work(q: asyncio.Queue):
        state.patient += f"\nAdditional information - {group['question']} Answer: {req.answer.strip()}"
        await q.put(("patient", {"patient": state.patient}))
        members = group["members"]
        await q.put(("recheck", {"items": members,
                                 "message": f"Re-checking {len(members)} criteria with the new answer..."}))
        by_trial: dict[int, list[int]] = {}
        for ti, ci in members:
            by_trial.setdefault(ti, []).append(ci)
        await asyncio.gather(*(check_items(state, ti, cis, q) for ti, cis in by_trial.items()))
        for ti in sorted({ti for ti, _ in members}):
            await q.put(("trial_done", {"trial": ti, "score": state.score(ti)}))
        state.groups.pop(req.question_id, None)

    return StreamingResponse(stream(state, work), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/second-pass")
async def second_pass(run_id: str):
    """How often the second pass changed a verdict in a run, and which models served it."""
    return second_pass_report(get_run(run_id).all_results())


@app.get("/stats")
async def stats():
    return llm.GLOBAL_STATS.to_dict()


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")
