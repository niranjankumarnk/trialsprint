"""Baseline prices for the Nexus panel's savings line, taken from Fireworks.

The Fireworks Usage Savings API (POST /v1/accounts/{id}/usageSavings:query)
reports, per day and model, the account's actual cost and the cost of the
same tokens on a baseline model (Claude Opus 5.5 by default). It does not
report per run. The baseline is one price list applied to token counts, so
the per-token baseline prices are recovered from the API's own rows by least
squares and accepted only if they reproduce every row (within 0.5%). The page
then prices a run's tokens with them and labels the result an estimate.

No price is hard-coded: if the API or the fit fails, the savings line says
it is unavailable. Results are cached for 6 hours.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import time

import httpx

log = logging.getLogger("trialsprint.savings")
API = "https://api.fireworks.ai/v1"
CACHE_S = 6 * 3600
MAX_REL_ERROR = 0.005
COLS = ("inputTokens", "cacheReadInputTokens", "cacheWriteInputTokens", "outputTokens")
NAMES = ("input", "cache_read", "cache_write", "output")

FAIL_CACHE_S = 300  # retry a failed lookup after 5 minutes
_cache: dict = {"at": 0.0, "value": None}


def _money(m: dict | None) -> float:
    if not m:
        return 0.0
    return int(m.get("units", 0) or 0) + (m.get("nanos", 0) or 0) / 1e9


def _solve(rows: list[list[float]], y: list[float]) -> list[float]:
    """Least squares (normal equations, Gauss-Jordan with pivoting)."""
    n = len(rows[0])
    m = [[sum(r[i] * r[j] for r in rows) for j in range(n)] + [sum(r[i] * v for r, v in zip(rows, y))]
         for i in range(n)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-12:
            raise ValueError("token columns are not independent")
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [a - f * b for a, b in zip(m[r], m[c])]
    return [m[i][n] / m[i][i] for i in range(n)]


def fit_rates(usage_rows: list[dict]) -> dict:
    """Per-token baseline prices from Usage Savings rows. Raises ValueError if they
    do not reproduce the rows, so nothing approximate is ever shown as exact."""
    data = [([float(r.get(c, 0) or 0) for c in COLS], _money(r.get("baselineCost"))) for r in usage_rows]
    data = [(x, b) for x, b in data if b > 0]
    used = [i for i in range(len(COLS)) if any(x[i] for x, _ in data)]  # skip token types never seen
    if len(data) < len(used) + 1:
        raise ValueError(f"only {len(data)} usage rows; need more than {len(used)} to check the fit")
    rates = _solve([[x[i] for i in used] for x, _ in data], [b for _, b in data])
    worst = max(abs(sum(rate * x[i] for rate, i in zip(rates, used)) - b) / b for x, b in data)
    if worst > MAX_REL_ERROR or any(r < 0 for r in rates):
        raise ValueError(f"baseline rows do not fit one price list (worst error {worst:.1%})")
    per_m = {NAMES[i]: round(rate * 1e6, 4) for rate, i in zip(rates, used)}
    return {"per_million": per_m, "rows_used": len(data), "max_error": round(worst, 6)}


async def _account_id(client: httpx.AsyncClient, key: str) -> str:
    if os.getenv("FIREWORKS_ACCOUNT_ID"):
        return os.environ["FIREWORKS_ACCOUNT_ID"].strip()
    r = await client.get(f"{API}/accounts", headers={"Authorization": f"Bearer {key}"})
    r.raise_for_status()
    accounts = r.json().get("accounts") or []
    if not accounts:
        raise ValueError("no Fireworks account visible to this key")
    return accounts[0]["name"].split("/")[-1]


async def basis() -> dict:
    """{available, baseline, price_version, per_million: {input, cache_read, ...}, ...}
    or {available: False, reason}. Never includes account usage or spend."""
    v = _cache["value"]
    if v is not None and time.time() - _cache["at"] < (CACHE_S if v.get("available") else FAIL_CACHE_S):
        return v
    key = (os.getenv("FIREWORKS_API_KEY") or "").strip()
    if not key:
        return {"available": False, "reason": "No Fireworks API key on the server."}
    today = dt.datetime.now(dt.timezone.utc).date()
    start, end = today - dt.timedelta(days=30), today + dt.timedelta(days=1)
    body = {"startDate": {"year": start.year, "month": start.month, "day": start.day},
            "endDate": {"year": end.year, "month": end.month, "day": end.day},
            "timeDimension": "DAY", "groupBy": ["MODEL"], "scope": "SELF", "pageSize": 1000}
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            account = await _account_id(client, key)
            r = await client.post(f"{API}/accounts/{account}/usageSavings:query",
                                  headers={"Authorization": f"Bearer {key}"}, json=body)
            r.raise_for_status()
            d = r.json()
        out = {"available": True, **fit_rates(d.get("usageSavings") or []),
               "baseline": (d.get("basis") or {}).get("baselineModelId", ""),
               "provider": (d.get("basis") or {}).get("baselineProvider", ""),
               "price_version": ", ".join((d.get("basis") or {}).get("priceVersionIds") or []),
               "source": "Fireworks Usage Savings API"}
    except Exception as exc:  # noqa: BLE001
        log.warning("savings basis unavailable: %s", exc)
        out = {"available": False, "reason": f"Usage Savings API unavailable ({type(exc).__name__})."}
    _cache.update(at=time.time(), value=out)
    return out
