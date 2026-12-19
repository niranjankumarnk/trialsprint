"""TrialSprint API.

POST /run        streams screening progress (SSE)
POST /questions  top merged questions for the unknowns of a run
POST /answer     adds an answer to the patient summary and re-runs only the
                 affected criteria (SSE)
GET  /stats      totals since server start
"""
from __future__ import annotations

import asyncio
import gzip
import json
import logging
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

import demo
import llm
import matcher
import savings
from criteria import split_criteria
from matcher import chunks, match_batch, match_criterion, second_pass_report
from autopilot import ask_chart
from charts import chart_for
from impact import plan, unlocks
from questions import group_questions
from scoring import rank, score_trial, tier_counts
import fhir
from trials import fetch_locations, fetch_trials, locate_city, patient_city, prefilter

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
STATIC = Path(__file__).resolve().parent / "static"
RUNS_DIR = Path(__file__).resolve().parent / "runs"  # runs recorded on this server (not in git)
DEMO_RUNS_DIR = Path(__file__).resolve().parent / "demo_runs"  # example runs committed for the public demo
log = logging.getLogger("trialsprint.main")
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
    batch_size: int = field(default_factory=lambda: matcher.BATCH_SIZE)  # 1 = single-call mode
    example: int | None = None  # example patient number; the autopilot's chart agent needs it
    undocumented: set = field(default_factory=set)  # (trial, criterion) the autopilot already asked about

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


