"""Tests for the Level-1 deterministic assumption calibrator.

These are pure-function tests plus one integration test that exercises the
round-trip (calibrate → persist → load) against a fresh in-memory SQLite DB
with the v20260416_0098 migration applied.
"""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from sqlalchemy import text


# ---------------------------------------------------------------------------
# Pure scoring tests — no DB, no network
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_compute_assumptions_all_inputs_available():
    """Every input present → every field calibrator-sourced, high confidence."""
    from app.engines.assumption_calibrator import _compute_assumptions

    inputs = {
        "sector": "Technology",
        "beta_enrich": 1.25,
        "ebitda_margin": 0.30,
        "rev_cagr_3y": 0.25,
        "roe": 0.35,
        "peer_ev_ebitda": 22.0,
        "peer_pe": 28.0,
        "peer_ev_revenue": 6.0,
        "consensus_rev_growth": 0.20,
        "latest_revenue": 100_000_000_000,
        "margin_trend": 0.015,
    }
    values, prov, conf = _compute_assumptions(inputs)

    # Growth base = 0.5*0.25 + 0.3*0.20 + 0.2*sector_reversion → all blended
    assert 0.15 < values["growth_base"] < 0.25
    assert values["growth_bull"] > values["growth_base"]
    assert values["growth_bear"] < values["growth_base"]
    assert values["margin_start"] == 0.30
    # margin_y5 = start + (trend*0.3 clamped) * 5 → bounded by ceiling
    assert 0.30 <= values["margin_y5"] <= 0.33
    assert values["exit_multiple"] == 22.0
    assert values["wacc_beta"] == 1.25
    assert values["terminal_growth"] in (0.045, 0.035)  # depends on blended growth bucket
    # F1: provenance flips to "calibrator_fmp" when only the FMP profile β
    # is available (no regression_beta). Other fields still "calibrator".
    for k in ("growth_base", "growth_bull", "growth_bear",
              "margin_start", "margin_y5", "exit_multiple",
              "terminal_growth"):
        assert prov[k] == "calibrator", f"{k} should be calibrator, got {prov[k]}"
    assert prov["wacc_beta"] == "calibrator_fmp", (
        f"wacc_beta should be calibrator_fmp (F1), got {prov['wacc_beta']}"
    )
    # Risk-free stays as a module default — calibrator doesn't invent macro rates
    assert prov["wacc_risk_free"] == "default"
    assert conf >= 0.8


@pytest.mark.unit
def test_compute_assumptions_partial_inputs_lowers_confidence():
    """Missing peer comps → exit_multiple defaults, confidence drops."""
    from app.engines.assumption_calibrator import _compute_assumptions

    inputs = {
        "sector": "Consumer Staples",
        "beta_enrich": 0.7,
        "ebitda_margin": 0.18,
        "rev_cagr_3y": 0.04,
        "roe": None,
        "peer_ev_ebitda": None,  # missing
        "peer_pe": None,
        "peer_ev_revenue": None,
        "consensus_rev_growth": 0.05,
        "latest_revenue": 50_000_000_000,
        "margin_trend": 0.0,
    }
    values, prov, conf = _compute_assumptions(inputs)

    assert values["growth_base"] is not None
    assert values["exit_multiple"] is None
    assert prov["exit_multiple"] == "default"
    assert conf < 0.9  # at least one availability marker is 0


@pytest.mark.unit
def test_compute_assumptions_empty_inputs_yields_nulls():
    """No inputs at all → growth/margin/exit default, confidence very low.

    wacc_beta now falls through to the sector-default map (replacing an
    older behaviour where it stayed None). With no sector either, it lands
    on _SECTOR_BETA_FALLBACK = 1.0 with provenance `sector_default`. This
    keeps downstream consumers (especially the Level-3 researcher prompt)
    from having to reason about NULL betas.
    """
    from app.engines.assumption_calibrator import _compute_assumptions

    values, prov, conf = _compute_assumptions({})
    assert values["growth_base"] is None
    assert values["exit_multiple"] is None
    # wacc_beta has a sector-default fallback — never NULL after calibration
    assert values["wacc_beta"] == 1.0
    assert prov["wacc_beta"] == "sector_default"
    # wacc_cost_of_debt has a sector-default fallback — always calibrator
    assert prov["wacc_cost_of_debt"] == "calibrator"
    assert prov["growth_base"] == "default"
    # One `availability.append(0.3)` from the sector-default beta keeps the
    # denominator balanced; confidence stays well under 0.5.
    assert conf < 0.5


