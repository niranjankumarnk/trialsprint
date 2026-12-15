"""One shared async LLM client for every model call. Always model "auto".

Every call is recorded (response model, latency, tokens) into global stats and
into the stats of the run that made it (tracked with a context variable).
"""
from __future__ import annotations

import asyncio
import contextvars
import json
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

BASE_URL = "https://api.fireworks.ai/inference/v1"
MODEL = "auto"
MAX_CONCURRENCY = 20
MAX_RETRIES = 6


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

    def record(self, model: str, latency: float, prompt_tokens: int, completion_tokens: int) -> None:
        self.calls += 1
        self.per_model[model] += 1
        self.latency_total += latency
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens

    def to_dict(self) -> dict:
        return {
            "calls": self.calls,
            "errors": self.errors,
            "calls_per_model": dict(self.per_model.most_common()),
            "avg_latency_s": round(self.latency_total / self.calls, 3) if self.calls else 0.0,
            "tokens": {
                "prompt": self.prompt_tokens,
                "completion": self.completion_tokens,
                "total": self.prompt_tokens + self.completion_tokens,
            },
            "total_time_s": round(self.total_time, 2),
            "runs": self.runs,
        }


GLOBAL_STATS = Stats()
current_run_stats: contextvars.ContextVar[Stats | None] = contextvars.ContextVar("run_stats", default=None)

_client: AsyncOpenAI | None = None
_sem = asyncio.Semaphore(MAX_CONCURRENCY)


def client() -> AsyncOpenAI:
    global _client
    if _client is None:
        key = os.getenv("FIREWORKS_API_KEY")
        if not key:
            raise RuntimeError("FIREWORKS_API_KEY is not set (see .env.example)")
        # We do our own retries so backoff is visible and consistent.
        _client = AsyncOpenAI(base_url=BASE_URL, api_key=key, max_retries=0, timeout=120)
    return _client


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError)):
        return True
    return isinstance(exc, openai.APIStatusError) and exc.status_code >= 500


async def chat(
    messages: list[dict],
    max_tokens: int = 1024,
    temperature: float = 0.0,
    reasoning_effort: str | None = None,
) -> tuple[str, str]:
    """Send one chat completion. Returns (text, model_that_answered).

    reasoning_effort="none" stops reasoning models spending the whole token
    budget on hidden reasoning for mechanical tasks.
    """
    run_stats = current_run_stats.get()
    extra = {"reasoning_effort": reasoning_effort} if reasoning_effort else {}
    for attempt in range(MAX_RETRIES):
        try:
            async with _sem:
                start = time.perf_counter()
                resp = await client().chat.completions.create(
                    model=MODEL,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    **extra,
                )
                latency = time.perf_counter() - start
        except openai.BadRequestError:
            if extra:  # routed model may not accept reasoning_effort: retry without it
                extra = {}
                continue
            GLOBAL_STATS.errors += 1
            if run_stats:
                run_stats.errors += 1
            raise
        except Exception as exc:  # noqa: BLE001
            if _retryable(exc) and attempt < MAX_RETRIES - 1:
                await asyncio.sleep(min(30, 2 ** attempt) + random.uniform(0, 1))
                continue
            GLOBAL_STATS.errors += 1
            if run_stats:
                run_stats.errors += 1
            raise
        usage = resp.usage
        pt = usage.prompt_tokens if usage else 0
        ct = usage.completion_tokens if usage else 0
        model = resp.model or "unknown"
        for s in (GLOBAL_STATS, run_stats):
            if s is not None:
                s.record(model, latency, pt, ct)
        return resp.choices[0].message.content or "", model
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
    messages: list[dict], max_tokens: int = 1024, attempts: int = 2, reasoning_effort: str | None = None
) -> tuple[dict, str]:
    """Chat call that must return a JSON object. Re-asks once on invalid or empty JSON."""
    last_exc: Exception | None = None
    for _ in range(attempts):
        text, model = await chat(messages, max_tokens=max_tokens, reasoning_effort=reasoning_effort)
        try:
            data = parse_json(text)
            if isinstance(data, dict):
                return data, model
        except (json.JSONDecodeError, ValueError) as exc:
            last_exc = exc
    raise ValueError(f"model did not return valid JSON: {last_exc}")
