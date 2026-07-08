# services/api/tests/test_pit_backtest.py
"""Phase 7.14b — tests for PIT backtest engine."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.evals import pit_backtest
from app.migrations.runner import run_migrations


@pytest.fixture
def eng(tmp_path, monkeypatch):
    """Fresh SQLite with migrations + minimal fact tables seeded."""
    db = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db}")
    run_migrations(engine=engine)

    # Ensure analyst_rankings / company_facts / market_price_daily / comps_analysis exist
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                concept TEXT NOT NULL,
                unit TEXT,
                value REAL,
                period_end TEXT,
                fy INTEGER,
                fp TEXT,
                form TEXT,
                filed TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS market_price_daily (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                ts TEXT,
                close REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS comps_analysis (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                run_ts TEXT,
                peer_symbols TEXT,
                peer_median_multiples TEXT,
                regression_implied_value REAL
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS consensus_estimates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                period_type TEXT,
                period_end TEXT,
                eps_est_mean REAL,
                eps_est_high REAL,
                eps_est_low REAL,
                rev_est_mean REAL,
                num_analysts INTEGER,
                fetched_at TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS sell_side_ratings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                region TEXT DEFAULT 'us',
                target_mean REAL,
                target_low REAL,
                target_high REAL,
                run_ts TEXT,
                fetched_at TEXT
            )
        """))

    monkeypatch.setattr(pit_backtest, "get_engine", lambda: engine)
    return engine


def _seed_price(conn, symbol: str, ts: str, close: float) -> None:
    conn.execute(
        text("INSERT INTO market_price_daily (symbol, ts, close) VALUES (:s, :t, :c)"),
        {"s": symbol, "t": ts, "c": close},
    )


def _seed_facts(conn, symbol: str, concept: str, year_values: dict[int, float],
                fp: str = "FY", filed_offset_days: int = 60, unit: str = "USD") -> None:
    """Seed 5 years of annual facts with filed dates tied to fiscal year end."""
    for fy, val in year_values.items():
        period_end = f"{fy}-12-31"
        filed = (datetime(fy + 1, 1, 1, tzinfo=timezone.utc)
                 + timedelta(days=filed_offset_days)).strftime("%Y-%m-%d")
        conn.execute(text("""
            INSERT INTO company_facts (symbol, concept, unit, value, period_end, fy, fp, form, filed)
            VALUES (:s, :c, :u, :v, :pe, :fy, :fp, '10-K', :filed)
        """), {"s": symbol, "c": concept, "u": unit, "v": val,
               "pe": period_end, "fy": fy, "fp": fp, "filed": filed})