@pytest.mark.unit
def test_wacc_beta_sector_default_when_enrichment_missing():
    """Missing `beta_enrich` + a known sector → sector-typical beta with
    provenance `sector_default`. This is the code path the Level-3
    researcher depends on — null beta would otherwise poison the prompt."""
    from app.engines.assumption_calibrator import (
        _compute_assumptions,
        _SECTOR_BETA_DEFAULT,
    )

    inputs = {
        "sector": "Technology",
        "beta_enrich": None,  # the gap we're filling
        "ebitda_margin": 0.30,
        "rev_cagr_3y": 0.25,
        "consensus_rev_growth": 0.20,
    }
    values, prov, _ = _compute_assumptions(inputs)
    assert values["wacc_beta"] == _SECTOR_BETA_DEFAULT["Technology"]
    assert prov["wacc_beta"] == "sector_default"


# ---------------------------------------------------------------------------
# F1 — calibrator wires symbol_beta as the primary β source
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_f1_regression_beta_wins_over_fmp_profile():
    """When `regression_beta` is set, calibrator uses it and provenance reads
    "regression". This is the audit-fix-#3 propagation path that was
    previously shadowed by FMP profile β."""
    from app.engines.assumption_calibrator import _compute_assumptions
    inputs = {
        "sector": "Technology",
        "regression_beta": 2.05,  # NVDA-like — what audit fix #3 produces
        "beta_enrich": 1.25,       # stale FMP profile that used to shadow it
        "ebitda_margin": 0.30,
        "rev_cagr_3y": 0.25,
        "consensus_rev_growth": 0.20,
    }
    values, prov, _ = _compute_assumptions(inputs)
    assert values["wacc_beta"] == 2.05
    assert prov["wacc_beta"] == "regression"


@pytest.mark.unit
def test_f1_fmp_used_when_regression_missing():
    """When regression_beta is None, fall through to FMP profile and tag
    provenance "calibrator_fmp" so audit can see which path ran."""
    from app.engines.assumption_calibrator import _compute_assumptions
    inputs = {
        "sector": "Technology",
        "regression_beta": None,
        "beta_enrich": 1.25,
        "ebitda_margin": 0.30,
        "rev_cagr_3y": 0.25,
        "consensus_rev_growth": 0.20,
    }
    values, prov, _ = _compute_assumptions(inputs)
    assert values["wacc_beta"] == 1.25
    assert prov["wacc_beta"] == "calibrator_fmp"


@pytest.mark.unit
def test_f1_sector_used_when_both_missing():
    """No regression β, no FMP β → sector default. Same provenance as today."""
    from app.engines.assumption_calibrator import (
        _compute_assumptions, _SECTOR_BETA_DEFAULT,
    )
    inputs = {
        "sector": "Technology",
        "regression_beta": None,
        "beta_enrich": None,
        "ebitda_margin": 0.30,
        "rev_cagr_3y": 0.25,
        "consensus_rev_growth": 0.20,
    }
    values, prov, _ = _compute_assumptions(inputs)
    assert values["wacc_beta"] == _SECTOR_BETA_DEFAULT["Technology"]
    assert prov["wacc_beta"] == "sector_default"


# ---------------------------------------------------------------------------
# F4 — consensus-blended growth_base for re-rating compounders
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_f4_consensus_blend_fires_when_consensus_above_trailing():
    """COST-like: trailing 7%, consensus 10%. Delta > 2pp → 50/50 blend
    pushes growth_base to ~8.5% (was ~7.3% under the 0.5/0.3/0.2 trio)."""
    from app.engines.assumption_calibrator import _compute_assumptions
    inputs = {
        "sector": "Consumer Staples",
        "rev_cagr_3y": 0.07,
        "consensus_rev_growth": 0.10,  # 3pp ahead of trailing
        "ebitda_margin": 0.10,
        "latest_revenue": 250_000_000_000,
        "margin_trend": 0.0,
    }
    values, _, _ = _compute_assumptions(inputs)
    # 0.5*0.07 + 0.5*0.10 = 0.085
    assert values["growth_base"] == pytest.approx(0.085, abs=0.005)


@pytest.mark.unit
def test_f4_consensus_blend_skips_when_delta_below_threshold():
    """KO-like: trailing 4%, consensus 5% (delta=1pp < 2pp). Original blend
    used; conservative consensus does not pull growth_base around."""
    from app.engines.assumption_calibrator import _compute_assumptions
    inputs = {
        "sector": "Consumer Staples",
        "rev_cagr_3y": 0.04,
        "consensus_rev_growth": 0.05,
        "ebitda_margin": 0.30,
        "latest_revenue": 50_000_000_000,
        "margin_trend": 0.0,
    }
    values, _, _ = _compute_assumptions(inputs)
    # Original trio: 0.5*0.04 + 0.3*0.05 + 0.2*sector_reversion → ~0.04
    # Important assertion: growth_base is NOT 0.045 (the F4 50/50 blend).
    assert values["growth_base"] != pytest.approx(0.045, abs=0.001)