class RunError(Exception):
    """An error with a code the page turns into a readable message."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class Recorder:
    """Keeps every event of a run with its time offset, so the run can be saved
    to runs/ and replayed by the page without model calls. Stats are kept only
    every half second (and on trial/run end) to keep the file small."""

    def __init__(self, meta: dict):
        self.meta = meta
        self.events: list[dict] = []
        self.first_result_s: float | None = None
        self._last_stats = -1.0

    def add(self, event: str, data: dict, t: float) -> None:
        if event == "criterion" and self.first_result_s is None:
            self.first_result_s = round(t, 2)
        rec = {k: v for k, v in data.items() if k != "stats"}
        if "stats" in data and (t - self._last_stats >= 0.5 or event in ("trial_done", "done")):
            rec["stats"] = data["stats"]
            self._last_stats = t
        self.events.append({"t": round(t, 3), "event": event, "data": rec})

    def save(self, state: RunState, total_s: float) -> Path:
        ranking = state.ranking()
        stats = state.stats.to_dict()
        stats.pop("latencies", None)
        self.meta.update({
            "run_id": state.id,
            "trials": len(state.trials),
            "criteria_checked": state.checked,
            "total_s": round(total_s, 1),
            "first_result_s": self.first_result_s,
            "possibly_eligible": sum(r["status"] == "possibly eligible" for r in ranking),
            "tiers": tier_counts(ranking),
            "stats": stats,
            "second_pass": second_pass_report(state.all_results()),
        })
        RUNS_DIR.mkdir(exist_ok=True)
        name = f"{time.strftime('%Y%m%d-%H%M%S')}_{len(state.trials)}trials_{self.meta['mode']}_{state.id}.json"
        path = RUNS_DIR / name
        path.write_text(json.dumps({"meta": self.meta, "events": self.events}))
        return path


async def stream(state: RunState, work, recorder: Recorder | None = None, on_finish=None):
    """Run `work(q)` and stream whatever it puts on the queue as SSE, then a ranking.
    With a recorder, every event is kept and the run is saved to runs/ at the end."""
    q: asyncio.Queue = asyncio.Queue()
    started = time.perf_counter()
    run_start = started
    llm.fatal_error = None  # a fixed .env takes effect after a server restart; re-check each run
    token = llm.current_run_stats.set(state.stats)  # tasks created below inherit this
    # Every model call made for this run is reported to the page as an "agent" event.
    sink_token = llm.trace_sink.set(lambda rec: q.put_nowait(("agent", rec)))

    def payload() -> dict:
        d = state.stats.to_dict()
        d["elapsed_s"] = round(state.elapsed + time.perf_counter() - started, 1)
        d["criteria_checked"] = state.checked
        return d

    async def runner():
        try:
            await work(q)
        except Exception as exc:  # noqa: BLE001
            await q.put(("error", {"code": getattr(exc, "code", "internal"),
                                   "message": f"{type(exc).__name__}: {exc}"}))
        finally:
            await q.put((None, None))

    task = asyncio.create_task(runner())
    try:
        while True:
            event, data = await q.get()
            if event is None:
                break
            if llm.fatal_error:  # no retry can fix this: stop the run with a clear message
                yield sse("error", dict(llm.fatal_error))
                return
            if demo.cap_reached():  # public demo: today's budget ran out mid-run
                yield sse("error", {"code": "daily_cap", "message": "Today's budget for live runs is used up."})
                return
            if event != "agent":  # agent records are many and small; stats ride on the others
                data["stats"] = payload()
            if recorder:
                recorder.add(event, data, time.perf_counter() - run_start)
            yield sse(event, data)
        took = time.perf_counter() - started
        state.elapsed += took
        llm.GLOBAL_STATS.total_time += took
        started = time.perf_counter()  # payload() reads this; avoid counting `took` twice
        if state.trials:
            ranking = state.ranking()
            done = {"ranking": ranking, "tiers": tier_counts(ranking), "stats": payload(),
                    "second_pass": second_pass_report(state.all_results())}
            if recorder:
                recorder.add("done", done, took)
                try:
                    done["saved_as"] = recorder.save(state, took).name
                except OSError as exc:
                    log.warning("could not save run: %s", exc)
            yield sse("done", done)
    finally:
        task.cancel()  # client disconnected: stop outstanding work
        if on_finish:
            on_finish()
        for var, tok in ((llm.current_run_stats, token), (llm.trace_sink, sink_token)):
            try:
                var.reset(tok)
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

    with llm.agent("screener", state.trials[ti]["nct_id"]):  # trace note: which trial
        if state.batch_size <= 1:
            await asyncio.gather(*(one(ci) for ci in cis))
        else:
            await asyncio.gather(*(batch(g) for g in chunks(cis, state.batch_size)))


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
    mode: Literal["batch", "single"] = "batch"  # batch: up to 10 criteria per call
    example: int | None = None  # which example patient, recorded with saved runs
    label: str | None = None


@app.post("/run")
async def run(req: RunRequest, request: Request):
    full = demo.require_live(request, needs_run_slot=True)
    if demo.PUBLIC_DEMO:
        if not full:
            demo.count_open_run(request)
        req.max_trials = min(req.max_trials, demo.DEMO_MAX_TRIALS if full else demo.DEMO_OPEN_TRIALS)
        demo.take_run_slot()
    state = RunState(id=uuid.uuid4().hex[:12], patient=req.patient, condition=req.condition, example=req.example,
                     batch_size=1 if req.mode == "single" else (matcher.BATCH_SIZE if matcher.BATCH_SIZE > 1 else 10))
    RUNS[state.id] = state
    while len(RUNS) > MAX_RUNS_KEPT:
        RUNS.popitem(last=False)

    async def work(q: asyncio.Queue):
        await q.put(("status", {"message": f"Fetching recruiting trials for '{req.condition}'..."}))
        try:
            fetched, cached = await fetch_trials(req.condition, req.max_trials)
        except Exception as exc:  # noqa: BLE001
            raise RunError("registry", f"Could not load trials from ClinicalTrials.gov ({type(exc).__name__}).") from exc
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

    recorder = Recorder({"condition": req.condition, "max_trials": req.max_trials, "mode": req.mode,
                         "example": req.example, "label": req.label,
                         "patient": req.patient, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")})
    on_finish = demo.release_run_slot if demo.PUBLIC_DEMO else None
    return StreamingResponse(stream(state, work, recorder, on_finish), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class QuestionsRequest(BaseModel):
    run_id: str


async def rank_questions(state: RunState) -> dict:
    """Merge the unknowns' questions across still-possible trials and rank them by
    the closest matches they could unlock; keeps the top ones in state.groups."""
    items: list[tuple[int, int]] = []
    texts: list[str] = []
    for ti in range(len(state.trials)):
        if state.score(ti)["fail"]:
            continue  # answering cannot help a trial that already failed
        for ci, r in enumerate(state.results[ti]):
            if (r and r["verdict"] == "unknown" and r["question"] and (ti, ci) not in state.undocumented
                    and not r.get("wording_flag")):  # protocol questions are not for the patient's chart
                items.append((ti, ci))
                texts.append(r["question"])

    token = llm.current_run_stats.set(state.stats)
    try:
        groups = await group_questions(texts)
    finally:
        llm.current_run_stats.reset(token)

    # Rank by what an answer could change: first how many trials it could turn into
    # closest matches (best case), then how many trials and criteria it decides.
    scored = []
    for g in groups:
        members = [items[i] for i in g["ids"]]
        could = unlocks(state.trials, state.criteria, state.results, members)
        scored.append((g, members, could))
    scored.sort(key=lambda x: (-len(x[2]), -len({ti for ti, _ in x[1]}), -len(x[1]), x[0]["question"]))

    state.groups = {}
    out = []
    for g, members, could in scored[:TOP_QUESTIONS]:
        gid = uuid.uuid4().hex[:8]
        state.groups[gid] = {"question": g["question"], "members": members}
        out.append({
            "id": gid,
            "question": g["question"],
            "count": len(members),
            "trials": len({ti for ti, _ in members}),
            "unlocks": len(could),
            "unlock_trials": [state.trials[ti]["nct_id"] for ti in could],
            "examples": [texts[i] for i in g["ids"][:3]],
        })
    best = plan(state.trials, state.criteria, state.results,
                [{"id": gid, "members": grp["members"]} for gid, grp in state.groups.items()])
    return {
        "questions": out,
        "unknowns_considered": len(texts),
        "plan": {**best, "trials": [state.trials[ti]["nct_id"] for ti in best["trials"]],
                 "closest_now": tier_counts(state.ranking())["closest match"]},
        "autopilot": chart_for(state.example) is not None,
    }


@app.post("/questions")
async def top_questions(req: QuestionsRequest, request: Request):
    """Merge the unknowns' questions across still-possible trials; return the top 5."""
    demo.require_live(request)
    return await rank_questions(get_run(req.run_id))


