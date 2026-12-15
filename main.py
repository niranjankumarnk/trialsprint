"""TrialSprint API: POST /run streams screening progress (SSE), GET /stats returns totals."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

import llm
from criteria import split_criteria
from matcher import match_criterion
from scoring import rank, score_trial
from trials import fetch_trials

STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(title="TrialSprint")


class RunRequest(BaseModel):
    patient: str = Field(..., min_length=10)
    condition: str = "non-small cell lung cancer"
    max_trials: int = Field(25, ge=1, le=100)


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def screen_trial(idx: int, trial: dict, patient: str, q: asyncio.Queue) -> dict:
    try:
        crits = await split_criteria(trial["nct_id"], trial["eligibility"])
    except Exception as exc:  # noqa: BLE001
        crits = []
        await q.put(("trial_error", {"trial": idx, "error": f"criteria split failed: {type(exc).__name__}"}))
    await q.put(("criteria", {"trial": idx, "criteria": crits}))

    results: list[dict | None] = [None] * len(crits)

    async def one(ci: int, crit: dict) -> None:
        r = await match_criterion(patient, crit)
        results[ci] = {"criterion": crit, **r}
        await q.put(("criterion", {"trial": idx, "index": ci, **r}))

    await asyncio.gather(*(one(ci, c) for ci, c in enumerate(crits)))
    score = score_trial(trial, [r for r in results if r])
    await q.put(("trial_done", {"trial": idx, "score": score}))
    return score


async def run_stream(req: RunRequest):
    started = time.perf_counter()
    run_stats = llm.Stats()
    token = llm.current_run_stats.set(run_stats)  # tasks created below inherit this
    q: asyncio.Queue = asyncio.Queue()
    tasks: list[asyncio.Task] = []
    criteria_done = 0

    def stats_payload() -> dict:
        d = run_stats.to_dict()
        d["elapsed_s"] = round(time.perf_counter() - started, 1)
        d["criteria_checked"] = criteria_done
        return d

    try:
        yield sse("status", {"message": f"Fetching recruiting trials for '{req.condition}'..."})
        try:
            trials, cached = await fetch_trials(req.condition, req.max_trials)
        except Exception as exc:  # noqa: BLE001
            yield sse("error", {"message": f"Could not fetch trials: {exc}"})
            return
        yield sse("trials", {
            "cached": cached,
            "trials": [{k: t[k] for k in ("nct_id", "title", "phase", "url")} for t in trials],
        })
        if not trials:
            yield sse("done", {"ranking": [], "stats": stats_payload()})
            return

        tasks = [asyncio.create_task(screen_trial(i, t, req.patient, q)) for i, t in enumerate(trials)]
        gather = asyncio.gather(*tasks)
        trials_done = 0
        while trials_done < len(trials):
            event, data = await q.get()
            if event == "criterion":
                criteria_done += 1
            elif event == "trial_done":
                trials_done += 1
            data["stats"] = stats_payload()
            yield sse(event, data)
        scores = await gather
        llm.GLOBAL_STATS.runs += 1
        llm.GLOBAL_STATS.total_time += time.perf_counter() - started
        yield sse("done", {"ranking": rank(list(scores)), "stats": stats_payload()})
    finally:
        for t in tasks:
            t.cancel()  # client disconnected or run finished: stop outstanding work
        try:
            llm.current_run_stats.reset(token)
        except ValueError:
            pass  # generator finalized in a different context


@app.post("/run")
async def run(req: RunRequest):
    return StreamingResponse(
        run_stream(req),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/stats")
async def stats():
    return llm.GLOBAL_STATS.to_dict()


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")
