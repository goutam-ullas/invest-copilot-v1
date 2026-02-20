from __future__ import annotations

import time

from app.integrations import finnhub


def test_seconds_until_allowed_enforces_min_interval(monkeypatch):
    now = time.time()
    monkeypatch.setattr(finnhub, "_CALLS_WINDOW", [now], raising=False)
    monkeypatch.setattr(finnhub, "_MAX_CALLS_PER_MIN", 9999, raising=False)
    monkeypatch.setattr(finnhub, "_MIN_INTERVAL_SECONDS", 0.5, raising=False)

    wait_s = finnhub._seconds_until_allowed()
    assert wait_s > 0
    assert wait_s <= 0.5


def test_seconds_until_allowed_enforces_window_cap(monkeypatch):
    now = time.time()
    monkeypatch.setattr(finnhub, "_CALLS_WINDOW", [now - 1, now - 0.5], raising=False)
    monkeypatch.setattr(finnhub, "_MAX_CALLS_PER_MIN", 2, raising=False)
    monkeypatch.setattr(finnhub, "_MIN_INTERVAL_SECONDS", 0.0, raising=False)

    wait_s = finnhub._seconds_until_allowed()
    assert wait_s > 58.0