class AnswerRequest(BaseModel):
    run_id: str
    question_id: str
    answer: str = Field(..., min_length=1)


async def apply_answer(state: RunState, group: dict, answer: str, q: asyncio.Queue) -> None:
    """Add an answer to the patient summary and re-check only the criteria it touches."""
    state.patient += f"\nAdditional information - {group['question']} Answer: {answer.strip()}"
    await q.put(("patient", {"patient": state.patient}))
    members = group["members"]
    await q.put(("recheck", {"items": members,
                             "message": f"Re-checking {len(members)} criteria with the new answer..."}))
    by_trial: dict[int, list[int]] = {}
    for ti, ci in members:
        by_trial.setdefault(ti, []).append(ci)
    await asyncio.gather(*(check_items(state, ti, cis, q) for ti, cis in by_trial.items()))
    for ti in sorted(by_trial):
        await q.put(("trial_done", {"trial": ti, "score": state.score(ti)}))


@app.post("/answer")
async def answer(req: AnswerRequest, request: Request):
    demo.require_live(request)
    state = get_run(req.run_id)
    group = state.groups.get(req.question_id)
    if not group:
        raise HTTPException(404, "Unknown question_id; refresh the top questions.")

    async def work(q: asyncio.Queue):
        await apply_answer(state, group, req.answer, q)
        state.groups.pop(req.question_id, None)

    return StreamingResponse(stream(state, work), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class AutopilotRequest(BaseModel):
    run_id: str
    max_rounds: int = Field(6, ge=1, le=10)


@app.post("/autopilot")
async def autopilot(req: AutopilotRequest, request: Request):
    """Agents run the follow-up interview: the questioner picks the question that could
    unlock the most closest matches, the chart agent answers it from the hidden chart
    (grounded by a quote), and the screener re-checks only what the answer touches.
    Streams 'interview' events alongside the usual criterion/trial events."""
    full = demo.require_live(request, needs_run_slot=True)
    state = get_run(req.run_id)
    chart = chart_for(state.example)
    if chart is None:
        raise HTTPException(400, {"code": "no_chart",
                                  "message": "Autopilot needs one of the three example patients (they have a chart)."})
    if demo.PUBLIC_DEMO:
        if not full:
            demo.count_open_run(request)
        demo.take_run_slot()

    def closest() -> int:
        return tier_counts(state.ranking())["closest match"]

    async def work(q: asyncio.Queue):
        start_closest = closest()
        await q.put(("interview", {"role": "start", "closest": start_closest, "max_rounds": req.max_rounds}))
        reason = f"Stopped after {req.max_rounds} rounds."
        asked = 0
        for rnd in range(1, req.max_rounds + 1):
            ranked = await rank_questions(state)
            qs = {x["id"]: x for x in ranked["questions"]}
            p = ranked["plan"]
            if not qs:
                reason = "No open questions left."
                break
            if not p["unlocks"]:
                reason = "No remaining question could unlock another closest match."
                break
            pick = qs[p["question_ids"][0]]
            group = state.groups[pick["id"]]
            llm.trace({"agent": "questioner", "note": f"round {rnd}", "model": "rule (no model)", "s": 0, "cost": 0,
                       "tokens": 0, "effort": "",
                       "result": f"picked the question that could unlock {pick['unlocks']} closest match(es)"})
            await q.put(("interview", {"role": "questioner", "round": rnd, "question": pick["question"],
                                       "unlocks": pick["unlocks"], "criteria": pick["count"], "trials": pick["trials"],
                                       "plan_unlocks": p["unlocks"]}))
            try:
                a = await ask_chart(chart, pick["question"])
            except Exception as exc:  # noqa: BLE001
                a = {"documented": False, "answer": f"Chart agent failed ({type(exc).__name__}).", "quote": "",
                     "rejected": False, "model": "error"}
            await q.put(("interview", {"role": "chart", "round": rnd, **a}))
            asked += 1
            if not a["documented"]:
                state.undocumented.update(group["members"])  # don't ask it again
                await q.put(("interview", {"role": "result", "round": rnd, "rechecked": 0,
                                           "closest_before": closest(), "closest_after": closest(), "ruled_out": 0}))
                continue
            before = {s["nct_id"]: s["tier"] for s in state.ranking()}
            await apply_answer(state, group, a["answer"], q)
            after = {s["nct_id"]: s["tier"] for s in state.ranking()}
            # Criteria the answer did not settle must not come back as a reworded question.
            state.undocumented.update((ti, ci) for ti, ci in group["members"]
                                      if (state.results[ti][ci] or {}).get("verdict") == "unknown")
            await q.put(("interview", {
                "role": "result", "round": rnd, "rechecked": len(group["members"]),
                "closest_before": sum(t == "closest match" for t in before.values()),
                "closest_after": sum(t == "closest match" for t in after.values()),
                "ruled_out": sum(after[k] == "not eligible" and before[k] != "not eligible" for k in after),
            }))
        await q.put(("interview", {"role": "end", "reason": reason, "asked": asked,
                                   "closest_start": start_closest, "closest_end": closest()}))

    on_finish = demo.release_run_slot if demo.PUBLIC_DEMO else None
    return StreamingResponse(stream(state, work, on_finish=on_finish), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/second-pass")
async def second_pass(run_id: str):
    """How often the second pass changed a verdict in a run, and which models served it."""
    return second_pass_report(get_run(run_id).all_results())


class ReplayRequest(BaseModel):
    name: str
    speed: float = Field(10, ge=0, le=1000)  # 1 = original timing, 0 = as fast as possible


def load_saved(path: Path) -> dict:
    data = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    return json.loads(data)


def saved_paths() -> list[tuple[Path, bool]]:
    """(path, is_demo): committed demo runs first (in name order), then this server's runs, newest first.
    In public demo mode only the committed demo runs are listed or replayable: runs recorded on the
    server hold whatever patient text a passcode holder typed, which visitors should not see."""
    demo_files = sorted(p for p in DEMO_RUNS_DIR.glob("*.json*")) if DEMO_RUNS_DIR.exists() else []
    own = sorted(RUNS_DIR.glob("*.json"), reverse=True) if RUNS_DIR.exists() and not demo.PUBLIC_DEMO else []
    return [(p, True) for p in demo_files] + [(p, False) for p in own]


def find_saved(name: str) -> Path | None:
    name = Path(name).name  # no directory traversal
    for p, _ in saved_paths():
        if p.name == name:
            return p
    return None


_meta_cache: dict[tuple[str, float], dict] = {}


class LocationsRequest(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=600)
    patient: str = Field("", max_length=20000)


@app.post("/locations")
async def locations(req: LocationsRequest):
    """Recruiting sites of the given trials and the patient's city on the map.
    Registry data only, no model call, so it is open in demo mode too. The
    patient text is only searched for its 'City:' line and is not stored."""
    try:
        sites = await fetch_locations(req.ids)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, {"code": "registry", "message": f"Could not load trial sites ({type(exc).__name__})."}) from exc
    return {"sites": sites, "patient": locate_city(patient_city(req.patient), sites)}


MAX_FHIR_BYTES = 25_000_000  # a full Synthea record is about 14 MB


@app.get("/fhir/example")
async def fhir_example():
    """The committed Synthea lung-cancer patient, converted to a summary. No model call."""
    return fhir.example()


@app.post("/fhir/convert")
async def fhir_convert(request: Request):
    """Convert an uploaded FHIR R4 Bundle (synthetic data only) to a summary.
    Plain code, no model call; the upload is not stored."""
    body = await request.body()
    if len(body) > MAX_FHIR_BYTES:
        raise HTTPException(413, {"code": "fhir", "message": "That file is larger than 25 MB."})
    try:
        return fhir.summarize(json.loads(body))
    except (ValueError, fhir.FhirError) as exc:
        raise HTTPException(422, {"code": "fhir", "message": str(exc) or "Not a FHIR R4 Bundle."}) from exc


@app.get("/runs")
async def saved_runs():
    """Saved runs that /replay can stream without model calls: the committed
    demo runs first, then runs recorded on this server (newest first)."""
    out = []
    for path, is_demo in saved_paths():
        key = (str(path), path.stat().st_mtime)
        if key not in _meta_cache:  # files can be several MB; parse each once
            try:
                _meta_cache[key] = load_saved(path)["meta"]
            except (OSError, ValueError, KeyError):
                continue
        meta = _meta_cache[key]
        out.append({"name": path.name, "demo": is_demo, **{k: meta.get(k) for k in (
            "saved_at", "condition", "mode", "trials", "criteria_checked", "total_s",
            "first_result_s", "possibly_eligible", "tiers", "example", "label")}})
    return {"runs": out}


@app.get("/runs/download")
async def download_run(name: str, request: Request):
    """Download a saved run so it can be kept or promoted to demo_runs/.
    Demo runs (committed in git) are public; runs recorded on this server hold the
    patient text their owner typed, so in demo mode they need the passcode."""
    path = find_saved(name)  # demo runs (listed for everyone) first
    if path is None and RUNS_DIR.exists():
        # runs recorded on this server are not listed or replayable in demo mode,
        # but their owner can download one to keep it or promote it to demo_runs/
        cand = RUNS_DIR / Path(name).name
        if cand.suffix == ".json" and cand.is_file():
            path = cand
    if path is None:
        raise HTTPException(404, f"No saved run named {name!r}")
    if demo.PUBLIC_DEMO and path.parent != DEMO_RUNS_DIR:
        demo.check_passcode(request)
    media = "application/gzip" if path.suffix == ".gz" else "application/json"
    # no-store: a passcode-protected file must not be served later from the browser cache
    return FileResponse(path, media_type=media, filename=path.name, headers={"Cache-Control": "no-store"})


@app.get("/config")
async def page_config():
    """Demo-mode settings for the page (no secrets, no spend figures)."""
    return demo.config()


@app.get("/savings-basis")
async def savings_basis():
    """Claude Opus baseline prices per token, recovered from the Fireworks Usage
    Savings API (cached 6 h). Only prices: no account usage or spend."""
    return await savings.basis()


@app.get("/healthz")
async def healthz():
    """Cheap liveness check for the host and for the page's wake-up notice."""
    return {"ok": True}


@app.post("/replay")
async def replay(req: ReplayRequest):
    """Stream a saved run with its original event timing (scaled by `speed`).
    No model calls. The run is rebuilt in memory, so Top questions work after it."""
    path = find_saved(req.name)
    if path is None:
        raise HTTPException(404, f"No saved run named {req.name!r}")
    saved = load_saved(path)
    meta = saved["meta"]
    state = RunState(id=uuid.uuid4().hex[:12], patient=meta["patient"], condition=meta["condition"],
                     example=meta.get("example"))
    RUNS[state.id] = state
    while len(RUNS) > MAX_RUNS_KEPT:
        RUNS.popitem(last=False)

    async def gen():
        stats = meta.get("stats") or {}
        yield sse("replay", {
            "name": path.name, "speed": req.speed, "saved_at": meta.get("saved_at"), "mode": meta.get("mode"),
            "trials": meta.get("trials"), "criteria_checked": meta.get("criteria_checked"),
            "total_s": meta.get("total_s"), "first_result_s": meta.get("first_result_s"),
            "requests": stats.get("requests", stats.get("calls")), "cost_usd": stats.get("cost_usd"),
            "patient": meta.get("patient"), "example": meta.get("example"),
        })
        yield sse("status", {"message": f"Replaying saved run from {meta.get('saved_at')} "
                                        f"({meta.get('trials')} trials, {meta.get('mode')} mode) at "
                                        f"{'full' if req.speed == 0 else f'{req.speed:g}x'} speed. No model calls."})
        prev_t, last_stats = 0.0, None
        for n, ev in enumerate(saved["events"]):
            if req.speed > 0:
                delay = (ev["t"] - prev_t) / req.speed
                if delay > 0.002:
                    await asyncio.sleep(min(delay, 2.0))
            elif n % 200 == 0:
                await asyncio.sleep(0)
            prev_t = ev["t"]
            event, data = ev["event"], dict(ev["data"])
            # Rebuild the run state from the events.
            if event == "trials":
                state.trials = data["trials"]
                state.criteria = [[] for _ in state.trials]
                state.results = [[] for _ in state.trials]
                data["run_id"] = state.id
            elif event == "criteria":
                state.criteria[data["trial"]] = data["criteria"]
                state.results[data["trial"]] = [None] * len(data["criteria"])
            elif event == "criterion":
                state.results[data["trial"]][data["index"]] = {
                    k: v for k, v in data.items() if k not in ("trial", "index", "stats")}
                if data.get("verdict") != "skipped":
                    state.checked += 1
            elif event == "trial_done":
                data["score"] = state.score(data["trial"])  # re-scored with the current rules
            elif event == "done":
                data["ranking"] = state.ranking()
                data["tiers"] = tier_counts(data["ranking"])
                data["replayed_from"] = path.name
                data["original"] = {k: meta.get(k) for k in ("saved_at", "total_s", "first_result_s", "trials",
                                                              "criteria_checked", "mode", "stats")}
            if "stats" in data:
                last_stats = data["stats"]
            elif last_stats:
                data["stats"] = last_stats
            yield sse(event, data)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/stats")
async def stats():
    return llm.GLOBAL_STATS.to_dict()


@app.get("/")
async def landing():
    """The front page: what TrialSprint does, a try-it-yourself rule quiz, results."""
    return FileResponse(STATIC / "landing.html", headers={"Cache-Control": "no-cache"})


@app.get("/app")
async def index():
    # no-cache: browsers revalidate, so an updated page is never served stale
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
