"""Public demo mode: replay is open, live model use needs the passcode, one
live run at a time, at most DEMO_MAX_TRIALS trials, and a daily spend cap.
No model calls: requests are refused before any, or trials are faked."""
import gzip
import json
import time

import pytest
from fastapi.testclient import TestClient

import demo
import llm
import main

PATIENT = "Invented. Age 62, female. Stage IV NSCLC. ECOG 1."


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(demo, "PUBLIC_DEMO", True)
    monkeypatch.setattr(demo, "DEMO_PASSCODE", "correct horse")
    monkeypatch.setattr(demo, "DEMO_MAX_TRIALS", 50)
    monkeypatch.setattr(demo, "DEMO_DAILY_CAP_USD", 5.0)
    monkeypatch.setattr(demo, "_failed", demo.defaultdict(demo.deque))
    monkeypatch.setattr(demo, "DEMO_OPEN_TRIALS", 0)  # the open-run tests below turn it on
    monkeypatch.setattr(demo, "_open_runs", demo.defaultdict(demo.deque))
    monkeypatch.setattr(llm, "DAILY_COST", llm.Counter())
    demo.release_run_slot()
    # One small committed-style demo run, gzipped.
    saved = {"meta": {"patient": PATIENT, "condition": "x", "mode": "batch", "trials": 1, "saved_at": "t",
                      "total_s": 1.0, "first_result_s": 0.5, "criteria_checked": 1},
             "events": [{"t": 0, "event": "trials", "data": {"trials": [{"nct_id": "NCT1", "title": "T", "phase": "", "url": ""}]}},
                        {"t": 0.1, "event": "criteria", "data": {"trial": 0, "criteria": [{"type": "inclusion", "text": "Age >= 18"}]}},
                        {"t": 0.2, "event": "criterion", "data": {"trial": 0, "index": 0, "verdict": "pass", "reason": "r", "question": "", "model": "m"}},
                        {"t": 0.3, "event": "done", "data": {"ranking": []}}]}
    (tmp_path / "example1_demo.json.gz").write_bytes(gzip.compress(json.dumps(saved).encode()))
    monkeypatch.setattr(main, "DEMO_RUNS_DIR", tmp_path)
    monkeypatch.setattr(main, "RUNS_DIR", tmp_path / "own")
    return TestClient(main.app)


def run_body(n=50):
    return {"patient": PATIENT, "max_trials": n}


def test_live_run_needs_passcode(client):
    r = client.post("/run", json=run_body())
    assert r.status_code == 403 and r.json()["detail"]["code"] == "passcode"
    r = client.post("/run", json=run_body(), headers={"X-Demo-Passcode": "wrong"})
    assert r.status_code == 403


def test_questions_and_answers_need_passcode_too(client):
    assert client.post("/questions", json={"run_id": "x"}).status_code == 403
    assert client.post("/answer", json={"run_id": "x", "question_id": "y", "answer": "z"}).status_code == 403


def test_too_many_wrong_passcodes_are_blocked(client):
    for _ in range(demo.MAX_FAILED_PER_HOUR):
        client.post("/run", json=run_body(), headers={"X-Demo-Passcode": "guess"})
    r = client.post("/run", json=run_body(), headers={"X-Demo-Passcode": "correct horse"})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "too_many_attempts"


def test_daily_cap_blocks_live_runs(client):
    llm.DAILY_COST[time.strftime("%Y-%m-%d", time.gmtime())] = 5.01
    r = client.post("/run", json=run_body(), headers={"X-Demo-Passcode": "correct horse"})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "daily_cap"
    assert client.get("/config").json()["live_available_today"] is False


