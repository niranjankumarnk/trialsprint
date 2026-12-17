"""One shared async LLM client for every model call. Always model "auto".

Every call is recorded (response model, latency, tokens) into global stats and
into the stats of the run that made it (tracked with a context variable).
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import random
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import openai
from dotenv import load_dotenv
from openai import AsyncOpenAI

load_dotenv(Path(__file__).resolve().parent / ".env")
log = logging.getLogger("trialsprint.llm")

BASE_URL = "https://api.fireworks.ai/inference/v1"
MODEL = "auto"
# 40 was fastest of 20/40/80 on 294 trials (bench/results.json): 80 doubled latency.
MAX_CONCURRENCY = int(os.getenv("TRIALSPRINT_CONCURRENCY", "40"))
MAX_RETRIES = 6
DEFAULT_TIMEOUT = 25.0  # seconds; p95 is ~5-10s, so a stuck call is retried instead of stalling a trial


@dataclass
class Stats:
    calls: int = 0
    errors: int = 0
    per_model: Counter = field(default_factory=Counter)
    latency_total: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_time: float = 0.0  # wall-clock seconds of finished runs
    runs: int = 0
    latencies: list = field(default_factory=list)
    rate_limited: int = 0  # 429 responses (each was retried with backoff)
    timeouts: int = 0
    truncated: int = 0  # replies cut off at max_tokens
    requests: int = 0  # every HTTP attempt, including ones retried after 429/timeout

    cost_usd: float = 0.0  # as reported by Fireworks in usage.cost

    def record(self, model: str, latency: float, prompt_tokens: int, completion_tokens: int, cost: float = 0.0) -> None:
        self.calls += 1
        self.cost_usd += cost
        self.per_model[model] += 1
        self.latency_total += latency
        self.latencies.append(latency)
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens

    def to_dict(self) -> dict:
        lat = sorted(self.latencies)
        return {
            "calls": self.calls,
            "errors": self.errors,
            "rate_limited": self.rate_limited,
            "timeouts": self.timeouts,
            "requests": self.requests,
            "truncated": self.truncated,
            "calls_per_model": dict(self.per_model.most_common()),
            "avg_latency_s": round(self.latency_total / self.calls, 3) if self.calls else 0.0,
            "p95_latency_s": round(lat[int(len(lat) * 0.95)], 2) if lat else 0.0,
            "max_latency_s": round(lat[-1], 2) if lat else 0.0,
            "tokens": {
                "prompt": self.prompt_tokens,
                "completion": self.completion_tokens,
                "total": self.prompt_tokens + self.completion_tokens,
            },
            "cost_usd": round(self.cost_usd, 4),
            "total_time_s": round(self.total_time, 2),
            "runs": self.runs,
        }


GLOBAL_STATS = Stats()
DAILY_COST: Counter = Counter()  # USD per UTC day, every model call (used by the demo cap)


def spent_today() -> float:
    return DAILY_COST[time.strftime("%Y-%m-%d", time.gmtime())]

current_run_stats: contextvars.ContextVar[Stats | None] = contextvars.ContextVar("run_stats", default=None)

# Agent trace: callers label each model call with the agent making it (and a
# short note, e.g. the trial); a run sets trace_sink to receive one record per
# call (agent, note, model, seconds, cost, tokens), which the page shows live.
current_agent: contextvars.ContextVar[tuple[str, str]] = contextvars.ContextVar("agent", default=("model", ""))
trace_sink: contextvars.ContextVar = contextvars.ContextVar("trace_sink", default=None)


class agent:
    """`with llm.agent("screener", "NCT123"):` labels the model calls inside it."""

    def __init__(self, name: str, note: str | None = None):
        # note=None keeps the enclosing note (e.g. the trial set by the caller)
        self.value = (name, current_agent.get()[1] if note is None else note)

    def __enter__(self):
        self._token = current_agent.set(self.value)
        return self

    def __exit__(self, *exc):
        current_agent.reset(self._token)


def trace(record: dict) -> None:
    """Send one trace record to the current run, if it listens."""
    sink = trace_sink.get()
    if sink is not None:
        try:
            sink(record)
        except Exception:  # noqa: BLE001 - tracing must never break a call
            log.exception("trace sink failed")

_client: AsyncOpenAI | None = None
_sem = asyncio.Semaphore(MAX_CONCURRENCY)


# Set when a call fails in a way no retry can fix (missing/rejected key, no
# credits). main.py stops the run and shows a clear message instead of
# reporting every criterion as "unknown (model error)".
fatal_error: dict | None = None


def _fatal(code: str, message: str) -> None:
    global fatal_error
    if fatal_error is None:
        fatal_error = {"code": code, "message": message}
        log.error("fatal model error (%s): %s", code, message)


def client() -> AsyncOpenAI:
    global _client
    if _client is None:
        key = os.getenv("FIREWORKS_API_KEY")
        if not key:
            _fatal("no_api_key", "FIREWORKS_API_KEY is not set on the server (see .env.example).")
            raise RuntimeError("FIREWORKS_API_KEY is not set (see .env.example)")
        # We do our own retries so backoff is visible and consistent.
        _client = AsyncOpenAI(base_url=BASE_URL, api_key=key, max_retries=0, timeout=DEFAULT_TIMEOUT)
    return _client


def set_concurrency(n: int) -> None:
    """Change the max number of simultaneous model calls (call between runs)."""
    global _sem, MAX_CONCURRENCY
    MAX_CONCURRENCY = n
    _sem = asyncio.Semaphore(n)


def _count(stats_list, attr: str) -> None:
    for s in stats_list:
        if s is not None:
            setattr(s, attr, getattr(s, attr) + 1)


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError)):
        return True
    return isinstance(exc, openai.APIStatusError) and exc.status_code >= 500


async def chat(
    messages: list[dict],
    max_tokens: int = 1024,
    temperature: float = 0.0,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
) -> tuple[str, str]:
    """Send one chat completion. Returns (text, model_that_answered).

    reasoning_effort="none" stops reasoning models spending the whole token
    budget on hidden reasoning for mechanical tasks.
    """
    run_stats = current_run_stats.get()
    both = (GLOBAL_STATS, run_stats)
    extra = {"reasoning_effort": reasoning_effort} if reasoning_effort else {}
    for attempt in range(MAX_RETRIES):
        sem = _sem
        try:
            async with sem:
                _count(both, "requests")
                start = time.perf_counter()
                resp = await client().chat.completions.create(
                    model=MODEL,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout=timeout or DEFAULT_TIMEOUT,
                    **extra,
                )
                latency = time.perf_counter() - start
        except openai.BadRequestError:
            if extra:  # routed model may not accept reasoning_effort: retry without it
                extra = {}
                continue
            _count(both, "errors")
            raise
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
                _fatal("api_key_rejected", f"Fireworks rejected the API key ({exc.status_code}).")
            elif isinstance(exc, openai.APIStatusError) and exc.status_code == 402:
                _fatal("out_of_credits", "Fireworks reports the account is out of credits (402).")
            if isinstance(exc, openai.RateLimitError):
                _count(both, "rate_limited")
            elif isinstance(exc, openai.APITimeoutError):
                _count(both, "timeouts")
            if _retryable(exc) and attempt < MAX_RETRIES - 1:
                await asyncio.sleep(min(30, 2 ** attempt) + random.uniform(0, 1))
                continue
            _count(both, "errors")
            name, note = current_agent.get()
            trace({"agent": name, "note": note, "model": "", "s": 0, "cost": 0, "tokens": 0,
                   "error": type(exc).__name__, "effort": reasoning_effort or ""})
            raise
        usage = resp.usage
        pt = usage.prompt_tokens if usage else 0
        ct = usage.completion_tokens if usage else 0
        cost = float(getattr(usage, "cost", 0) or 0) if usage else 0.0
        DAILY_COST[time.strftime("%Y-%m-%d", time.gmtime())] += cost
        model = resp.model or "unknown"
        for s in (GLOBAL_STATS, run_stats):
            if s is not None:
                s.record(model, latency, pt, ct, cost)
        details = getattr(usage, "prompt_tokens_details", None) if usage else None
        cached = int(getattr(details, "cached_tokens", 0) or 0) if details else 0
        cache_write = int(getattr(details, "cache_write_tokens", 0) or 0) if details else 0
        name, note = current_agent.get()
        trace({"agent": name, "note": note, "model": model, "s": round(latency, 2), "cost": round(cost, 6),
               "tokens": pt + ct, "pt": pt, "ct": ct, "cached": cached, "cache_write": cache_write,
               "effort": reasoning_effort or ""})
        choice = resp.choices[0]
        if choice.finish_reason == "length":
            _count(both, "truncated")
            log.warning("reply cut off at max_tokens=%d (model %s, %d completion tokens)", max_tokens, model, ct)
        return choice.message.content or "", model
    raise RuntimeError("unreachable")


def parse_json(text: str) -> dict:
    """Parse a JSON object from model output, tolerating fences and think blocks."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise


async def chat_json(
    messages: list[dict],
    max_tokens: int = 1024,
    attempts: int = 2,
    reasoning_effort: str | None = None,
    timeout: float | None = None,
) -> tuple[dict, str]:
    """Chat call that must return a JSON object. Re-asks once on invalid or empty JSON."""
    last_exc: Exception | None = None
    for _ in range(attempts):
        text, model = await chat(messages, max_tokens=max_tokens, reasoning_effort=reasoning_effort, timeout=timeout)
        try:
            data = parse_json(text)
            if isinstance(data, dict):
                return data, model
        except (json.JSONDecodeError, ValueError) as exc:
            last_exc = exc
    raise ValueError(f"model did not return valid JSON: {last_exc}")
