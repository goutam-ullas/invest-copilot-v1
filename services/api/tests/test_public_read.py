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
        assert kw.get("persist") is True and kw.get("user_id") is None
        return {"ok": True, "symbol": sym,
                "structure": {"taxonomy_admission": {"status": "pass", "blockers": [], "repairs": []}},
                "audit": {"gate": {"status": "pass", "checks": {"issuer_driver_validity": {"x": {"status": "pass"}}}},
                          "polish": {"grade": "showcase"}, "flags": []},
                "drivers": {"x": {"issuer_driver_validity": {"status": "pass"}}}, "price": {"spot": 1}, "occasion": {"kind": "price"}, "capture": {"stance": "hold"},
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
    monkeypatch.setattr(PR, "_is_showcase_symbol", lambda symbol: False)
    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    class _Eng:
        def connect(self): return _Conn()
    monkeypatch.setattr("app.db.get_engine", lambda: _Eng())
    out = PR.public_read("NOPE")
    assert out == {"ok": False, "symbol": "NOPE", "reason": "no active structure"}


def test_public_read_cache_contract_rejects_blocked_taxonomy():
    cached = {
        "ok": True,
        "structure": {"taxonomy_admission": {"status": "blocked", "blockers": [{"driver_id": "gross_margin"}]}},
        "audit": {"gate": {"checks": {"issuer_driver_validity": {"gross_margin": {"status": "pass"}}}}},
        "drivers": {"gross_margin": {"issuer_driver_validity": {"status": "pass"}}},
    }

    assert PR._has_validity_contract(cached) is False


def test_public_read_cache_contract_rejects_material_blocked_driver():
    blocked = {
        "status": "blocked",
        "display_allowed": False,
        "price_needs_allowed": False,
        "driver_id": "edge_computing_growth",
    }
    cached = {
        "ok": True,
        "structure": {"taxonomy_admission": {"status": "pass", "blockers": [], "repairs": []}},
        "audit": {"gate": {"checks": {"issuer_driver_validity": {"edge_computing_growth": blocked}}}},
        "drivers": {
            "edge_computing_growth": {
                "label": "Edge Computing revenue growth",
                "issuer_driver_validity": blocked,
                "reported": {"value": 0.4, "basis": "model path"},
                "price_implied": {"value": None, "price_at": None},
            }
        },
        "sensitivities": [{"driver_id": "edge_computing_growth", "span_pct": 0.058}],
    }

    assert PR._has_validity_contract(cached) is False


def test_public_read_cache_contract_rejects_degraded_showcase_status():
    cached = {
        "ok": True,
        "structure": {"taxonomy_admission": {"status": "pass", "blockers": [], "repairs": []}},
        "audit": {
            "gate": {"status": "degraded", "checks": {"issuer_driver_validity": {"growth": {"status": "pass"}}}},
            "polish": {"grade": "showcase"},
            "flags": [],
        },
        "drivers": {"growth": {"issuer_driver_validity": {"status": "pass"}}},
    }

    assert PR._has_validity_contract(cached) is True
    assert PR._public_cache_ready(cached) is False


def test_public_read_cache_contract_rejects_medium_public_flags():
    cached = {
        "ok": True,
        "structure": {"taxonomy_admission": {"status": "pass", "blockers": [], "repairs": []}},
        "audit": {
            "gate": {"status": "pass", "checks": {"issuer_driver_validity": {"growth": {"status": "pass"}}}},
            "polish": {"grade": "showcase"},
            "flags": [{"severity": "medium", "code": "usefulness_top_driver_hidden"}],
        },
        "drivers": {"growth": {"issuer_driver_validity": {"status": "pass"}}},
    }

    assert PR._has_validity_contract(cached) is True
    assert PR._public_cache_ready(cached) is False


def test_public_read_cache_contract_rejects_impossible_forecast_calibration():
    cached = {
        "ok": True,
        "structure": {"taxonomy_admission": {"status": "pass", "blockers": [], "repairs": []}},
        "audit": {
            "gate": {
                "status": "pass",
                "checks": {
                    "issuer_driver_validity": {"margin": {"status": "pass"}},
                    "forecast_calibration": [{
                        "driver_id": "margin",
                        "bias": 89742.4199,
                        "mae": 89742.4199,
                    }],
                },
            },
            "checks": {
                "forecast_calibration": [{
                    "driver_id": "margin",
                    "bias": 89742.4199,
                    "mae": 89742.4199,
                }],
            },
            "polish": {"grade": "showcase"},
            "flags": [{"severity": "low", "code": "forecast_bias", "driver_id": "margin"}],
        },
        "drivers": {
            "margin": {
                "unit": "ratio",
                "issuer_driver_validity": {"status": "pass"},
            }
        },
    }

    assert PR._has_validity_contract(cached) is True
    assert PR._public_cache_ready(cached) is False


def test_showcase_public_read_attempts_repair_before_refusing(monkeypatch):
    PR._CACHE.clear()
    calls = {"repair": 0}
    monkeypatch.setattr("app.engines.drivers.store.latest_structure", lambda conn, sym, region="us": {"status": "draft", "version": 3})
    monkeypatch.setattr(PR, "_is_showcase_symbol", lambda symbol: symbol == "TSM")

    def fake_repair(conn, symbol, region):  # noqa: ANN001
        calls["repair"] += 1
        assert symbol == "TSM"
        return {"status": "active", "version": 4}

    monkeypatch.setattr(PR, "_repair_showcase_structure", fake_repair)
    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    class _Eng:
        def connect(self): return _Conn()
    monkeypatch.setattr("app.db.get_engine", lambda: _Eng())
    monkeypatch.setattr(PR, "_load_persistent", lambda conn, symbol, region, version: {"ok": True, "symbol": symbol, "structure": {"version": version}})

    out = PR.public_read("TSM")

    assert out["ok"] is True and out["symbol"] == "TSM"
    assert calls["repair"] == 1


def test_cached_public_read_uses_current_active_structure_status(monkeypatch):
    PR._CACHE.clear()
    monkeypatch.setattr("app.engines.drivers.store.latest_structure", lambda conn, sym, region="us": {"status": "active", "version": 4, "archetype": "foundry"})
    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    class _Eng:
        def connect(self): return _Conn()
    monkeypatch.setattr("app.db.get_engine", lambda: _Eng())
    monkeypatch.setattr(PR, "_load_persistent", lambda conn, symbol, region, version: {
        "ok": True,
        "symbol": symbol,
        "structure": {"version": version, "status": "draft"},
        "public": True,
    })

    out = PR.public_read("TSM")

    assert out["ok"] is True
    assert out["structure"]["version"] == 4
    assert out["structure"]["status"] == "active"
