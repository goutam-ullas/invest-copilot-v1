"""Public read pages: only active structures, no user fields, cached."""
from __future__ import annotations

import pytest

from app.engines.drivers import public_read as PR


def test_public_read_serves_active_structures_without_user_fields(monkeypatch):
    PR._CACHE.clear()
    monkeypatch.setattr("app.engines.drivers.store.latest_structure", lambda conn, sym, region="us": {"status": "active", "version": 12})
    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    class _Eng:
        def connect(self): return _Conn()
    monkeypatch.setattr("app.db.get_engine", lambda: _Eng())
    calls = {"n": 0}
    def fake_consult(sym, region="us", **kw):
        calls["n"] += 1
        assert kw.get("persist") is False and kw.get("user_id") is None
        return {"ok": True, "symbol": sym, "drivers": {"x": {}}, "price": {"spot": 1}, "occasion": {"kind": "price"}, "capture": {"stance": "hold"},
                "record": [1], "coverage": {"n": 1}, "case": {"a": 1}, "watches": [], "events": [], "evidence": {}}
    monkeypatch.setattr("app.engines.drivers.consultation.consult", fake_consult)
    out = PR.public_read("nvda")
    assert out["ok"] and out["symbol"] == "NVDA" and out["public"] is True
    for k in ("occasion", "capture", "record", "coverage", "case"):
        assert k not in out
    assert "not advice" in out["note"]
    PR.public_read("NVDA")
    assert calls["n"] == 1                                                      # cached


def test_public_read_refuses_a_name_without_an_active_structure(monkeypatch):
    PR._CACHE.clear()
    monkeypatch.setattr("app.engines.drivers.store.latest_structure", lambda conn, sym, region="us": {"status": "draft", "version": 3})
    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    class _Eng:
        def connect(self): return _Conn()
    monkeypatch.setattr("app.db.get_engine", lambda: _Eng())
    out = PR.public_read("TSM")
    assert out == {"ok": False, "symbol": "TSM", "reason": "no active structure"}