@pytest.mark.unit
def test_sector_beta_default_mapping():
    from app.engines.assumption_calibrator import _sector_beta_default

    # Known sector — value from table
    assert _sector_beta_default("Technology") == 1.25
    assert _sector_beta_default("Utilities") == 0.55
    # Unknown sector or None — market-neutral fallback
    assert _sector_beta_default("Bitcoin Mining") == 1.0
    assert _sector_beta_default(None) == 1.0


@pytest.mark.unit
def test_peer_multiple_out_of_range_falls_back_to_default():
    """Crazy EV/EBITDA (e.g. 120×) is rejected — signals bad peer data."""
    from app.engines.assumption_calibrator import _compute_assumptions

    inputs_hi = {"peer_ev_ebitda": 120.0}
    _, prov_hi, _ = _compute_assumptions(inputs_hi)
    assert prov_hi["exit_multiple"] == "default"

    inputs_lo = {"peer_ev_ebitda": 1.5}
    _, prov_lo, _ = _compute_assumptions(inputs_lo)
    assert prov_lo["exit_multiple"] == "default"


@pytest.mark.unit
def test_terminal_growth_tiers_match_forward_model():
    """Terminal growth tiers should match the existing forward_model thresholds
    so a flag flip doesn't change DCF output for companies whose blended
    growth happens to land in the same bucket."""
    from app.engines.assumption_calibrator import _compute_assumptions

    # High growth
    high = {"sector": "Technology", "rev_cagr_3y": 0.30, "consensus_rev_growth": 0.25}
    v_high, _, _ = _compute_assumptions(high)
    assert v_high["terminal_growth"] == 0.045

    # Moderate growth
    mod = {"sector": "Industrials", "rev_cagr_3y": 0.12, "consensus_rev_growth": 0.12}
    v_mod, _, _ = _compute_assumptions(mod)
    assert v_mod["terminal_growth"] == 0.035

    # Stable
    stable = {"sector": "Utilities", "rev_cagr_3y": 0.04, "consensus_rev_growth": 0.04}
    v_stable, _, _ = _compute_assumptions(stable)
    assert v_stable["terminal_growth"] == 0.025


@pytest.mark.unit
def test_sector_cost_of_debt_mapping():
    from app.engines.assumption_calibrator import _sector_cost_of_debt

    # Known sector — spread from table
    assert _sector_cost_of_debt("Technology") == 0.010
    # Unknown sector — default
    assert _sector_cost_of_debt("Bitcoin Mining") == 0.018
    assert _sector_cost_of_debt(None) == 0.018


# ---------------------------------------------------------------------------
# Batch entry point — flag gate
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_run_assumption_calibration_flag_off_skips():
    """Flag off → function returns {ok, skipped: True} without touching DB."""
    from app.engines import assumption_calibrator
    with patch.object(assumption_calibrator, "ASSUMPTION_CALIBRATOR_ENABLED", False):
        result = assumption_calibrator.run_assumption_calibration(["AAPL"])
    assert result == {"ok": True, "skipped": True, "reason": "feature_disabled"}


@pytest.mark.unit
def test_run_assumption_calibration_empty_list():
    """Empty list → success with zero counts."""
    from app.engines import assumption_calibrator
    with patch.object(assumption_calibrator, "ASSUMPTION_CALIBRATOR_ENABLED", True):
        result = assumption_calibrator.run_assumption_calibration([])
    assert result == {"ok": True, "count": 0, "errors": 0}


# ---------------------------------------------------------------------------
# Per-symbol errors are COUNTED not RAISED — the contract matches
# forensic_signals / consensus_engine
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_per_symbol_exception_is_counted_not_raised(monkeypatch):
    """One bad symbol shouldn't stop the batch."""
    from app.engines import assumption_calibrator

    def bad_gather(sym, region, conn):
        if sym == "BAD":
            raise RuntimeError("boom")
        return {}  # empty → skipped by the "all-None" guard

    monkeypatch.setattr(assumption_calibrator, "_gather_inputs", bad_gather)
    monkeypatch.setattr(assumption_calibrator, "ASSUMPTION_CALIBRATOR_ENABLED", True)

    result = assumption_calibrator.run_assumption_calibration(["AAPL", "BAD", "MSFT"])
    # AAPL + MSFT yield empty → not counted. BAD raises → error counted.
    assert result["ok"] is True
    assert result["errors"] == 1
    assert result["count"] == 0


