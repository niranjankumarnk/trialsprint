"""Batching: one call for several criteria; single-call fallback for malformed replies.
Uses a fake model, no network."""
import asyncio

import pytest

import matcher

PATIENT = "Invented. Age 62, female. ECOG 1. Stage IV NSCLC."
CRITS = [{"type": "inclusion", "text": f"criterion {i}"} for i in range(1, 6)]


def item(i, status="met", confidence="high"):
    return {"id": i, "status": status, "confidence": confidence, "reason": f"r{i}", "question": ""}


def fake_model(batch_reply, calls):
    async def chat_json(messages, **kw):
        if messages[0]["content"] == matcher.BATCH_SYSTEM:
            calls.append("batch")
            if isinstance(batch_reply, Exception):
                raise batch_reply
            return batch_reply, "fake-batch-model"
        calls.append("single")
        return {"status": "met", "confidence": "high", "reason": "single", "question": ""}, "fake-single-model"
    return chat_json


@pytest.fixture
def calls(monkeypatch):
    return []


def run(monkeypatch, reply, calls):
    monkeypatch.setattr(matcher.llm, "chat_json", fake_model(reply, calls))
    return asyncio.run(matcher.match_batch(PATIENT, CRITS))


def test_well_formed_batch_uses_one_call(monkeypatch, calls):
    rs = run(monkeypatch, {"results": [item(i) for i in range(1, 6)]}, calls)
    assert calls == ["batch"]
    assert [r["verdict"] for r in rs] == ["pass"] * 5
    assert {r["via"] for r in rs} == {"batch"}


def test_missing_and_malformed_items_fall_back_to_single(monkeypatch, calls):
    reply = {"results": [item(1), item(3, status="maybe"), {"id": "x"}, item(4), item(5), item(5, status="not_met")]}
    rs = run(monkeypatch, reply, calls)
    assert calls.count("batch") == 1 and calls.count("single") == 2  # ids 2 (missing) and 3 (bad status)
    assert [r["via"] for r in rs] == ["batch", "single-fallback", "single-fallback", "batch", "batch"]
    assert rs[4]["verdict"] == "pass"  # first answer for a duplicated id wins


def test_unparseable_batch_falls_back_entirely(monkeypatch, calls):
    rs = run(monkeypatch, ValueError("model did not return valid JSON"), calls)
    assert calls.count("single") == 5
    assert all(r["via"] == "single-fallback" and r["verdict"] == "pass" for r in rs)


def test_low_confidence_gets_batched_second_pass_and_disagreement_is_unknown(monkeypatch, calls):
    replies = iter([
        {"results": [item(1, confidence="low"), item(2), item(3), item(4), item(5)]},
        {"results": [item(1, status="not_met")]},  # second pass disagrees
    ])

    async def chat_json(messages, **kw):
        calls.append(kw.get("reasoning_effort"))
        return next(replies), "fake"
    monkeypatch.setattr(matcher.llm, "chat_json", chat_json)
    rs = asyncio.run(matcher.match_batch(PATIENT, CRITS))
    assert calls == [None, "high"]
    assert rs[0]["verdict"] == "unknown" and rs[0]["passes"] == "disagreed" and rs[0]["question"]


def test_rules_skip_the_model(monkeypatch, calls):
    monkeypatch.setattr(matcher.llm, "chat_json", fake_model({"results": []}, calls))
    rs = asyncio.run(matcher.match_batch(PATIENT, [{"type": "inclusion", "text": "Karnofsky > 80"}]))
    assert calls == [] and rs[0]["via"] == "rule"


def test_chunks_are_even():
    assert [len(c) for c in matcher.chunks(list(range(12)), 10)] == [6, 6]
    assert [len(c) for c in matcher.chunks(list(range(21)), 10)] == [7, 7, 7]
    assert matcher.chunks([], 10) == []