def test_one_live_run_at_a_time(client):
    demo.take_run_slot()
    r = client.post("/run", json=run_body(), headers={"X-Demo-Passcode": "correct horse"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "busy"
    demo.release_run_slot()


def test_live_run_is_capped_and_releases_its_slot(client, monkeypatch):
    seen = {}

    async def fake_fetch(condition, n):
        seen["n"] = n
        return [], True  # no trials: no model calls
    monkeypatch.setattr(main, "fetch_trials", fake_fetch)
    r = client.post("/run", json=run_body(300), headers={"X-Demo-Passcode": "correct horse"})
    assert r.status_code == 200 and seen["n"] == 50
    assert not demo.run_slot_taken()


def test_replay_and_saved_runs_need_no_passcode(client):
    runs = client.get("/runs").json()["runs"]
    assert runs[0]["name"] == "example1_demo.json.gz" and runs[0]["demo"] is True
    r = client.post("/replay", json={"name": "example1_demo.json.gz", "speed": 0})
    assert r.status_code == 200 and "event: replay" in r.text and "event: done" in r.text


def test_config_reveals_no_secrets(client):
    cfg = client.get("/config").json()
    assert cfg["public_demo"] and cfg["passcode_required"] and cfg["max_trials"] == 50
    assert "correct horse" not in json.dumps(cfg)
    assert client.get("/healthz").json() == {"ok": True}


def test_outside_demo_mode_nothing_is_required(monkeypatch):
    monkeypatch.setattr(demo, "PUBLIC_DEMO", False)
    cfg = TestClient(main.app).get("/config").json()
    assert cfg["public_demo"] is False and cfg["live_enabled"] and cfg["max_trials"] == 500


def test_runs_recorded_on_the_server_are_hidden_in_demo_mode(client, tmp_path):
    own = tmp_path / "own"
    own.mkdir()
    (own / "20261216-000000_1trials_batch_x.json").write_text(json.dumps({"meta": {"patient": "typed by a passcode holder"}, "events": []}))
    names = [r["name"] for r in client.get("/runs").json()["runs"]]
    assert names == ["example1_demo.json.gz"]
    assert client.post("/replay", json={"name": "20261216-000000_1trials_batch_x.json", "speed": 0}).status_code == 404


def test_download_demo_run_needs_no_passcode(client):
    r = client.get("/runs/download", params={"name": "example1_demo.json.gz"})
    assert r.status_code == 200
    assert json.loads(gzip.decompress(r.content))["meta"]["condition"] == "x"
    assert "example1_demo.json.gz" in r.headers.get("content-disposition", "")


def test_download_own_run_needs_passcode_in_demo_mode(client, tmp_path):
    own = tmp_path / "own"
    own.mkdir()
    (own / "myrun.json").write_text(json.dumps({"meta": {"patient": "typed by a passcode holder"}}))
    r = client.get("/runs/download", params={"name": "myrun.json"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "passcode"
    r = client.get("/runs/download", params={"name": "myrun.json"}, headers={"X-Demo-Passcode": "correct horse"})
    assert r.status_code == 200 and json.loads(r.text)["meta"]["patient"].startswith("typed by")
    assert r.headers["cache-control"] == "no-store"


def test_download_unknown_run_is_404(client):
    assert client.get("/runs/download", params={"name": "nope.json"}).status_code == 404


def test_download_works_without_passcode_outside_demo_mode(client, monkeypatch, tmp_path):
    monkeypatch.setattr(demo, "PUBLIC_DEMO", False)
    own = tmp_path / "own"
    own.mkdir()
    (own / "myrun.json").write_text(json.dumps({"meta": {"patient": "local"}}))
    assert client.get("/runs/download", params={"name": "myrun.json"}).status_code == 200


def fake_no_trials(monkeypatch, seen):
    async def fake_fetch(condition, n):
        seen["n"] = n
        return [], True  # no trials: no model calls
    monkeypatch.setattr(main, "fetch_trials", fake_fetch)


def test_open_runs_need_no_passcode_but_are_small(client, monkeypatch):
    monkeypatch.setattr(demo, "DEMO_OPEN_TRIALS", 10)
    seen = {}
    fake_no_trials(monkeypatch, seen)
    r = client.post("/run", json=run_body(50))
    assert r.status_code == 200 and seen["n"] == 10
    r = client.post("/run", json=run_body(50), headers={"X-Demo-Passcode": "correct horse"})
    assert r.status_code == 200 and seen["n"] == 50  # the passcode still unlocks full runs
    cfg = client.get("/config").json()
    assert cfg["open_trials"] == 10 and cfg["live_enabled"] and not cfg["passcode_required"]


def test_open_runs_still_reject_a_wrong_passcode(client, monkeypatch):
    monkeypatch.setattr(demo, "DEMO_OPEN_TRIALS", 10)
    r = client.post("/run", json=run_body(), headers={"X-Demo-Passcode": "wrong"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "passcode"


def test_open_runs_are_rate_limited_per_address(client, monkeypatch):
    monkeypatch.setattr(demo, "DEMO_OPEN_TRIALS", 10)
    fake_no_trials(monkeypatch, {})
    for _ in range(demo.OPEN_RUNS_PER_HOUR):
        assert client.post("/run", json=run_body()).status_code == 200
    r = client.post("/run", json=run_body())
    assert r.status_code == 429 and r.json()["detail"]["code"] == "open_limit"
    # passcode holders are not counted against the open limit
    assert client.post("/run", json=run_body(), headers={"X-Demo-Passcode": "correct horse"}).status_code == 200


def test_open_runs_stop_at_the_daily_cap(client, monkeypatch):
    monkeypatch.setattr(demo, "DEMO_OPEN_TRIALS", 10)
    llm.DAILY_COST[time.strftime("%Y-%m-%d", time.gmtime())] = 5.01
    r = client.post("/run", json=run_body())
    assert r.status_code == 429 and r.json()["detail"]["code"] == "daily_cap"


def test_front_page_and_screener_routes(client):
    front = client.get("/")
    assert front.status_code == 200 and "You be the screener" in front.text and 'href="/app"' in front.text
    app = client.get("/app")
    assert app.status_code == 200 and 'id="hero"' in app.text