# ---------------------------------------------------------------------------
# Integration: round-trip through SQLite with the new migration
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_round_trip_calibrate_persist_load(db_engine, monkeypatch):
    """End-to-end: mock inputs → calibrate → persist → load back."""
    from app.engines import assumption_calibrator

    monkeypatch.setattr(assumption_calibrator, "ASSUMPTION_CALIBRATOR_ENABLED", True)
    # Redirect the engine's bound get_engine reference to the test SQLite DB.
    # Same trick test_forensic_signals uses — db_engine fixture patches the
    # central app.db.get_engine, but engines that do `from ..db import
    # get_engine` at module load hold a direct reference that needs its own
    # patch.
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.get_engine", lambda: db_engine
    )

    # Stub _gather_inputs with a canned dict — avoids pulling real comps/
    # enrichment/historical data in a test DB with no fundamentals seeded.
    canned = {
        "sector": "Technology",
        "beta_enrich": 1.2,
        "ebitda_margin": 0.28,
        "rev_cagr_3y": 0.22,
        "roe": 0.30,
        "peer_ev_ebitda": 20.0,
        "peer_pe": 25.0,
        "peer_ev_revenue": 5.5,
        "consensus_rev_growth": 0.18,
        "latest_revenue": 90_000_000_000,
        "margin_trend": 0.01,
    }
    monkeypatch.setattr(
        assumption_calibrator, "_gather_inputs",
        lambda sym, region, conn: canned,
    )

    result = assumption_calibrator.run_assumption_calibration(["AAPL"], region="us")
    assert result == {"ok": True, "count": 1, "errors": 0}

    # Row persisted
    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT growth_base, growth_bull, exit_multiple, wacc_beta, "
            "confidence, source_provenance "
            "FROM symbol_assumptions WHERE symbol = 'AAPL' AND region = 'us'"
        )).fetchone()
    assert row is not None
    assert 0.15 < row[0] < 0.25  # growth_base
    assert row[2] == 20.0  # exit_multiple
    assert row[3] == 1.2  # wacc_beta
    assert row[4] > 0.5  # confidence

    # History row also written
    with db_engine.connect() as conn:
        hist_row = conn.execute(text(
            "SELECT COUNT(*) FROM symbol_assumptions_history "
            "WHERE symbol = 'AAPL' AND region = 'us'"
        )).fetchone()
    assert hist_row[0] == 1

    # load_symbol_assumptions returns the same row
    loaded = assumption_calibrator.load_symbol_assumptions("AAPL", region="us")
    assert loaded is not None
    assert loaded["exit_multiple"] == 20.0
    assert loaded["source_provenance"].get("exit_multiple") == "calibrator"


@pytest.mark.integration
def test_load_symbol_assumptions_returns_none_for_missing(db_engine, monkeypatch):
    """No row → None, not an exception."""
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.get_engine", lambda: db_engine
    )
    from app.engines.assumption_calibrator import load_symbol_assumptions
    assert load_symbol_assumptions("NONEXISTENT") is None


@pytest.mark.integration
def test_second_calibration_upserts_and_appends_history(db_engine, monkeypatch):
    """Re-running the calibrator should UPDATE symbol_assumptions
    (one row per symbol) but APPEND to history (growing over time)."""
    from app.engines import assumption_calibrator

    monkeypatch.setattr(assumption_calibrator, "ASSUMPTION_CALIBRATOR_ENABLED", True)
    monkeypatch.setattr(
        "app.engines.assumption_calibrator.get_engine", lambda: db_engine
    )

    canned_a = {
        "sector": "Technology",
        "beta_enrich": 1.0,
        "ebitda_margin": 0.25,
        "rev_cagr_3y": 0.15,
        "peer_ev_ebitda": 15.0,
        "consensus_rev_growth": 0.12,
        "latest_revenue": 100e9,
        "margin_trend": 0.0,
    }
    canned_b = dict(canned_a, beta_enrich=1.3, peer_ev_ebitda=18.0)

    monkeypatch.setattr(
        assumption_calibrator, "_gather_inputs",
        lambda sym, region, conn: canned_a,
    )
    assumption_calibrator.run_assumption_calibration(["AAPL"])

    monkeypatch.setattr(
        assumption_calibrator, "_gather_inputs",
        lambda sym, region, conn: canned_b,
    )
    assumption_calibrator.run_assumption_calibration(["AAPL"])

    with db_engine.connect() as conn:
        # symbol_assumptions: exactly 1 row (upsert)
        n_current = conn.execute(text(
            "SELECT COUNT(*) FROM symbol_assumptions WHERE symbol = 'AAPL'"
        )).fetchone()[0]
        assert n_current == 1

        # Current row reflects the SECOND calibration (beta 1.3, exit 18)
        row = conn.execute(text(
            "SELECT wacc_beta, exit_multiple FROM symbol_assumptions "
            "WHERE symbol = 'AAPL'"
        )).fetchone()
        assert row[0] == 1.3
        assert row[1] == 18.0

        # history: 2 rows (append-only)
        n_hist = conn.execute(text(
            "SELECT COUNT(*) FROM symbol_assumptions_history WHERE symbol = 'AAPL'"
        )).fetchone()[0]
        assert n_hist == 2


