"""Autopilot interview and agent trace. Fake models only: no API calls."""
import asyncio
import json

from fastapi.testclient import TestClient

import autopilot
import demo
import llm
import main
from charts import CHARTS, chart_for

CHART = CHARTS[1]


# ------------------------------------------------------------ grounding check

def test_quote_must_appear_in_chart():
    assert autopilot.grounded("Karnofsky performance status 80%", CHART)
    assert autopilot.grounded("  karnofsky   PERFORMANCE status 80%. ", CHART)  # case and spacing ignored
    assert not autopilot.grounded("Karnofsky performance status 90%", CHART)
    assert not autopilot.grounded("80%", CHART)  # too short to count as a quote


def fake_chat_json(reply):
    async def fake(messages, **kw):
        llm.trace({"agent": llm.current_agent.get()[0], "note": "", "model": "fake", "s": 0, "cost": 0, "tokens": 0, "effort": ""})
        return reply, "fake-model"
    return fake


def test_chart_agent_answer_with_real_quote_is_kept(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", fake_chat_json(
        {"documented": True, "answer": "Karnofsky 80%.", "quote": "Karnofsky performance status 80%"}))
    a = asyncio.run(autopilot.ask_chart(CHART, "What is her Karnofsky score?"))
    assert a["documented"] and a["answer"] == "Karnofsky 80%." and not a["rejected"]


def test_chart_agent_answer_with_invented_quote_is_rejected(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", fake_chat_json(
        {"documented": True, "answer": "No hepatitis.", "quote": "Hepatitis panel negative in 2026"}))
    a = asyncio.run(autopilot.ask_chart(CHART, "Hepatitis status?"))
    assert not a["documented"] and a["rejected"] and a["answer"] == "Not documented in the chart."