def _seed_full_company(conn, symbol: str) -> None:
    """Seed enough company_facts for _extract_historical to succeed."""
    # 5 years of revenue growing 10%/yr
    rev = {y: 1_000_000_000 * (1.10 ** (y - 2020)) for y in range(2020, 2025)}
    _seed_facts(conn, symbol, "Revenues", rev)
    _seed_facts(conn, symbol, "OperatingIncomeLoss", {y: v * 0.20 for y, v in rev.items()})
    _seed_facts(conn, symbol, "DepreciationDepletionAndAmortization",
                {y: v * 0.05 for y, v in rev.items()})
    _seed_facts(conn, symbol, "PaymentsToAcquirePropertyPlantAndEquipment",
                {y: v * 0.05 for y, v in rev.items()})
    _seed_facts(conn, symbol, "CommonStockSharesOutstanding",
                {y: 1_000_000_000 for y in range(2020, 2025)}, unit="shares")
    _seed_facts(conn, symbol, "LongTermDebt", {y: 100_000_000 for y in range(2020, 2025)})
    _seed_facts(conn, symbol, "CashAndCashEquivalentsAtCarryingValue",
                {y: 500_000_000 for y in range(2020, 2025)})
    # Add the rest so _extract_historical doesn't trip
    _seed_facts(conn, symbol, "IncomeTaxExpenseBenefit",
                {y: v * 0.05 for y, v in rev.items()})
    _seed_facts(conn, symbol, "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                {y: v * 0.18 for y, v in rev.items()})
    _seed_facts(conn, symbol, "AssetsCurrent", {y: v * 0.3 for y, v in rev.items()})
    _seed_facts(conn, symbol, "LiabilitiesCurrent", {y: v * 0.2 for y, v in rev.items()})
    _seed_facts(conn, symbol, "WeightedAverageNumberOfDilutedSharesOutstanding",
                {y: 1_000_000_000 for y in range(2020, 2025)}, unit="shares")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestPITPriceFetch:
    def test_price_at_or_before(self, eng):
        with eng.begin() as conn:
            _seed_price(conn, "AAPL", "2025-01-15", 150.0)
            _seed_price(conn, "AAPL", "2025-02-01", 155.0)
        with eng.connect() as conn:
            p = pit_backtest._price_at_or_before(conn, "AAPL", "2025-01-20")
        assert p == 150.0  # latest on or before

    def test_price_at_or_after(self, eng):
        with eng.begin() as conn:
            _seed_price(conn, "AAPL", "2025-01-15", 150.0)
            _seed_price(conn, "AAPL", "2025-02-01", 155.0)
        with eng.connect() as conn:
            p = pit_backtest._price_at_or_after(conn, "AAPL", "2025-01-20")
        assert p == 155.0


class TestComputePeerPit:
    def test_returns_none_when_no_history(self, eng):
        with eng.connect() as conn:
            r = pit_backtest.compute_peer_pit("AAPL", "2025-01-01", conn)
        assert r is None

    def test_returns_pit_value(self, eng):
        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO comps_analysis (symbol, run_ts, regression_implied_value)
                VALUES ('AAPL', '2026-03-15T00:00:00+00:00', 180.5)
            """))
            conn.execute(text("""
                INSERT INTO comps_analysis (symbol, run_ts, regression_implied_value)
                VALUES ('AAPL', '2026-04-01T00:00:00+00:00', 195.0)
            """))
        # Anchor 2026-03-20 should see only the 2026-03-15 row
        with eng.connect() as conn:
            r = pit_backtest.compute_peer_pit("AAPL", "2026-03-20", conn)
        assert r == 180.5


class TestComputeDcfPit:
    def test_returns_none_with_no_facts(self, eng):
        with eng.connect() as conn:
            r = pit_backtest.compute_dcf_pit("NOSUCH", "2025-01-01", conn)
        assert r is None

    def test_filters_by_filed_date(self, eng):
        """Facts filed after anchor must not be visible."""
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
        # Anchor before any filings → should see none
        with eng.connect() as conn:
            r = pit_backtest.compute_dcf_pit("TEST", "2019-01-01", conn)
        assert r is None

    def test_produces_price_with_seeded_company(self, eng):
        """With 5 years of clean facts, DCF should produce a positive price."""
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
        # Anchor well after all filings → should see all 5 years
        with eng.connect() as conn:
            r = pit_backtest.compute_dcf_pit("TEST", "2026-06-01", conn)
        assert r is not None
        assert r > 0
        assert r < 10_000  # sanity


class TestComputeForwardPePit:
    def test_returns_none_when_no_history(self, eng):
        with eng.connect() as conn:
            r = pit_backtest.compute_forward_pe_pit("AAPL", "2025-01-01", conn)
        assert r is None

    def test_returns_eps_times_peer_pe(self, eng):
        """eps_est_mean (PIT) × peer_median_multiples.pe (PIT)."""
        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO consensus_estimates (symbol, period_type, period_end, eps_est_mean, fetched_at)
                VALUES ('AAPL', 'annual', '2026-12-31', 8.0, '2026-04-01T00:00:00+00:00')
            """))
            conn.execute(text("""
                INSERT INTO comps_analysis (symbol, run_ts, peer_median_multiples)
                VALUES ('AAPL', '2026-04-10T00:00:00+00:00', :m)
            """), {"m": '{"pe": 25.0, "ev_ebitda": 18.0, "ev_revenue": 5.0}'})
        with eng.connect() as conn:
            r = pit_backtest.compute_forward_pe_pit("AAPL", "2026-04-15", conn)
        assert r == 200.0  # 8.0 × 25.0

    def test_skips_estimates_after_anchor(self, eng):
        """Future-dated fetched_at must not leak into PIT result."""
        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO consensus_estimates (symbol, period_type, period_end, eps_est_mean, fetched_at)
                VALUES ('AAPL', 'annual', '2026-12-31', 8.0, '2026-05-01T00:00:00+00:00')
            """))
            conn.execute(text("""
                INSERT INTO comps_analysis (symbol, run_ts, peer_median_multiples)
                VALUES ('AAPL', '2026-04-10T00:00:00+00:00', :m)
            """), {"m": '{"pe": 25.0}'})
        # Anchor 2026-04-15 — estimate fetched 2026-05-01 should be invisible
        with eng.connect() as conn:
            r = pit_backtest.compute_forward_pe_pit("AAPL", "2026-04-15", conn)
        assert r is None


class TestComputePeerMultiplesPit:
    def test_returns_none_when_no_history(self, eng):
        with eng.connect() as conn:
            r = pit_backtest.compute_peer_multiples_pit("NOSUCH", "2025-01-01", conn)
        assert r is None

    def test_returns_price_via_ev_ebitda(self, eng):
        """EV = peer EV/EBITDA × subject EBITDA TTM; equity = EV − net_debt; price = equity / shares."""
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
            conn.execute(text("""
                INSERT INTO comps_analysis (symbol, run_ts, peer_median_multiples)
                VALUES ('TEST', '2026-04-10T00:00:00+00:00', :m)
            """), {"m": '{"ev_ebitda": 12.0, "pe": 25.0}'})
        with eng.connect() as conn:
            r = pit_backtest.compute_peer_multiples_pit("TEST", "2026-06-01", conn)
        # Sanity: should produce a positive price in a sane range
        assert r is not None
        assert r > 0
        assert r < 10_000


class TestComputeConsensusPtPit:
    def test_returns_none_when_no_history(self, eng):
        with eng.connect() as conn:
            r = pit_backtest.compute_consensus_pt_pit("AAPL", "2025-01-01", conn)
        assert r is None

    def test_returns_target_mean(self, eng):
        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO sell_side_ratings (symbol, target_mean, run_ts)
                VALUES ('AAPL', 240.5, '2026-04-25T00:00:00+00:00')
            """))
        with eng.connect() as conn:
            r = pit_backtest.compute_consensus_pt_pit("AAPL", "2026-04-30", conn)
        assert r == 240.5

    def test_skips_after_anchor(self, eng):
        """run_ts after anchor must not leak."""
        with eng.begin() as conn:
            conn.execute(text("""
                INSERT INTO sell_side_ratings (symbol, target_mean, run_ts)
                VALUES ('AAPL', 999.0, '2026-05-01T00:00:00+00:00')
            """))
        with eng.connect() as conn:
            r = pit_backtest.compute_consensus_pt_pit("AAPL", "2026-04-25", conn)
        assert r is None