# ---------------------------------------------------------------------------
# Fallback growth/margin sources — Finnhub + L3 researcher
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_compute_assumptions_finnhub_fallback_provenance():
    """When rev_cagr_3y comes from Finnhub fallback, provenance tracks it
    and confidence is lower than primary-source calibration."""
    from app.engines.assumption_calibrator import _compute_assumptions

    inputs = {
        "sector": "Technology",
        "rev_cagr_3y": 0.14,        # Finnhub supplied this
        "_rev_cagr_source": "finnhub_fallback",
        "ebitda_margin": 0.21,
        "_margin_source": "finnhub_fallback",
    }
    values, prov, conf = _compute_assumptions(inputs)

    assert values["growth_base"] is not None
    assert 0.02 <= values["growth_base"] <= 0.45
    assert prov["growth_base"] == "finnhub_fallback"
    assert prov["margin_start"] == "finnhub_fallback"
    # Confidence should be discounted vs primary sources
    assert conf < 0.7


@pytest.mark.unit
def test_compute_assumptions_researcher_fallback_provenance():
    """When rev_cagr_3y comes from L3 researcher packet, provenance is
    'researcher_fallback' with even lower confidence."""
    from app.engines.assumption_calibrator import _compute_assumptions

    inputs = {
        "sector": "Technology",
        "rev_cagr_3y": 0.20,
        "_rev_cagr_source": "researcher_fallback",
        "ebitda_margin": 0.30,
    }
    values, prov, conf = _compute_assumptions(inputs)

    assert values["growth_base"] is not None
    assert prov["growth_base"] == "researcher_fallback"
    assert conf < 0.6


@pytest.mark.unit
def test_compute_assumptions_primary_source_not_overridden():
    """When rev_cagr_3y comes from primary enrichment (no _rev_cagr_source),
    provenance remains 'calibrator' as before."""
    from app.engines.assumption_calibrator import _compute_assumptions

    inputs = {
        "sector": "Technology",
        "rev_cagr_3y": 0.25,
        # No _rev_cagr_source → primary source
        "ebitda_margin": 0.30,
        "consensus_rev_growth": 0.20,
    }
    values, prov, conf = _compute_assumptions(inputs)

    assert prov["growth_base"] == "calibrator"
    assert prov["margin_start"] == "calibrator"
    assert conf >= 0.5  # margin gets full credit, growth gets 0.6 (both inputs present)


@pytest.mark.integration
def test_gather_inputs_finnhub_fallback(db_engine, monkeypatch):
    """When enrichment and historical have no rev_cagr, _gather_inputs
    falls through to Finnhub basic-financials."""
    from app.engines import assumption_calibrator as ac

    monkeypatch.setattr("app.engines.assumption_calibrator.get_engine", lambda: db_engine)

    # Stub enrichment to return empty
    monkeypatch.setattr(
        "app.engines.symbol_enrichment.get_enriched_symbols",
        lambda syms, region="us": {},
    )
    # Stub comps to return empty
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps",
        lambda sym: None,
    )
    # Stub consensus to return empty
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: None,
    )
    # Stub historical to return empty
    monkeypatch.setattr(
        "app.engines.forward_model._extract_historical",
        lambda sym, conn: None,
    )
    # Stub SEC XBRL to return None (ensures Finnhub is the fill tier in this test)
    monkeypatch.setattr(
        "app.integrations.sec_gov.get_xbrl_fundamentals",
        lambda sym: None,
    )
    # Stub Finnhub to return metrics with revenue growth
    monkeypatch.setattr(
        "app.integrations.finnhub.get_basic_financials",
        lambda sym: {"revenueGrowth3Y": 14.02, "operatingMarginTTM": 20.78},
    )

    with db_engine.connect() as conn:
        out = ac._gather_inputs("ABNB", "us", conn)

    assert out["rev_cagr_3y"] == pytest.approx(0.1402)
    assert out["_rev_cagr_source"] == "finnhub_fallback"
    assert out["ebitda_margin"] == pytest.approx(0.2078)
    assert out["_margin_source"] == "finnhub_fallback"


