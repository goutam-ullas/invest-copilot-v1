# tests/test_supply_chain_engine.py
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.supply_chain_engine import (
    run_supply_chain_refresh,
    extract_supply_chain,
    get_latest_supply_chain,
    get_concentration_summary,
    _normalize_response,
    _filter_counterparties,
    _norm_cp_name,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


# ---------------------------------------------------------------------------
# run_supply_chain_refresh
# ---------------------------------------------------------------------------

def test_run_supply_chain_refresh_disabled(db_engine, monkeypatch):
    """SUPPLY_CHAIN_ENABLED=False → skipped."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.supply_chain_engine.SUPPLY_CHAIN_ENABLED", False)
    result = run_supply_chain_refresh(symbols=["AAPL"])
    assert result["ok"] is True
    assert result.get("skipped") is True


def test_extract_supply_chain_disabled(db_engine, monkeypatch):
    """SUPPLY_CHAIN_ENABLED=False → flag_off reason."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.supply_chain_engine.SUPPLY_CHAIN_ENABLED", False)
    result = extract_supply_chain("AAPL")
    assert result["ok"] is False
    assert result["reason"] == "flag_off"


def test_extract_supply_chain_no_filing(db_engine, monkeypatch):
    """No filing text → no_filing_text reason."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.supply_chain_engine.SUPPLY_CHAIN_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.supply_chain_engine._get_filing_text",
        lambda conn, sym: (None, None, None),
    )
    result = extract_supply_chain("AAPL")
    assert result["ok"] is False
    assert result["reason"] == "no_filing_text"


# ---------------------------------------------------------------------------
# _normalize_response
# ---------------------------------------------------------------------------

def test_normalize_response_dict():
    result = _normalize_response({"counterparties": [{"counterparty_name": "Apple"}]})
    assert len(result) == 1
    assert result[0]["counterparty_name"] == "Apple"


def test_normalize_response_string():
    import json
    result = _normalize_response(json.dumps({"counterparties": [{"counterparty_name": "Google"}]}))
    assert len(result) == 1


def test_normalize_response_empty():
    assert _normalize_response("not json") == []
    assert _normalize_response(None) == []


# ---------------------------------------------------------------------------
# get_latest_supply_chain + get_concentration_summary
# ---------------------------------------------------------------------------

def test_get_latest_supply_chain_missing(db_engine, monkeypatch):
    """No edges → None."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    assert get_latest_supply_chain("AAPL") is None


def test_get_latest_supply_chain_found(db_engine, monkeypatch):
    """Seeded edges → returns list."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO supply_chain_edges
              (symbol, as_of, counterparty_name, relation_type, concentration_pct, confidence)
            VALUES
              ('AAPL', '2026-01-01', 'Foxconn', 'supplier', 35.0, 0.9),
              ('AAPL', '2026-01-01', 'US Government', 'customer', 15.0, 0.8),
              ('AAPL', '2026-01-01', 'Samsung', 'supplier', 20.0, 0.85)
        """))
        conn.commit()

    result = get_latest_supply_chain("AAPL")
    assert result is not None
    assert len(result) == 3
    # Sorted by concentration_pct DESC
    assert result[0]["counterparty_name"] == "Foxconn"


def test_get_concentration_summary(db_engine, monkeypatch):
    """Concentration summary aggregates correctly."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO supply_chain_edges
              (symbol, as_of, counterparty_name, relation_type, concentration_pct, confidence)
            VALUES
              ('MSFT', '2026-01-01', 'Amazon Web Services', 'customer', 30.0, 0.9),
              ('MSFT', '2026-01-01', 'Dell', 'customer', 15.0, 0.8),
              ('MSFT', '2026-01-01', 'HP Inc', 'customer', 10.0, 0.7),
              ('MSFT', '2026-01-01', 'TSMC', 'supplier', 60.0, 0.95),
              ('MSFT', '2026-01-01', 'Samsung', 'supplier', 20.0, 0.8)
        """))
        conn.commit()

    summary = get_concentration_summary("MSFT")
    assert summary is not None
    assert summary["top3_customer_pct"] == pytest.approx(55.0)
    assert summary["concentration_risk"] == "HIGH"
    assert summary["customer_count"] == 3
    assert summary["supplier_count"] == 2
    assert summary["single_source_count"] == 1  # TSMC at 60%


