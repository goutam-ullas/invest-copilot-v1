"""A stored history that has enough rows but is a week behind must not pass as
fresh: Apple's rows stopped at August 28 while the sync kept answering 'from
store', and every downstream read priced against a stale close."""
from __future__ import annotations

import time

from app.data import market_data


def _rows(n: int, newest_age_days: int) -> list[dict]:
    now = int(time.time())
    out = []
    for k in range(n):
        ts = now - (newest_age_days + k) * 86400
        out.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(ts)), "close": 100.0 + k})
    return out


def test_stale_store_triggers_a_fetch_and_fresh_store_does_not(monkeypatch):
    fetched = []
    monkeypatch.setattr(market_data, "is_international", lambda s: False)
    monkeypatch.setattr(market_data, "_region_allowed", lambda r: True)
    monkeypatch.setattr(market_data, "_provider_list", lambda region=None: ["polygon"])
    monkeypatch.setattr(market_data, "_history_from_polygon", lambda s, f, t: fetched.append(s) or _rows(20, 0))
    monkeypatch.setattr(market_data, "_upsert_history_rows", lambda *a, **k: None)
    monkeypatch.setattr(market_data, "_MARKET_DATA_DB_MIN_ROWS", 5)

    monkeypatch.setattr(market_data, "_history_from_store", lambda *a: _rows(30, 10))     # thirty rows, newest ten days old
    r = market_data.sync_daily_history("AAPL", lookback_days=30, region="us")
    assert r["ok"] and r["source"] == "polygon" and fetched == ["AAPL"]

    monkeypatch.setattr(market_data, "_history_from_store", lambda *a: _rows(30, 1))      # newest yesterday
    r = market_data.sync_daily_history("MSFT", lookback_days=30, region="us")
    assert r["ok"] and r.get("from_store") is True and fetched == ["AAPL"]

    assert market_data._store_is_current([], int(time.time())) is False
