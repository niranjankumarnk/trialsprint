"""Public demo mode: replay for everyone, live runs behind a passcode.

Settings (environment variables):
  PUBLIC_DEMO=1          turn demo mode on (off by default, e.g. locally)
  DEMO_PASSCODE          passcode for live runs; if unset, live runs are off
  DEMO_MAX_TRIALS=50     cap on trials per live run
  DEMO_DAILY_CAP_USD=5   stop live model use once today's (UTC) spend reaches this

In demo mode the endpoints that call the model (/run, /questions, /answer)
require the passcode in the X-Demo-Passcode header, only one live run can
stream at a time, and spending is capped per day. The spend counter lives in
memory, so it resets when the server restarts (for example when a free Render
instance spins down); keep a spending limit on the Fireworks account as well.
"""
from __future__ import annotations

import hmac
import os
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

import llm

PUBLIC_DEMO = os.getenv("PUBLIC_DEMO", "").strip().lower() in ("1", "true", "yes", "on")
DEMO_PASSCODE = os.getenv("DEMO_PASSCODE", "")
DEMO_MAX_TRIALS = int(os.getenv("DEMO_MAX_TRIALS", "50"))
DEMO_DAILY_CAP_USD = float(os.getenv("DEMO_DAILY_CAP_USD", "5"))

MAX_FAILED_PER_HOUR = 10
RUN_SLOT_STALE_S = 900  # a slot not released within 15 min (e.g. dropped connection) counts as free
_failed: dict[str, deque] = defaultdict(deque)
_run_slot_taken_at = 0.0


def run_slot_taken() -> bool:
    return time.time() - _run_slot_taken_at < RUN_SLOT_STALE_S


def take_run_slot() -> None:
    global _run_slot_taken_at
    _run_slot_taken_at = time.time()


def release_run_slot() -> None:
    global _run_slot_taken_at
    _run_slot_taken_at = 0.0


def _deny(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, {"code": code, "message": message})


def client_ip(request: Request) -> str:
    # Render (and most hosts) put the visitor's address first in X-Forwarded-For.
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "?")


def cap_reached() -> bool:
    return PUBLIC_DEMO and llm.spent_today() >= DEMO_DAILY_CAP_USD


def check_passcode(request: Request) -> None:
    """Raise unless the X-Demo-Passcode header matches. No-op outside demo mode.
    Wrong attempts are rate-limited per address, same as for live runs."""
    if not PUBLIC_DEMO:
        return
    if not DEMO_PASSCODE:
        raise _deny(403, "live_disabled", "Live runs are turned off on this demo.")
    ip = client_ip(request)
    attempts = _failed[ip]
    while attempts and attempts[0] < time.time() - 3600:
        attempts.popleft()
    if len(attempts) >= MAX_FAILED_PER_HOUR:
        raise _deny(429, "too_many_attempts", "Too many wrong passcodes from this address; try again in an hour.")
    given = request.headers.get("x-demo-passcode", "")
    if not hmac.compare_digest(given.encode(), DEMO_PASSCODE.encode()):
        attempts.append(time.time())
        raise _deny(403, "passcode", "Wrong or missing passcode.")


def require_live(request: Request, needs_run_slot: bool = False) -> None:
    """Raise unless this request may use the model. No-op outside demo mode."""
    check_passcode(request)
    if PUBLIC_DEMO and cap_reached():
        raise _deny(429, "daily_cap", "Today's budget for live runs is used up.")
    if needs_run_slot and run_slot_taken():
        raise _deny(409, "busy", "Another live run is in progress.")


def config() -> dict:
    """What the page needs to know; never includes the passcode or spend figures."""
    return {
        "public_demo": PUBLIC_DEMO,
        "live_enabled": (not PUBLIC_DEMO) or bool(DEMO_PASSCODE),
        "passcode_required": PUBLIC_DEMO,
        "max_trials": DEMO_MAX_TRIALS if PUBLIC_DEMO else 500,
        "live_available_today": not cap_reached(),
        "live_run_active": PUBLIC_DEMO and run_slot_taken(),
    }