def test_get_concentration_summary_low_risk(db_engine, monkeypatch):
    """Low concentration → LOW risk."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO supply_chain_edges
              (symbol, as_of, counterparty_name, relation_type, concentration_pct, confidence)
            VALUES
              ('JNJ', '2026-01-01', 'CVS', 'customer', 8.0, 0.85),
              ('JNJ', '2026-01-01', 'Walgreens', 'customer', 6.0, 0.8),
              ('JNJ', '2026-01-01', 'McKesson', 'customer', 5.0, 0.75)
        """))
        conn.commit()

    summary = get_concentration_summary("JNJ")
    assert summary is not None
    assert summary["top3_customer_pct"] == pytest.approx(19.0)
    assert summary["concentration_risk"] == "LOW"


# ---------------------------------------------------------------------------
# _normalize_response — must unwrap the JSON-schema envelope _call_claude can
# echo ({"type":"object","properties":{"counterparties":[...]}}). Before this,
# every extraction silently parsed to 0 counterparties (table stayed empty).
# ---------------------------------------------------------------------------

def test_normalize_response_top_level():
    raw = {"counterparties": [{"counterparty_name": "TSMC", "relation_type": "supplier", "confidence": 0.9}]}
    out = _normalize_response(raw)
    assert len(out) == 1 and out[0]["counterparty_name"] == "TSMC"


def test_normalize_response_schema_envelope():
    raw = {"type": "object", "properties": {"counterparties": [
        {"counterparty_name": "Coca-Cola FEMSA", "relation_type": "customer", "confidence": 0.95}]}}
    out = _normalize_response(raw)
    assert len(out) == 1 and out[0]["counterparty_name"] == "Coca-Cola FEMSA"


def test_normalize_response_json_string():
    out = _normalize_response('{"counterparties": [{"counterparty_name": "Foxconn", "relation_type": "supplier", "confidence": 0.8}]}')
    assert len(out) == 1 and out[0]["counterparty_name"] == "Foxconn"


def test_normalize_response_garbage():
    assert _normalize_response("not json") == []
    assert _normalize_response({"foo": "bar"}) == []
    assert _normalize_response(None) == []


# ---------------------------------------------------------------------------
# _filter_counterparties — deterministic noise cleanup (dedup + own-entity /
# competitor / investor / generic-label filters). Addresses the noise the
# 5-name accuracy test surfaced (Mellanox, Groq, KKR, near-dupes).
# ---------------------------------------------------------------------------

def _cp(name, rel="customer", conf=0.9, conc=None, sym=None):
    return {
        "counterparty_name": name, "relation_type": rel, "confidence": conf,
        "concentration_pct": conc, "revenue_pct": None, "peer_analog": None,
        "counterparty_symbol": sym,
    }


def test_norm_cp_name_collapses_suffixes_and_parens():
    assert _norm_cp_name("Coca-Cola HBC AG (CCHBC)") == _norm_cp_name("Coca-Cola HBC AG")
    assert _norm_cp_name("Foxconn Technology Co., Ltd.") == "foxconn technology"


def test_filter_dedups_near_duplicates(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda *a, **k: {})
    cps = [_cp("Coca-Cola HBC AG (CCHBC)", conf=0.8, conc=12.0),
           _cp("Coca-Cola HBC AG", conf=0.95)]
    out = _filter_counterparties(db_engine, "KO", cps)
    assert len(out) == 1
    assert out[0]["confidence"] == 0.95          # higher-confidence kept
    assert out[0]["concentration_pct"] == 12.0   # pct merged from the dropped twin


def test_filter_drops_own_acquired_entity(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda *a, **k: {})
    out = _filter_counterparties(db_engine, "NVDA", [_cp("Mellanox (Acquired 2020)", rel="supplier")])
    assert out == []


def test_filter_drops_investor(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda *a, **k: {})
    out = _filter_counterparties(db_engine, "AVGO", [_cp("KKR & Co. Inc.")])
    assert out == []


def test_filter_generic_label_needs_pct(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda *a, **k: {})
    out = _filter_counterparties(db_engine, "AVGO", [_cp("Hyperscalers"), _cp("Distributors", conc=42.0)])
    names = {o["counterparty_name"] for o in out}
    assert "Hyperscalers" not in names   # generic, no %
    assert "Distributors" in names       # generic but carries a concentration %


def test_filter_drops_peer_competitor(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda *a, **k: {"peer_symbols": ["AMD"]})
    out = _filter_counterparties(db_engine, "NVDA", [_cp("Advanced Micro Devices", sym="AMD")])
    assert out == []