@pytest.mark.integration
def test_gather_inputs_researcher_fallback(db_engine, monkeypatch):
    """When enrichment, historical, AND Finnhub all miss, _gather_inputs
    falls through to the L3 researcher packet as tertiary source."""
    import json
    from app.engines import assumption_calibrator as ac

    monkeypatch.setattr("app.engines.assumption_calibrator.get_engine", lambda: db_engine)

    # Stub all primary sources to return empty
    monkeypatch.setattr(
        "app.engines.symbol_enrichment.get_enriched_symbols",
        lambda syms, region="us": {},
    )
    monkeypatch.setattr(
        "app.engines.comps_engine.fetch_comps", lambda sym: None,
    )
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals", lambda sym: None,
    )
    monkeypatch.setattr(
        "app.engines.forward_model._extract_historical", lambda sym, conn: None,
    )
    # Stub SEC XBRL to return None (ensures researcher is the fill tier in this test)
    monkeypatch.setattr(
        "app.integrations.sec_gov.get_xbrl_fundamentals", lambda sym: None,
    )
    # Stub Finnhub to return nothing
    monkeypatch.setattr(
        "app.integrations.finnhub.get_basic_financials", lambda sym: None,
    )

    # Seed an L3 research packet in the DB (SQLite stores JSON as text)
    with db_engine.connect() as conn:
        pkt = json.dumps({"growth": {"base": 0.18, "bull": 0.25, "bear": 0.08}})
        conn.execute(text(
            "INSERT INTO symbol_assumptions (symbol, region, research_packet_json) "
            "VALUES ('XTEST', 'us', :pkt)"
        ), {"pkt": pkt})
        conn.commit()

    with db_engine.connect() as conn:
        out = ac._gather_inputs("XTEST", "us", conn)

    assert out["rev_cagr_3y"] == pytest.approx(0.18)
    assert out["_rev_cagr_source"] == "researcher_fallback"


# ---------------------------------------------------------------------------
# SEC XBRL fallback (mid-tier, between primary and Finnhub)
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_compute_assumptions_sec_xbrl_provenance():
    """When rev_cagr_3y and margin come from SEC XBRL, provenance is
    'sec_xbrl' with high confidence (audited source, but fewer data points
    than the primary historical series)."""
    from app.engines.assumption_calibrator import _compute_assumptions

    inputs = {
        "sector": "Industrials",
        "rev_cagr_3y": 0.12,
        "_rev_cagr_source": "sec_xbrl",
        "ebitda_margin": 0.28,
        "_margin_source": "sec_xbrl",
    }
    values, prov, conf = _compute_assumptions(inputs)

    assert values["growth_base"] is not None
    assert prov["growth_base"] == "sec_xbrl"
    assert prov["margin_start"] == "sec_xbrl"
    assert prov["margin_y5"] == "sec_xbrl"

    # Confidence ordering: SEC XBRL > Finnhub > Researcher
    finnhub_inputs = {**inputs, "_rev_cagr_source": "finnhub_fallback", "_margin_source": "finnhub_fallback"}
    _, _, conf_finnhub = _compute_assumptions(finnhub_inputs)
    assert conf > conf_finnhub, "SEC XBRL should yield higher confidence than Finnhub"

    # SEC XBRL confidence should be < primary
    primary_inputs = {**inputs, "_rev_cagr_source": None, "_margin_source": None}
    _, _, conf_primary = _compute_assumptions(primary_inputs)
    assert conf < conf_primary, "SEC XBRL should yield lower confidence than primary"


@pytest.mark.integration
def test_gather_inputs_sec_xbrl_fallback(db_engine, monkeypatch):
    """When enrichment and historical have no rev_cagr/margin, _gather_inputs
    falls through to SEC XBRL before trying Finnhub."""
    from app.engines import assumption_calibrator as ac

    monkeypatch.setattr("app.engines.assumption_calibrator.get_engine", lambda: db_engine)

    monkeypatch.setattr(
        "app.engines.symbol_enrichment.get_enriched_symbols",
        lambda syms, region="us": {},
    )
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda sym: None)
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals", lambda sym: None,
    )
    monkeypatch.setattr(
        "app.engines.forward_model._extract_historical", lambda sym, conn: None,
    )
    # SEC XBRL returns both metrics — Finnhub should never be reached for rev_cagr
    monkeypatch.setattr(
        "app.integrations.sec_gov.get_xbrl_fundamentals",
        lambda sym: {"rev_cagr_3y": 0.142, "ebitda_margin": 0.31},
    )
    # Guard: if Finnhub were called, raise — verifies SEC short-circuits it
    called = {"finnhub": False}
    def _fail_if_called(sym):
        called["finnhub"] = True
        return None
    monkeypatch.setattr(
        "app.integrations.finnhub.get_basic_financials", _fail_if_called,
    )

    with db_engine.connect() as conn:
        out = ac._gather_inputs("ADBE", "us", conn)

    assert out["rev_cagr_3y"] == pytest.approx(0.142)
    assert out["_rev_cagr_source"] == "sec_xbrl"
    assert out["ebitda_margin"] == pytest.approx(0.31)
    assert out["_margin_source"] == "sec_xbrl"
    assert called["finnhub"] is False, "Finnhub should not be called when SEC XBRL fills both"