def test_chart_agent_not_documented(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", fake_chat_json({"documented": False, "answer": "", "quote": ""}))
    a = asyncio.run(autopilot.ask_chart(CHART, "Blood type?"))
    assert not a["documented"] and not a["rejected"]


def test_only_example_patients_have_charts():
    assert chart_for(1) and chart_for("2") and chart_for(3)
    assert chart_for(None) is None and chart_for(7) is None and chart_for("x") is None


def test_agent_label_keeps_outer_note():
    with llm.agent("screener", "NCT1"):
        with llm.agent("second pass"):
            assert llm.current_agent.get() == ("second pass", "NCT1")
    assert llm.current_agent.get() == ("model", "")


# ------------------------------------------------------------ the loop, end to end

def make_state(example=1):
    """One trial: 5 passes + 5 unknowns asking the same question -> needs more information.
    One answer resolving 2 unknowns makes it a closest match (3 unknowns, 70% pass)."""
    st = main.RunState(id="ap" + str(example), patient="Invented. Age 62, female.", condition="x", example=example)
    st.trials = [{"nct_id": "NCT1", "title": "T", "phase": "", "url": ""}]
    st.criteria = [[{"type": "inclusion", "text": f"c{k}"} for k in range(10)]]
    r = lambda v, q="": {"verdict": v, "reason": "", "question": q, "model": "m"}  # noqa: E731
    st.results = [[r("pass")] * 5 + [r("unknown", "Consent?"), r("unknown", "Consent given?")]
                  + [r("unknown", f"Other {k}?") for k in range(3)]]
    main.RUNS[st.id] = st
    return st


def events(text):
    out = []
    for block in text.strip().split("\n\n"):
        ev = data = None
        for line in block.split("\n"):
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        out.append((ev, data))
    return out


def patch_loop(monkeypatch, answer):
    monkeypatch.setattr(demo, "PUBLIC_DEMO", False)

    async def fake_group(texts):  # the two consent questions merge; the rest stay apart
        ids = {t: i for i, t in enumerate(texts)}
        groups = [{"question": "Has she given consent?", "ids": [ids["Consent?"], ids["Consent given?"]]}] \
            if "Consent?" in ids else []
        return groups + [{"question": t, "ids": [i]} for t, i in ids.items() if t.startswith("Other")]

    async def fake_match_batch(patient, crits):
        return [main.matcher._result("pass", "answered", "", "fake") for _ in crits]

    monkeypatch.setattr(main, "group_questions", fake_group)
    monkeypatch.setattr(main, "match_batch", fake_match_batch)
    monkeypatch.setattr(main, "ask_chart", answer)


def test_autopilot_asks_best_question_rechecks_and_stops(monkeypatch):
    async def chart_yes(chart, question):
        llm.trace({"agent": "chart agent", "note": question, "model": "fake", "s": 0.1, "cost": 0.001, "tokens": 10, "effort": ""})
        return {"documented": True, "answer": "Yes, written consent given.", "quote": "q", "rejected": False, "model": "fake"}
    patch_loop(monkeypatch, chart_yes)
    st = make_state()
    r = TestClient(main.app).post("/autopilot", json={"run_id": st.id, "max_rounds": 4})
    assert r.status_code == 200
    evs = events(r.text)
    iv = [d for e, d in evs if e == "interview"]
    roles = [d["role"] for d in iv]
    assert roles[:4] == ["start", "questioner", "chart", "result"]
    assert iv[1]["question"] == "Has she given consent?" and iv[1]["unlocks"] == 1
    assert iv[3]["closest_before"] == 0 and iv[3]["closest_after"] == 1 and iv[3]["rechecked"] == 2
    assert iv[-1]["role"] == "end" and iv[-1]["closest_end"] == 1 and iv[-1]["asked"] == 1
    assert "could unlock" in iv[-1]["reason"]  # already closest: nothing left to unlock
    assert "Additional information - Has she given consent? Answer: Yes" in st.patient
    agents = {d["agent"] for e, d in evs if e == "agent"}
    assert {"questioner", "chart agent"} <= agents
    assert evs[-1][0] == "done"


def test_undocumented_answer_changes_nothing_and_is_not_asked_again(monkeypatch):
    asked = []

    async def chart_no(chart, question):
        asked.append(question)
        return {"documented": False, "answer": "Not documented in the chart.", "quote": "", "rejected": False, "model": "fake"}
    patch_loop(monkeypatch, chart_no)
    st = make_state()
    before = st.patient
    r = TestClient(main.app).post("/autopilot", json={"run_id": st.id, "max_rounds": 5})
    iv = [d for e, d in events(r.text) if e == "interview"]
    assert st.patient == before  # nothing added to the summary
    assert len(asked) == len(set(asked))  # never the same question twice
    assert iv[-1]["closest_end"] == 0


def test_autopilot_needs_an_example_patient(monkeypatch):
    monkeypatch.setattr(demo, "PUBLIC_DEMO", False)
    st = make_state(example=None)
    r = TestClient(main.app).post("/autopilot", json={"run_id": st.id})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "no_chart"


def test_answer_that_settles_nothing_is_not_asked_again(monkeypatch):
    """Example 3 bug: a documented answer left the criteria unknown, and the merged
    question came back reworded every round. Now each criterion is asked about once."""
    asked = []

    async def chart_partial(chart, question):
        asked.append(question)
        return {"documented": True, "answer": "Willing to consent; not yet signed.", "quote": "q", "rejected": False,
                "model": "fake"}

    async def still_unknown(patient, crits):
        return [main.matcher._result("unknown", "still not stated", "Consent given?", "fake") for _ in crits]
    async def group_like_real(texts):  # the real merger keeps re-merging consent questions, reworded
        cons = [i for i, t in enumerate(texts) if "consent" in t.lower()]
        return ([{"question": f"Has she given consent? (wording {len(texts)})", "ids": cons}] if cons else []) + \
            [{"question": t, "ids": [i]} for i, t in enumerate(texts) if "consent" not in t.lower()]
    patch_loop(monkeypatch, chart_partial)
    monkeypatch.setattr(main, "group_questions", group_like_real)
    monkeypatch.setattr(main, "match_batch", still_unknown)
    st = make_state()
    r = TestClient(main.app).post("/autopilot", json={"run_id": st.id, "max_rounds": 6})
    consent = [q for q in asked if "consent" in q.lower()]
    assert len(consent) == 1, asked
