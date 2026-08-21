# tests/test_macro_cycle_state.py
"""Dalio-engine Phase 1: cycle state engine unit tests (synthetic fixtures)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import macro_cycle_state as mcs


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    eng = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    run_migrations(engine=eng)
    monkeypatch.setattr(mcs, "get_engine", lambda: eng)
    monkeypatch.setattr(mcs, "_utc_today", lambda: date(2026, 8, 5))
    return eng


def _seed(conn, region, source, sid, dated, pub_offset_days=0):
    rows = [
        {
            "r": region,
            "s": source,
            "sid": sid,
            "d": d,
            "v": v,
            "pub": (date.fromisoformat(d) + timedelta(days=pub_offset_days)).isoformat(),
        }
        for d, v in dated
    ]
    conn.execute(
        text(
            "INSERT INTO macro_country_series (region, source, series_id, date, value, published_at) "
            "VALUES (:r, :s, :sid, :d, :v, :pub)"
        ),
        rows,
    )


def _seal_inputs(conn, regions, groups=("bis", "country_indicators", "fiscal", "imf_cofer")):
    from app.engines.macro_sources.bis_client import _write_ingest_seal
    from app.engines.macro_sources.country_indicators import COUNTRY_MIRRORS
    from app.engines.macro_sources.fiscal_client import FISCAL_GROUP_SOURCES, FISCAL_MIRROR_SERIES

    indicator_pairs = {(region, series_id) for _, region, series_id, _, _ in COUNTRY_MIRRORS}
    rows = conn.execute(
        text(
            "SELECT region, source, series_id, date, value, published_at, source_ref "
            "FROM macro_country_series ORDER BY region, source, series_id, date"
        )
    ).mappings().all()
    if "bis" in groups:
        bis_rows = [dict(row) for row in rows if row["source"] == "bis" and row["region"] in regions]
        _write_ingest_seal(conn, "bis", covered_regions=list(regions), rows=bis_rows, asof_date=ASOF)
    if "country_indicators" in groups:
        country_rows = [
            dict(row) for row in rows
            if row["source"] == "fred" and (row["region"], row["series_id"]) in indicator_pairs
        ]
        _write_ingest_seal(
            conn, "country_indicators", covered_regions=list(regions), rows=country_rows, asof_date=ASOF
        )
    if "fiscal" in groups:
        fiscal_rows = [
            dict(row) for row in rows
            if row["region"] in regions
            and (
                row["source"] in FISCAL_GROUP_SOURCES
                or (row["source"] == "fred" and row["series_id"] in FISCAL_MIRROR_SERIES)
            )
        ]
        _write_ingest_seal(conn, "fiscal", covered_regions=list(regions), rows=fiscal_rows, asof_date=ASOF)
    if "imf_cofer" in groups:
        cofer_rows = [dict(row) for row in rows if row["source"] == "imf_cofer"]
        _write_ingest_seal(conn, "imf_cofer", covered_regions=["world"], rows=cofer_rows, asof_date=ASOF)


def _monthly(end: str, n: int, fn) -> list[tuple[str, float]]:
    """n monthly points ending at `end` (a YYYY-MM-01 date); fn(i) with i=0 oldest."""
    y, m = int(end[:4]), int(end[5:7])
    out = []
    for i in range(n - 1, -1, -1):
        yy, mm = y, m - i
        while mm <= 0:
            yy, mm = yy - 1, mm + 12
        out.append((f"{yy:04d}-{mm:02d}-01", float(fn(n - 1 - i))))
    return out


def _quarterly(end: str, n: int, fn) -> list[tuple[str, float]]:
    y, m = int(end[:4]), int(end[5:7])
    out = []
    for i in range(n - 1, -1, -1):
        yy, mm = y, m - 3 * i
        while mm <= 0:
            yy, mm = yy - 1, mm + 12
        out.append((f"{yy:04d}-{mm:02d}-01", float(fn(n - 1 - i))))
    return out


# --------------------------------------------------------------------------- #
# hamilton_gap                                                                #
# --------------------------------------------------------------------------- #
def test_hamilton_gap_detects_end_bump():
    series = _quarterly("2025-10-01", 60, lambda i: 100.0 + i * 1.0)
    base = mcs.hamilton_gap(series)
    assert base is not None and abs(base["gap"]) < 0.5  # pure trend -> ~no gap

    bumped = series[:-1] + [(series[-1][0], series[-1][1] + 8.0)]
    bump = mcs.hamilton_gap(bumped)
    assert bump is not None and bump["gap"] > 5.0  # bump shows as positive gap
    assert bump["gap_pctile"] is not None and bump["gap_pctile"] > 95


def test_hamilton_gap_short_series_none():
    assert mcs.hamilton_gap(_quarterly("2025-10-01", 20, lambda i: 100 + i)) is None


def test_calendar_month_offsets_and_ttm_cadence_are_exact():
    series = [
        ("2025-12-31", 1.0),
        ("2026-01-31", 2.0),
        ("2026-02-28", 3.0),
        ("2026-03-31", 4.0),
    ]
    assert mcs._value_asof_offset(series, 1) == 3.0
    assert mcs._value_asof_offset(series, 3) == 1.0
    assert mcs._value_asof_offset(series[:-2] + series[-1:], 1) is None
    assert len(mcs._trailing_complete_months(series, 4)) == 4
    assert mcs._trailing_complete_months(series[:-2] + series[-1:], 4) == []
    shared = mcs._shared_trailing_complete_months(
        {"a": series, "b": [(d, v) for d, v in series if not d.startswith("2026-02")]},
        4,
    )
    assert shared == {}


# --------------------------------------------------------------------------- #
# STDC classifier — one crafted vector per phase (region 'gb': slack from     #
# unemployment vs 5y median)                                                  #
# --------------------------------------------------------------------------- #
ASOF = "2026-08-01"


def _seed_stdc(conn, *, cpi_now, cpi_6m_ago, policy_now, policy_6m_ago, unemp_fn, gdp_fn, credit_d1y=1.0):
    _seed(conn, "gb", "bis", "cpi_yoy", _monthly("2026-07-01", 72, lambda i: cpi_6m_ago if i < 66 else cpi_now))
    _seed(conn, "gb", "bis", "policy_rate", _monthly("2026-07-01", 72, lambda i: policy_6m_ago if i < 66 else policy_now))
    _seed(conn, "gb", "fred", "rate_10y", _monthly("2026-07-01", 72, lambda i: 4.0))
    _seed(conn, "gb", "fred", "unemployment", _monthly("2026-07-01", 72, unemp_fn))
    _seed(conn, "gb", "fred", "gdp_real", _quarterly("2026-04-01", 24, gdp_fn))
    _seed(conn, "gb", "bis", "tc_private_pgdp", _quarterly("2026-04-01", 24, lambda i: 140.0 + credit_d1y * i / 4.0))


def test_stdc_tightening(db_engine):
    with db_engine.connect() as conn:
        _seed_stdc(conn, cpi_now=5.0, cpi_6m_ago=4.0, policy_now=4.5, policy_6m_ago=3.0,
                   unemp_fn=lambda i: 5.0, gdp_fn=lambda i: 100.0 * (1.02 ** (i / 4.0)))
        conn.commit()
        out = mcs.compute_stdc(conn, "gb", ASOF)
    assert out["signals"]["tightening"] is True
    assert out["signals"]["inflation_hot"] is True
    assert out["phase"] == "tightening"


def test_stdc_recession_easing(db_engine):
    with db_engine.connect() as conn:
        _seed_stdc(conn, cpi_now=1.0, cpi_6m_ago=2.0, policy_now=1.0, policy_6m_ago=3.0,
                   unemp_fn=lambda i: 5.0 + (0.1 * max(0, i - 60)),   # rising into the end
                   gdp_fn=lambda i: 100.0 - (0.5 * max(0, i - 18)))   # contracting
        conn.commit()
        out = mcs.compute_stdc(conn, "gb", ASOF)
    assert out["signals"]["activity_contracting"] is True
    assert out["signals"]["easing"] is True
    assert out["phase"] == "recession_easing"


def test_stdc_recession_tight_fed(db_engine):
    with db_engine.connect() as conn:
        _seed_stdc(conn, cpi_now=3.0, cpi_6m_ago=3.0, policy_now=5.0, policy_6m_ago=5.0,
                   unemp_fn=lambda i: 5.0 + (0.15 * max(0, i - 60)),
                   gdp_fn=lambda i: 100.0 - (0.5 * max(0, i - 18)))
        conn.commit()
        out = mcs.compute_stdc(conn, "gb", ASOF)
    assert out["phase"] == "recession_tight"


def test_stdc_late_cycle(db_engine):
    with db_engine.connect() as conn:
        _seed_stdc(conn, cpi_now=3.2, cpi_6m_ago=2.4, policy_now=4.0, policy_6m_ago=4.0,
                   unemp_fn=lambda i: 6.0 if i < 60 else 3.5,          # well below 5y median
                   gdp_fn=lambda i: 100.0 * (1.025 ** (i / 4.0)))
        conn.commit()
        out = mcs.compute_stdc(conn, "gb", ASOF)
    assert out["signals"]["slack"] == "low"
    assert out["phase"] == "late_cycle"


def test_stdc_early_cycle(db_engine):
    # Recession is past: unemployment spiked to ~8 then FALLS (high slack,
    # improving); policy cut hard; inflation cold; growth resumed.
    def unemp(i):
        if i < 54:
            return 5.0
        if i < 62:
            return 5.0 + 0.36 * (i - 54)   # spike into ~7.9
        return 7.9 - 0.1 * (i - 62)        # falling off the peak -> 7.0 at i=71

    with db_engine.connect() as conn:
        _seed_stdc(conn, cpi_now=1.2, cpi_6m_ago=1.4, policy_now=0.5, policy_6m_ago=1.5,
                   unemp_fn=unemp,
                   gdp_fn=lambda i: 100.0 * (1.015 ** (i / 4.0)) * (1.01 if i > 20 else 1.0))
        conn.commit()
        out = mcs.compute_stdc(conn, "gb", ASOF)
    assert out["signals"]["slack"] == "high"
    assert out["signals"]["unemp_delta_6m"] < 0
    assert out["phase"] == "early_cycle"


# --------------------------------------------------------------------------- #
# MP ladder                                                                   #
# --------------------------------------------------------------------------- #
def _seed_mp_us(conn, *, policy, bs_yoy_pct, deficit_mo_usd_mn, soma_delta, debt_delta):
    _seed(conn, "us", "bis", "policy_rate", _monthly("2026-07-01", 36, lambda i: policy))
    _seed(conn, "us", "fred", "cb_balance_sheet_usd_mn",
          _monthly("2026-07-01", 36, lambda i: 7e6 * ((1 + bs_yoy_pct / 100.0) ** (i / 12.0))))
    _seed(conn, "us", "fred", "mts_deficit_usd_mn", _monthly("2026-07-01", 36, lambda i: deficit_mo_usd_mn))
    _seed(conn, "us", "fred", "gdp_nominal", _quarterly("2026-04-01", 12, lambda i: 25000.0))
    _seed(conn, "us", "nyfed", "soma_total_usd", _monthly("2026-07-01", 36, lambda i: 4e12 + soma_delta * i / 36.0 * 3))
    _seed(conn, "us", "fiscaldata", "debt_outstanding_usd", _monthly("2026-07-01", 36, lambda i: 28e12 + debt_delta * i / 36.0 * 3))


def test_mp1_normal_rates(db_engine):
    with db_engine.connect() as conn:
        _seed_mp_us(conn, policy=5.25, bs_yoy_pct=-5, deficit_mo_usd_mn=-100000, soma_delta=0, debt_delta=1.5e12)
        conn.commit()
        out = mcs.compute_mp_regime(conn, "us", ASOF)
    assert out["regime"] == "mp1"
    assert out["mp1_room"] is True


def test_mp2_zirp_qe(db_engine):
    with db_engine.connect() as conn:
        # ZLB + b/s maintained, moderate deficit, low absorption -> MP2 not MP3
        _seed_mp_us(conn, policy=0.25, bs_yoy_pct=5, deficit_mo_usd_mn=-80000, soma_delta=0.2e12, debt_delta=1.4e12)
        conn.commit()
        out = mcs.compute_mp_regime(conn, "us", ASOF)
    assert out["qe_active"] is True
    assert out["regime"] == "mp2"


def test_mp3_monetized_deficit(db_engine):
    with db_engine.connect() as conn:
        # ZLB + QE + deficit ~14% GDP + CB absorbing ~60% of new debt -> MP3
        _seed_mp_us(conn, policy=0.25, bs_yoy_pct=40, deficit_mo_usd_mn=-300000, soma_delta=2.4e12, debt_delta=4.0e12)
        conn.commit()
        out = mcs.compute_mp_regime(conn, "us", ASOF)
    assert out["deficit_gdp_ttm_pct"] > 8.0
    assert out["cb_absorption_of_new_debt_pct"] > 35.0
    assert out["regime"] == "mp3"


# --------------------------------------------------------------------------- #
# Fiscal identity + Dalio ratios                                              #
# --------------------------------------------------------------------------- #
def test_fiscal_ratios_us(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, "us", "fred", "mts_receipts_usd_mn", _monthly("2026-07-01", 24, lambda i: 425000.0))
        _seed(conn, "us", "fred", "mts_deficit_usd_mn", _monthly("2026-07-01", 24, lambda i: -160000.0))
        _seed(conn, "us", "fiscaldata", "interest_expense_usd", _monthly("2026-07-01", 24, lambda i: 85e9))
        _seed(conn, "us", "fiscaldata", "debt_outstanding_usd", _monthly("2026-07-01", 24, lambda i: 35e12 * (1 + 0.06 * i / 24)))
        _seed(conn, "us", "fred", "gdp_nominal", _quarterly("2026-04-01", 12, lambda i: 29000.0 * (1 + 0.05 * i / 4)))
        conn.commit()
        out = mcs.compute_fiscal(conn, "us", ASOF)

    assert out["revenue_ttm_usd_bn"] == pytest.approx(5100, rel=0.01)
    assert out["interest_ttm_usd_bn"] == pytest.approx(1020, rel=0.01)
    assert out["interest_over_revenue_pct"] == pytest.approx(20.0, abs=0.5)
    assert out["debt_over_revenue_x"] == pytest.approx(7.3, abs=0.3)
    # deficit TTM 1,920bn / GDP 32,987bn ≈ 5.8%
    assert out["deficit_gdp_pct"] == pytest.approx(5.8, abs=0.4)
    assert out["deficit_vs_3pct_solution"] > 2.0
    dd = out["debt_dynamics"]
    # primary = (deficit - interest)/GDP = (1920-1020)/32987 ≈ 2.7pp
    assert dd["primary_deficit_pp"] == pytest.approx(2.7, abs=0.3)
    assert dd["delta_d_pp"] == pytest.approx(
        dd["primary_deficit_pp"] + dd["r_minus_g_component_pp"] + dd["stock_flow_residual_pp"], abs=0.05
    )


def test_fiscal_partial_non_us(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, "jp", "bis", "tc_govt_pgdp", _quarterly("2026-01-01", 24, lambda i: 210.0 + i * 0.25))
        _seed(conn, "jp", "fred", "rate_10y", _monthly("2026-06-01", 24, lambda i: 1.5))
        _seed(conn, "jp", "fred", "gdp_nominal", _quarterly("2026-01-01", 12, lambda i: 560000.0 * (1 + 0.03 * i / 4)))
        conn.commit()
        out = mcs.compute_fiscal(conn, "jp", ASOF)
    assert out["debt_gdp_pct"] > 200
    assert out["r_minus_g_pp"] is not None
    assert "partial" in out["coverage"]


# --------------------------------------------------------------------------- #
# External + persistence round-trip + PIT                                     #
# --------------------------------------------------------------------------- #
def test_external_and_roundtrip(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, "us", "bis", "policy_rate", _monthly("2026-07-01", 12, lambda _i: 4.0))
        _seed(conn, "us", "fred", "unemployment", _monthly("2026-07-01", 12, lambda _i: 4.0))
        _seed(conn, "world", "imf_cofer", "cofer_share_usd", _quarterly("2026-01-01", 30, lambda i: 66.0 - i * 0.3))
        _seed(conn, "us", "fred", "foreign_holdings_usd_bn", _quarterly("2026-01-01", 30, lambda i: 7000.0 + i * 30))
        _seed(conn, "us", "fiscaldata", "debt_outstanding_usd", _monthly("2026-07-01", 90, lambda i: 25e12 + i * 0.15e12))
        _seed(conn, "us", "treasurydirect", "auction_dealer_share_notes",
              _monthly("2026-07-01", 20, lambda i: 0.10 if i < 17 else 0.20))
        _seal_inputs(conn, {"us"})
        conn.commit()
        out = mcs.compute_external(conn, "us", ASOF)

    assert out["reserve_share_delta_5y_pp"] < 0          # eroding share
    assert out["auction_demand_weakening"] is True       # dealer take-down jumped

    result = mcs.run_cycle_state(regions=("us",), as_of=ASOF)
    assert result["ok"] is True
    assert mcs.fetch_cycle_state("us") is None
    state = mcs.fetch_cycle_state("us", include_unaccepted=True)
    assert state is not None
    assert state["provenance_json"]["classification"].startswith("state_variable")
    # All four groups are sealed in this test -> the gated modules COMPUTE.
    assert set(state["provenance_json"]["verified_seal_groups"]) == {
        "bis", "country_indicators", "fiscal", "imf_cofer"
    }
    assert state["external_json"]["auction_demand_weakening"] is True
    assert state["mp_regime"] == "mp1"  # policy 4.0, no b/s series -> plain rate policy


def test_gated_modules_withheld_again_on_post_seal_tamper(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, "us", "bis", "policy_rate", _monthly("2026-07-01", 12, lambda _i: 4.0))
        _seed(conn, "us", "fred", "unemployment", _monthly("2026-07-01", 12, lambda _i: 4.0))
        _seed(conn, "world", "imf_cofer", "cofer_share_usd", _quarterly("2026-01-01", 30, lambda i: 60.0))
        _seed(conn, "us", "fiscaldata", "debt_outstanding_usd", _monthly("2026-07-01", 24, lambda i: 30e12))
        _seal_inputs(conn, {"us"})
        conn.commit()
        clean = mcs.compute_cycle_state("us", as_of=ASOF, conn=conn)
        assert "withheld" not in (clean["external_json"] or {})
        # Tamper a FISCAL-group row after sealing: fiscal + external (which
        # depends on the fiscal seal for us) must fall back to withheld, while
        # the run itself (gated on bis+country_indicators) stays valid.
        conn.execute(
            text(
                "UPDATE macro_country_series SET value=1 "
                "WHERE region='us' AND source='fiscaldata' AND series_id='debt_outstanding_usd' "
                "AND date='2026-07-01'"
            )
        )
        conn.commit()
        tampered = mcs.compute_cycle_state("us", as_of=ASOF, conn=conn)
    assert tampered["fiscal_json"]["withheld"] == "source_ingest_manifest_seal_required"
    assert tampered["external_json"]["withheld"] == "source_ingest_manifest_seal_required"
    assert mcs.run_cycle_state(regions=("us",), as_of=ASOF)["ok"] is True


def test_pit_excludes_unpublished(db_engine):
    with db_engine.connect() as conn:
        # published 150 days after obs date: invisible at +30d, visible at +200d
        _seed(conn, "gb", "bis", "tc_private_pgdp", [("2026-01-01", 140.0)], pub_offset_days=150)
        conn.commit()
        assert mcs._country_series(conn, "gb", "tc_private_pgdp", "2026-02-01") == []
        assert len(mcs._country_series(conn, "gb", "tc_private_pgdp", "2026-08-01")) == 1


def test_governed_provider_excludes_overlapping_source_rows(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, "gb", "bis", "cpi_yoy", [("2026-07-01", 2.0)])
        _seed(conn, "gb", "untrusted", "cpi_yoy", [("2026-07-01", 99.0)])
        conn.commit()
        assert mcs._country_series(conn, "gb", "cpi_yoy", ASOF) == [
            ("2026-07-01", 2.0)
        ]


def test_stale_series_is_withheld_from_current_state(db_engine):
    with db_engine.connect() as conn:
        _seed(conn, "gb", "bis", "cpi_yoy", [("2025-01-01", 2.0)])
        conn.commit()
        assert mcs._country_series(conn, "gb", "cpi_yoy", ASOF) == []


def test_empty_database_has_zero_confidence_and_no_phase(db_engine):
    state = mcs.compute_cycle_state("us", as_of=ASOF)
    assert state["confidence"] == 0.0
    assert state["data_completeness"] == 0.0
    assert state["regime_agreement"] is None
    assert state["forecast_calibration"]["status"] == "separate_forward_monitor_not_yet_eligible"
    assert state["provenance_json"]["confidence_semantics"]["confidence"].startswith("deprecated_alias")
    assert state["provenance_json"]["state_quality"]["data_completeness"] == 0.0
    assert len(state["model_content_hash"]) == 64
    assert "macro_sources/expectations_client.py" in state["provenance_json"]["model_dependencies"]
    assert state["stdc_phase"] is None
    assert state["governance_status"] == "research_candidate_unaccepted"
    assert state["provenance_json"]["historical_backtest_authorized"] is False


def test_historical_and_future_anchors_are_rejected(db_engine):
    with pytest.raises(ValueError, match="current anchors only"):
        mcs.compute_cycle_state("us", as_of="2020-01-01")
    with pytest.raises(ValueError, match="current anchors only"):
        mcs.compute_cycle_state("us", as_of="2099-01-01")


def test_persistence_is_content_addressed_and_preserves_reruns(db_engine):
    with db_engine.connect() as conn:
        _seed_stdc(
            conn,
            cpi_now=3.0,
            cpi_6m_ago=2.0,
            policy_now=4.0,
            policy_6m_ago=3.0,
            unemp_fn=lambda _i: 5.0,
            gdp_fn=lambda i: 100.0 + i,
        )
        _seal_inputs(conn, {"gb"})
        conn.commit()
    assert mcs.run_cycle_state(regions=("gb",), as_of=ASOF)["ok"] is True
    with db_engine.connect() as conn:
        conn.execute(
            text(
                "UPDATE macro_country_series SET value=3.5 "
                "WHERE region='gb' AND source='bis' AND series_id='cpi_yoy' "
                "AND date='2026-07-01'"
            )
        )
        conn.execute(text("DELETE FROM macro_ingest_seal"))
        _seal_inputs(conn, {"gb"})
        conn.commit()
    assert mcs.run_cycle_state(regions=("gb",), as_of=ASOF)["ok"] is True
    with db_engine.connect() as conn:
        rows = conn.execute(
            text("SELECT content_hash FROM macro_cycle_state WHERE region='gb' AND asof_date=:d"),
            {"d": ASOF},
        ).fetchall()
    assert len(rows) == 2
    assert len({row[0] for row in rows}) == 2
    assert mcs.fetch_cycle_state("gb") is None
    assert mcs.fetch_cycle_state("gb", include_unaccepted=True) is not None
    with db_engine.connect() as conn:
        conn.execute(text("UPDATE macro_cycle_state SET generated_at='2020-01-01T00:00:00+00:00'"))
        conn.commit()
    assert mcs.fetch_cycle_state("gb", include_unaccepted=True) is None


def test_state_generation_rejects_missing_tampered_and_wrong_scope_seals(db_engine):
    from app.engines.macro_sources.bis_client import _write_ingest_seal

    with db_engine.connect() as conn:
        _seed_stdc(
            conn,
            cpi_now=3.0,
            cpi_6m_ago=2.0,
            policy_now=4.0,
            policy_6m_ago=3.0,
            unemp_fn=lambda _i: 5.0,
            gdp_fn=lambda i: 100.0 + i,
        )
        conn.commit()
    assert mcs.run_cycle_state(regions=("gb",), as_of=ASOF)["ok"] is False

    with db_engine.connect() as conn:
        _seal_inputs(conn, {"gb"})
        conn.commit()
        conn.execute(
            text(
                "UPDATE macro_country_series SET value=99 "
                "WHERE region='gb' AND source='bis' AND series_id='cpi_yoy' "
                "AND date='2026-07-01'"
            )
        )
        conn.commit()
    assert mcs.run_cycle_state(regions=("gb",), as_of=ASOF)["ok"] is False

    with db_engine.connect() as conn:
        conn.execute(text("DELETE FROM macro_ingest_seal"))
        _seal_inputs(conn, {"gb"})
        conn.execute(text("DELETE FROM macro_ingest_seal WHERE source_group='bis'"))
        rows = [
            dict(row) for row in conn.execute(
                text(
                    "SELECT region, source, series_id, date, value, published_at, source_ref "
                    "FROM macro_country_series WHERE source='bis'"
                )
            ).mappings().all()
        ]
        _write_ingest_seal(
            conn, "bis", covered_regions=["us"], rows=rows, asof_date=ASOF
        )
        conn.commit()
    assert mcs.run_cycle_state(regions=("gb",), as_of=ASOF)["ok"] is False

    with db_engine.connect() as conn:
        conn.execute(text("DELETE FROM macro_ingest_seal"))
        _seal_inputs(conn, {"gb"})
        conn.execute(
            text(
                "UPDATE macro_ingest_seal SET manifest_json='{}' "
                "WHERE source_group='bis'"
            )
        )
        conn.commit()
    assert mcs.run_cycle_state(regions=("gb",), as_of=ASOF)["ok"] is False


def test_unsealed_fiscal_row_cannot_change_assembled_state(db_engine):
    with db_engine.connect() as conn:
        _seed_stdc(
            conn,
            cpi_now=3.0,
            cpi_6m_ago=2.0,
            policy_now=4.0,
            policy_6m_ago=3.0,
            unemp_fn=lambda _i: 5.0,
            gdp_fn=lambda i: 100.0 + i,
        )
        before = mcs.compute_cycle_state("gb", as_of=ASOF, conn=conn)
        _seed(
            conn,
            "gb",
            "fiscaldata",
            "interest_expense_usd",
            [("2026-07-01", 999999999.0)],
        )
        after = mcs.compute_cycle_state("gb", as_of=ASOF, conn=conn)
    assert before["content_hash"] == after["content_hash"]
    assert after["fiscal_json"]["withheld"] == "source_ingest_manifest_seal_required"


# --- staleness must survive release-dated projection rows ------------------

def _mk_series_db(tmp_path, rows):
    from sqlalchemy import create_engine
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 'cs.db'}")
    run_migrations(engine=eng)
    with eng.connect() as c:
        for d, v, pub in rows:
            c.execute(text(
                "INSERT INTO macro_country_series (region, source, series_id, date, value, published_at) "
                "VALUES ('us','fred','gdp_potential',:d,:v,:p)"), {"d": d, "v": v, "p": pub})
        c.commit()
    return eng


def test_projection_rows_do_not_make_the_staleness_guard_inert(tmp_path):
    """SABOTAGE: a dead ingest whose last CBO vintage is from 2015 still ships
    projections dated 2036. Ageing off the newest ROW would read those as fresh
    forever; the guard must age off the newest REALIZED observation."""
    from app.engines.macro_cycle_state import _country_series

    eng = _mk_series_db(tmp_path, [
        ("2015-03-31", 100.0, "2015-08-25"),      # realized, 11 years stale
        ("2036-12-31", 200.0, "2015-08-25"),      # projection from the same vintage
    ])
    with eng.connect() as c:
        assert _country_series(c, "us", "gdp_potential", "2026-08-21") == []


def test_fresh_projection_series_is_still_returned_with_its_future_rows(tmp_path):
    from app.engines.macro_cycle_state import _country_series

    eng = _mk_series_db(tmp_path, [
        ("2026-06-30", 100.0, "2026-02-27"),      # realized and recent
        ("2036-12-31", 200.0, "2026-02-27"),      # projection stays visible
    ])
    with eng.connect() as c:
        got = _country_series(c, "us", "gdp_potential", "2026-08-21")
    assert got == [("2026-06-30", 100.0), ("2036-12-31", 200.0)]