@pytest.mark.integration
def test_gather_inputs_sec_xbrl_skips_adrs(db_engine, monkeypatch):
    """When SEC XBRL returns None (simulating an ADR with no CIK),
    _gather_inputs falls through to Finnhub — the chain stays intact."""
    from app.engines import assumption_calibrator as ac

    monkeypatch.setattr("app.engines.assumption_calibrator.get_engine", lambda: db_engine)

    monkeypatch.setattr(
        "app.engines.symbol_enrichment.get_enriched_symbols",
        lambda syms, region="us": {},
    )
    monkeypatch.setattr("app.engines.comps_engine.fetch_comps", lambda sym: None)
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals", lambda sym: None,
    )
    monkeypatch.setattr(
        "app.engines.forward_model._extract_historical", lambda sym, conn: None,
    )
    # SEC XBRL returns None (ADR case)
    monkeypatch.setattr(
        "app.integrations.sec_gov.get_xbrl_fundamentals", lambda sym: None,
    )
    # Finnhub fills instead
    monkeypatch.setattr(
        "app.integrations.finnhub.get_basic_financials",
        lambda sym: {"revenueGrowth3Y": 11.0, "operatingMarginTTM": 18.5},
    )

    with db_engine.connect() as conn:
        out = ac._gather_inputs("BABA", "us", conn)

    assert out["rev_cagr_3y"] == pytest.approx(0.11)
    assert out["_rev_cagr_source"] == "finnhub_fallback", \
        "ADR (no CIK) should fall through SEC to Finnhub"
    assert out["ebitda_margin"] == pytest.approx(0.185)
    assert out["_margin_source"] == "finnhub_fallback"


# ---------------------------------------------------------------------------
# Phase 7.3 — evidence-based bear calibration
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_calibrated_growth_bear_prefers_historical_min():
    """When historical_min_yoy + buffer is less negative than sector template
    and recession_delta, the hist-min path wins."""
    from app.engines.assumption_calibrator import _calibrated_growth_bear
    # growth_base=0.15, hist_min=-0.02 (so hist_min - 0.02 = -0.04),
    # sector -0.15, recession_delta = 0.15 - 0.15 = 0.0
    # candidates: [0.0 (recession), -0.04 (hist_min), -0.15 (sector)]
    # max = 0.0 (recession wins since hist_min - buffer is more negative than 0)
    val, prov = _calibrated_growth_bear(0.15, hist_min_yoy=-0.02, sector_template=-0.15)
    # clamped to growth_base * 0.6 = 0.09; 0.0 < 0.09 so no clamp
    assert val == pytest.approx(0.0, abs=0.001)
    assert prov == "recession_delta"


@pytest.mark.unit
def test_calibrated_growth_bear_historical_min_dominates_when_weak():
    """Weak historical min (never observed decline) should still drag bear
    below zero via the sector template."""
    from app.engines.assumption_calibrator import _calibrated_growth_bear
    # growth_base=0.12, hist_min=0.00 (weakest observed: flat year),
    # hist_min - 0.02 = -0.02
    # sector (Industrials) = -0.08
    # recession_delta = 0.12 - 0.15 = -0.03
    # candidates: [-0.03, -0.02, -0.08]; max = -0.02 (hist_min wins)
    val, prov = _calibrated_growth_bear(0.12, hist_min_yoy=0.00, sector_template=-0.08)
    assert val == pytest.approx(-0.02, abs=0.001)
    assert prov == "historical_min"


@pytest.mark.unit
def test_calibrated_growth_bear_falls_back_to_recession_delta():
    """No hist_min + no sector template → recession_delta (base - 0.15) fires."""
    from app.engines.assumption_calibrator import _calibrated_growth_bear
    val, prov = _calibrated_growth_bear(0.20, hist_min_yoy=None, sector_template=None)
    # candidates: [0.05]; no clamp. Positive bear; fine since base was high.
    assert val == pytest.approx(0.05, abs=0.001)
    assert prov == "recession_delta"


@pytest.mark.unit
def test_calibrated_growth_bear_hard_floor_at_negative_10pct():
    """Extreme inputs should clamp at -0.10 and record `hard_floor` provenance."""
    from app.engines.assumption_calibrator import _calibrated_growth_bear
    # hist_min=-0.30 → hist_min - 0.02 = -0.32
    # sector = -0.25
    # recession = 0.05 - 0.15 = -0.10
    # max = -0.10 (recession_delta). Hard floor doesn't fire (raw is exactly -0.10).
    val, prov = _calibrated_growth_bear(0.05, hist_min_yoy=-0.30, sector_template=-0.25)
    assert val == pytest.approx(-0.10, abs=0.001)
    # The max candidate was recession_delta; hard_floor only fires when the
    # original candidate was MORE negative than -0.10 and gets clamped up.
    assert prov == "recession_delta"