def test_filter_keeps_real_counterparties(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda *a, **k: {"peer_symbols": []})
    cps = [_cp("Coca-Cola FEMSA, S.A.B. de C.V.", conf=0.95),
           _cp("Cutrale Citrus Juices U.S.A., Inc.", rel="supplier", conf=0.9)]
    out = _filter_counterparties(db_engine, "KO", cps)
    assert len(out) == 2


def test_filter_drops_descriptive_generic_variants(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda *a, **k: {})
    cps = [
        _cp("All major cloud service providers (CSPs)"),
        _cp("Hyperscalers (generic category with disclosed concentration)"),
        _cp("Taiwan Semiconductor Manufacturing Company", rel="supplier", conf=0.95),
    ]
    out = _filter_counterparties(db_engine, "NVDA", cps)
    names = [o["counterparty_name"] for o in out]
    assert names == ["Taiwan Semiconductor Manufacturing Company"]  # variants dropped, real name kept


def test_filter_keeps_generic_label_with_pct(db_engine, monkeypatch):
    # a category label WITH a disclosed concentration % is a real signal — keep it
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda *a, **k: {})
    out = _filter_counterparties(db_engine, "AVGO", [_cp("All major cloud service providers", conc=35.0)])
    assert len(out) == 1


# ---------------------------------------------------------------------------
# _verify_counterparties — Phase-2 semantic verifier (mocked LLM). Drops what
# the deterministic filter can't judge (private competitors, descriptive
# generics); fail-open on error / partial response.
# ---------------------------------------------------------------------------

def test_verify_drops_rejected_keeps_approved(monkeypatch):
    import app.engines.supply_chain_engine as sce
    cands = [_cp("TSMC", rel="supplier", conf=0.9), _cp("Groq, Inc.", rel="supplier", conf=0.9),
             _cp("Hyperscale Companies", conf=0.8)]
    monkeypatch.setattr("app.integrations.openai_llm._call_claude",lambda **k: {"verdicts": [
        {"name": "TSMC", "keep": True},
        {"name": "Groq, Inc.", "keep": False, "reason": "competitor"},
        {"name": "Hyperscale Companies", "keep": False, "reason": "generic"},
    ]})
    out = sce._verify_counterparties("NVDA", cands)
    names = {c["counterparty_name"] for c in out}
    assert names == {"TSMC"}


def test_verify_merges_concentration_pct(monkeypatch):
    import app.engines.supply_chain_engine as sce
    cands = [_cp("Distributors", conc=None)]
    monkeypatch.setattr("app.integrations.openai_llm._call_claude",lambda **k: {"verdicts": [
        {"name": "Distributors", "keep": True, "concentration_pct": 42.0},
    ]})
    out = sce._verify_counterparties("AVGO", cands)
    assert len(out) == 1 and out[0]["concentration_pct"] == 42.0


def test_verify_fail_open_on_error(monkeypatch):
    import app.engines.supply_chain_engine as sce
    cands = [_cp("TSMC", rel="supplier")]
    def _boom(**k):
        raise RuntimeError("llm down")
    monkeypatch.setattr("app.integrations.openai_llm._call_claude",_boom)
    assert sce._verify_counterparties("NVDA", cands) == cands  # unchanged


def test_verify_fail_open_on_empty_verdicts(monkeypatch):
    import app.engines.supply_chain_engine as sce
    cands = [_cp("TSMC", rel="supplier")]
    monkeypatch.setattr("app.integrations.openai_llm._call_claude",lambda **k: {"verdicts": []})
    assert sce._verify_counterparties("NVDA", cands) == cands


def test_concentration_summary_clamps_overlapping_pcts(db_engine, monkeypatch):
    """Overlapping disclosures (US Gov + DoD) can sum >100%; top3 is clamped."""
    monkeypatch.setattr("app.engines.supply_chain_engine.get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        conn.execute(text("""
            INSERT INTO supply_chain_edges
              (symbol, as_of, counterparty_name, relation_type, concentration_pct, confidence)
            VALUES
              ('LMT', '2026-01-01', 'U.S. Government', 'customer', 72.0, 0.95),
              ('LMT', '2026-01-01', 'Department of Defense', 'customer', 63.0, 0.9),
              ('LMT', '2026-01-01', 'International', 'customer', 28.0, 0.85)
        """))
        conn.commit()
    s = get_concentration_summary("LMT")
    assert s is not None
    assert s["top3_customer_pct"] == 100.0   # 72+63+28=163 → clamped
    assert s["concentration_risk"] == "HIGH"
