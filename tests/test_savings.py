"""Nexus panel data: baseline prices recovered from Usage Savings rows (never
guessed), and per-call token detail in the trace. No network calls."""
import asyncio
from types import SimpleNamespace

import pytest

import llm
import savings


def money(x):
    units = int(x)
    return {"currencyCode": "USD", "units": str(units), "nanos": round((x - units) * 1e9)}


def row(inp, cr, out, rate=(4.0, 0.2, 20.0), noise=0.0):
    base = (inp * rate[0] + cr * rate[1] + out * rate[2]) / 1e6 * (1 + noise)
    return {"inputTokens": str(inp), "cacheReadInputTokens": str(cr), "cacheWriteInputTokens": "0",
            "outputTokens": str(out), "baselineCost": money(base)}


ROWS = [row(5741109, 19204616, 9865141), row(2180940, 19304, 33947), row(583759, 192974, 2773),
        row(363484, 49707, 76792), row(203025, 3162877, 70134)]


def test_rates_are_recovered_exactly_from_api_rows():
    fit = savings.fit_rates(ROWS)
    assert fit["per_million"] == {"input": 4.0, "cache_read": 0.2, "output": 20.0}
    assert "cache_write" not in fit["per_million"]  # never seen: not priced, not guessed
    assert fit["max_error"] < 1e-6


def test_rows_that_do_not_fit_one_price_list_are_refused():
    bad = ROWS[:4] + [row(203025, 3162877, 70134, noise=0.2)]
    with pytest.raises(ValueError):
        savings.fit_rates(bad)


def test_too_few_rows_to_check_the_fit_are_refused():
    with pytest.raises(ValueError):
        savings.fit_rates(ROWS[:3])  # 3 unknowns need more than 3 rows to be checked


def test_no_key_means_unavailable_not_invented(monkeypatch):
    monkeypatch.delenv("FIREWORKS_API_KEY", raising=False)
    monkeypatch.setattr(savings, "_cache", {"at": 0.0, "value": None})
    b = asyncio.run(savings.basis())
    assert b["available"] is False and "per_million" not in b


def test_trace_records_token_split(monkeypatch):
    usage = SimpleNamespace(prompt_tokens=1000, completion_tokens=50, cost=0.001,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=600, cache_write_tokens=0))
    resp = SimpleNamespace(usage=usage, model="fake-model",
                           choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="{}"))])

    async def create(**kw):
        return resp
    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "client", lambda: fake)
    got = []
    token = llm.trace_sink.set(got.append)
    try:
        with llm.agent("screener", "NCT1"):
            asyncio.run(llm.chat([{"role": "user", "content": "x"}]))
    finally:
        llm.trace_sink.reset(token)
    assert got[0]["agent"] == "screener" and got[0]["note"] == "NCT1"
    assert (got[0]["pt"], got[0]["ct"], got[0]["cached"], got[0]["cache_write"]) == (1000, 50, 600, 0)