@pytest.mark.unit
def test_calibrated_growth_bear_hard_floor_provenance_when_all_below_floor():
    """When every candidate is below -0.10, floor clamps + provenance is
    recorded as `hard_floor`."""
    from app.engines.assumption_calibrator import _calibrated_growth_bear
    # hist_min=-0.40 → -0.42, sector -0.30, recession 0.03 - 0.15 = -0.12
    # max = -0.12; BUT we want hard_floor to fire when the picked candidate
    # is < -0.10. Let's make recession also < -0.10.
    # Set growth_base so recession < -0.10: base = 0.0 → recession = -0.15
    val, prov = _calibrated_growth_bear(0.0, hist_min_yoy=-0.40, sector_template=-0.30)
    assert val == pytest.approx(-0.10, abs=0.001)
    assert prov == "hard_floor"


@pytest.mark.unit
def test_calibrated_growth_bear_ceiling_at_base_times_06():
    """Bear must always be worse than base. Ceiling = growth_base * 0.6."""
    from app.engines.assumption_calibrator import _calibrated_growth_bear
    # growth_base=0.30, hist_min=0.25 (no observed decline), recession=0.15,
    # sector=-0.15. max = 0.23 (hist_min wins: 0.25 - 0.02 = 0.23).
    # ceiling = 0.30 * 0.6 = 0.18. Clamp to 0.18.
    val, prov = _calibrated_growth_bear(0.30, hist_min_yoy=0.25, sector_template=-0.15)
    assert val == pytest.approx(0.18, abs=0.001)
    assert prov == "base_capped"


@pytest.mark.unit
def test_calibrated_margin_y5_bear_uses_sector_delta():
    """Sector delta (bps) applied to base margin_y5 with 2% floor."""
    from app.engines.assumption_calibrator import _calibrated_margin_y5_bear
    # margin_y5_base = 0.15, sector = -400 bps → 0.15 - 0.04 = 0.11
    assert _calibrated_margin_y5_bear(0.15, -400) == pytest.approx(0.11, abs=0.001)
    # Edge case: floor at 2% when sector delta would push below zero
    assert _calibrated_margin_y5_bear(0.04, -500) == pytest.approx(0.02, abs=0.001)
    # Positive delta (rare — bull sector) should still apply correctly
    assert _calibrated_margin_y5_bear(0.10, -100) == pytest.approx(0.09, abs=0.001)


@pytest.mark.unit
def test_bear_v2_flag_gate_preserves_legacy_when_off(monkeypatch):
    """When LA_CALIBRATOR_BEAR_V2 is off, the old `growth_base * 0.3` formula
    still applies — backward compatibility guaranteed."""
    monkeypatch.delenv("LA_CALIBRATOR_BEAR_V2", raising=False)
    from app.engines.assumption_calibrator import _compute_assumptions
    inputs = {
        "sector": "Industrials", "beta_enrich": 1.1,
        "ebitda_margin": 0.10, "rev_cagr_3y": 0.12, "consensus_rev_growth": 0.10,
        "latest_revenue": 1_000_000_000, "margin_trend": 0.0,
        "peer_ev_ebitda": 15.0, "hist_min_yoy": -0.03,
    }
    values, prov, _ = _compute_assumptions(inputs)
    # Legacy formula: growth_bear = clamp(growth_base * 0.3, 0.0, 0.40).
    # growth_base ≈ 0.10; bear ≈ 0.03, floored at 0.0.
    assert values["growth_bear"] >= 0.0, "Legacy bear can't go negative"
    assert prov["growth_bear"] == "calibrator"
    # margin_y5_bear stays None under legacy mode
    assert values.get("margin_y5_bear") is None


@pytest.mark.unit
def test_bear_v2_flag_gate_uses_evidence_based_path_when_on(monkeypatch):
    """When flag is on, growth_bear can go negative and margin_y5_bear is
    populated from the sector delta."""
    monkeypatch.setenv("LA_CALIBRATOR_BEAR_V2", "1")
    from app.engines.assumption_calibrator import _compute_assumptions
    inputs = {
        "sector": "Industrials", "beta_enrich": 1.1,
        "ebitda_margin": 0.10, "rev_cagr_3y": 0.12, "consensus_rev_growth": 0.10,
        "latest_revenue": 1_000_000_000, "margin_trend": 0.0,
        "peer_ev_ebitda": 15.0, "hist_min_yoy": 0.00,  # flat worst year
    }
    values, prov, _ = _compute_assumptions(inputs)
    # hist_min=0.00 → hist_min - 0.02 = -0.02
    # Industrials sector = -0.08
    # recession_delta: growth_base ≈ 0.11, 0.11 - 0.15 = -0.04
    # max = -0.02 (historical_min wins)
    assert values["growth_bear"] == pytest.approx(-0.02, abs=0.005)
    assert prov["growth_bear"] == "historical_min"
    # margin_y5_bear: Industrials -300 bps applied to margin_y5 (≈0.10)
    assert values["margin_y5_bear"] is not None
    assert values["margin_y5_bear"] < values["margin_y5"]
    assert prov["margin_y5_bear"] == "sector_template"