class TestRunAnchor:
    def test_run_anchor_writes_rows(self, eng):
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
            # Entry price on or before anchor 2025-01-01
            _seed_price(conn, "TEST", "2024-12-31", 100.0)
            # Exit price 90d later for realized_90d_return (2025-04-01)
            _seed_price(conn, "TEST", "2025-04-01", 110.0)

        stats = pit_backtest.run_anchor(
            anchor_date="2025-01-01",
            symbols=["TEST"],
        )
        assert stats["attempted"] == 1
        assert stats["dcf_written"] == 1

        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT method, entry_price, implied_price, realized_90d_return
                FROM pit_backtest_runs WHERE symbol = 'TEST'
            """)).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "dcf"
        assert rows[0][1] == 100.0
        assert rows[0][2] is not None  # implied_price
        assert rows[0][3] is not None  # realized_90d_return
        # 10% realized return
        assert abs(rows[0][3] - 0.10) < 0.001

    def test_run_anchor_writes_all_methods(self, eng):
        """With all input tables seeded, run_anchor should write 4 method rows
        (dcf, peer_multiples, forward_pe, consensus_pt). Note: 'peer'
        regression method needs regression_implied_value which is harder to
        compute in tests, so we don't assert it here.
        """
        with eng.begin() as conn:
            _seed_full_company(conn, "MULTI")
            _seed_price(conn, "MULTI", "2026-04-30", 100.0)
            conn.execute(text("""
                INSERT INTO comps_analysis (symbol, run_ts, peer_median_multiples)
                VALUES ('MULTI', '2026-04-10T00:00:00+00:00', :m)
            """), {"m": '{"pe": 20.0, "ev_ebitda": 12.0}'})
            conn.execute(text("""
                INSERT INTO consensus_estimates (symbol, period_type, period_end, eps_est_mean, fetched_at)
                VALUES ('MULTI', 'annual', '2026-12-31', 5.0, '2026-04-01T00:00:00+00:00')
            """))
            conn.execute(text("""
                INSERT INTO sell_side_ratings (symbol, target_mean, run_ts)
                VALUES ('MULTI', 130.0, '2026-04-25T00:00:00+00:00')
            """))

        stats = pit_backtest.run_anchor("2026-05-01", ["MULTI"])
        assert stats["attempted"] == 1
        assert stats["dcf_written"] == 1
        assert stats["forward_pe_written"] == 1
        assert stats["peer_multiples_written"] == 1
        assert stats["consensus_pt_written"] == 1

        with eng.connect() as conn:
            methods = sorted(r[0] for r in conn.execute(text(
                "SELECT method FROM pit_backtest_runs WHERE symbol='MULTI'"
            )).fetchall())
        assert methods == ["consensus_pt", "dcf", "forward_pe", "peer_multiples"]

    def test_run_anchor_idempotent(self, eng):
        """Second run on same (anchor, symbol, method) should update not duplicate."""
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
            _seed_price(conn, "TEST", "2024-12-31", 100.0)

        pit_backtest.run_anchor(anchor_date="2025-01-01", symbols=["TEST"])
        pit_backtest.run_anchor(anchor_date="2025-01-01", symbols=["TEST"])

        with eng.connect() as conn:
            n = conn.execute(text(
                "SELECT COUNT(*) FROM pit_backtest_runs WHERE symbol = 'TEST'"
            )).scalar()
        assert n == 1  # not 2

    def test_run_anchor_skips_when_no_entry_price(self, eng):
        with eng.begin() as conn:
            _seed_full_company(conn, "TEST")
            # No market_price_daily rows → no entry price
        stats = pit_backtest.run_anchor("2025-01-01", ["TEST"])
        assert stats["no_entry_price"] == 1


# ---------------------------------------------------------------------------
# seats_override — the zero-new-LLM-call kernel-confirmation bridge kwarg.
# The seat-building branch (both seat_impl=="analyst_v3" and the default
# forecast_seats.run_seats_for_symbol call) is monkeypatched to RAISE, proving
# neither is ever invoked when seats_override is provided. prior_assembler and
# forecast_aggregator are stubbed to a small deterministic fixture so the rest
# of run_engine_pit (calibration/de-bias/realized/persistence) runs for real.
# ---------------------------------------------------------------------------

def _stub_prior(sym, region, conn=None, seed=12345, anchor_date=None,
                anchor_pit=True):
    return {
        "invertible": True, "spot": 100.0, "sector": "Technology",
        "prior": {
            "invertible": True,
            "leakage_report": {"anchored": ["spine"], "leaked": []},
            "params": {
                "growth_y1": {"mean": 0.10, "sd": 0.05},
                "growth_2_5": {"mean": 0.08, "sd": 0.05},
            },
        },
    }


def _make_stub_aggregate(seen_seats: list):
    """Returns a fake forecast_aggregator.aggregate that records the `seats`
    arg it was called with (for the zero-LLM / injection-flows-through spy)
    and returns a small deterministic posterior."""
    def _agg(symbol, region, prior, seats, *, conn=None, horizon_days=365,
             n=None, seed=12345):
        seen_seats.append(seats)
        # bias fair value slightly off spot so upside_pct is non-trivial and
        # deterministic per call (based on the SUM of notch deltas, so two
        # different seat lists produce two different, sensibly-differing
        # fair values).
        total_delta = 0.0
        for s in seats or []:
            for nch in (s.get("notches") or []):
                try:
                    total_delta += float(nch.get("delta_sigma") or 0)
                except (TypeError, ValueError):
                    pass
        p50 = 100.0 * (1.0 + 0.01 * total_delta)
        return {
            "ok": True, "invertible": True, "symbol": symbol, "region": region,
            "fair_value": {"quantiles": {"p10": p50 * 0.8, "p50": p50,
                                          "p90": p50 * 1.2}},
            "p_exceed": {}, "n_seats_used": len(seats or []),
            "used_skill_weights": False,
        }
    return _agg


class TestSeatsOverride:
    def test_default_path_unchanged_when_unset(self, eng, monkeypatch):
        """seats_override omitted, and seats_override=None explicitly: BOTH
        must reach the normal forecast_seats.run_seats_for_symbol call (proving
        zero behavior change), and produce a byte-identical result."""
        from app.engines.expectations import (
            prior_assembler, forecast_aggregator, forecast_seats)

        monkeypatch.setattr(prior_assembler, "build_distribution", _stub_prior)
        seen: list = []
        monkeypatch.setattr(forecast_aggregator, "aggregate",
                            _make_stub_aggregate(seen))

        calls = {"n": 0}
        real_run_seats = forecast_seats.run_seats_for_symbol

        def _spy_run_seats(*a, **kw):
            calls["n"] += 1
            return real_run_seats(*a, **kw)

        monkeypatch.setattr(forecast_seats, "run_seats_for_symbol", _spy_run_seats)

        with eng.connect() as conn:
            r1 = pit_backtest.run_engine_pit(
                "TEST", "2026-01-01", conn=conn, run_llm=False, persist=False)
        with eng.connect() as conn:
            r2 = pit_backtest.run_engine_pit(
                "TEST", "2026-01-01", conn=conn, run_llm=False, persist=False,
                seats_override=None)

        assert calls["n"] == 2  # default path invoked both times
        # byte-identical (module_version/computed timestamps aside — this result
        # dict carries none, so full equality is the right bar)
        assert r1 == r2
        assert r1["invertible"] is True

    def test_seats_override_skips_seat_building_entirely(self, eng, monkeypatch):
        """When seats_override is provided, neither forecast_seats.
        run_seats_for_symbol nor analyst_seat_v3.run_analyst_pod may be called —
        monkeypatch both to raise, proving zero new LLM calls happen inside
        run_engine_pit on this path."""
        from app.engines.expectations import (
            prior_assembler, forecast_aggregator, forecast_seats)
        from app.evals import analyst_seat_v3

        monkeypatch.setattr(prior_assembler, "build_distribution", _stub_prior)
        seen: list = []
        monkeypatch.setattr(forecast_aggregator, "aggregate",
                            _make_stub_aggregate(seen))

        def _boom(*a, **kw):
            raise AssertionError("run_seats_for_symbol must NOT be called "
                                 "when seats_override is provided")

        def _boom2(*a, **kw):
            raise AssertionError("run_analyst_pod must NOT be called "
                                 "when seats_override is provided")

        monkeypatch.setattr(forecast_seats, "run_seats_for_symbol", _boom)
        monkeypatch.setattr(analyst_seat_v3, "run_analyst_pod", _boom2)

        override = {"ok": True, "seats": [
            {"seat_id": "iter_analyst", "seat_kind": "llm", "abstained": False,
             "notches": [{"driver": "growth_y1", "delta_sigma": 3,
                          "direction": "up", "cited_claim_ids": []}],
             "p_exceed": {}, "fundamental_path": [], "falsifiers": []},
        ], "n_seats": 1, "n_abstained": 0, "pack_content_hash": "abc123"}

        with eng.connect() as conn:
            result = pit_backtest.run_engine_pit(
                "TEST", "2026-01-01", conn=conn, run_llm=True,
                seat_impl="notch", seats_override=override, persist=False)

        assert result["invertible"] is True
        # the injected seats reached the real aggregator UNCHANGED
        assert len(seen) == 1
        assert seen[0] is override["seats"]

    def test_seats_override_fair_value_reflects_injected_seats(self, eng, monkeypatch):
        """Two different seats_override payloads should produce two different,
        sensibly-differing fair values — proving the injection actually flows
        through to the published result, not just to the aggregator call."""
        from app.engines.expectations import prior_assembler, forecast_aggregator

        monkeypatch.setattr(prior_assembler, "build_distribution", _stub_prior)
        seen: list = []
        monkeypatch.setattr(forecast_aggregator, "aggregate",
                            _make_stub_aggregate(seen))

        def _override(delta):
            return {"ok": True, "seats": [
                {"seat_id": "iter_analyst", "seat_kind": "llm", "abstained": False,
                 "notches": [{"driver": "growth_y1", "delta_sigma": delta,
                              "direction": "up" if delta >= 0 else "down",
                              "cited_claim_ids": []}],
                 "p_exceed": {}, "fundamental_path": [], "falsifiers": []},
            ], "n_seats": 1, "n_abstained": 0, "pack_content_hash": "x"}

        with eng.connect() as conn:
            r_up = pit_backtest.run_engine_pit(
                "TEST", "2026-01-01", conn=conn, run_llm=True,
                seat_impl="notch", seats_override=_override(3), persist=False)
        with eng.connect() as conn:
            r_down = pit_backtest.run_engine_pit(
                "TEST", "2026-01-01", conn=conn, run_llm=True,
                seat_impl="notch", seats_override=_override(-3), persist=False)

        assert r_up["fair_value"]["p50"] != r_down["fair_value"]["p50"]
        assert r_up["fair_value"]["p50"] > r_down["fair_value"]["p50"]
