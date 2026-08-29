"""A persisted inversion is rendered under "what the current price is pricing
in", so serving one solved against a different price or kernel is not a stale
cache — it is a false statement.

Two things made that easy to miss. Kernel configuration moves the implied growth
rate roughly 70x more than price does, so a kernel drift is the larger error and
the less visible one. And rows written before `kernel_id` existed carry None,
which reads as "no problem" rather than "unknown kernel" — all three rows in
production were in exactly that state.
"""
from __future__ import annotations

import pytest

from app.engines.expectations import expectations_inversion as xe


def _wire(monkeypatch, stored: dict, live_spot=100.0, fresh_ok=True):
    calls = {"invert": 0}

    class _Row:
        def __init__(self, v): self._v = v
        def fetchone(self): return (self._v,)

    class _Conn:
        def execute(self, *a, **k): return _Row(stored)
        def close(self): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(xe, "get_engine", lambda: type("E", (), {"connect": lambda s: _Conn()})())
    monkeypatch.setattr(xe, "_fetch_spot", lambda *a, **k: live_spot)
    monkeypatch.setattr(xe, "kernel_id", lambda *a, **k: "LIVE")

    def _fake_invert(*a, **k):
        calls["invert"] += 1
        return {"ok": fresh_ok, "kernel_id": "LIVE", "spot": live_spot, "fresh": True}

    monkeypatch.setattr(xe, "_invert", _fake_invert)
    return calls


def test_a_matching_row_is_served_as_is(monkeypatch):
    calls = _wire(monkeypatch, {"kernel_id": "LIVE", "spot": 100.0})
    r = xe.fetch_latest_implied("T")
    assert r.get("fresh") is None and calls["invert"] == 0


def test_a_row_from_a_different_kernel_is_recomputed(monkeypatch):
    calls = _wire(monkeypatch, {"kernel_id": "OLD", "spot": 100.0})
    r = xe.fetch_latest_implied("T")
    assert r["fresh"] is True and calls["invert"] == 1
    assert "kernel moved" in r["_recomputed_reason"]


def test_a_row_with_NO_kernel_id_is_recomputed(monkeypatch):
    """None is 'unknown kernel', not 'same kernel'. Every row in production was
    written before the field existed."""
    calls = _wire(monkeypatch, {"spot": 100.0})
    r = xe.fetch_latest_implied("T")
    assert calls["invert"] == 1
    assert "predates kernel_id" in r["_recomputed_reason"]


def test_a_moved_price_is_recomputed(monkeypatch):
    calls = _wire(monkeypatch, {"kernel_id": "LIVE", "spot": 100.0}, live_spot=110.0)
    r = xe.fetch_latest_implied("T")
    assert calls["invert"] == 1 and "spot moved" in r["_recomputed_reason"]


def test_a_small_price_move_is_tolerated(monkeypatch):
    calls = _wire(monkeypatch, {"kernel_id": "LIVE", "spot": 100.0}, live_spot=100.5)
    xe.fetch_latest_implied("T")
    assert calls["invert"] == 0


def test_it_RECOMPUTES_rather_than_rejecting(monkeypatch):
    """The repo's scar: an earlier freshness guard rejected the row and fell
    through to a path that served a STALER price than the one it rejected.
    Returning None here would blank the briefing block."""
    _wire(monkeypatch, {"kernel_id": "OLD", "spot": 100.0})
    assert xe.fetch_latest_implied("T") is not None


def test_a_failed_recompute_falls_back_to_the_stored_row(monkeypatch):
    """A row with a caveat beats no row at all."""
    _wire(monkeypatch, {"kernel_id": "OLD", "spot": 100.0, "marker": "stored"},
          fresh_ok=False)
    r = xe.fetch_latest_implied("T")
    assert r.get("marker") == "stored"


def test_the_recomputed_row_carries_its_kernel_id(monkeypatch):
    """Otherwise the guard fires on every read forever, because the row it just
    wrote is as unidentifiable as the one it replaced."""
    calls = _wire(monkeypatch, {"spot": 100.0})
    r = xe.fetch_latest_implied("T")
    assert r["kernel_id"] == "LIVE" and calls["invert"] == 1


def test_the_inversion_result_carries_kernel_id():
    import inspect
    src = inspect.getsource(xe._invert)
    assert '"kernel_id": kernel_id(sector)' in src
