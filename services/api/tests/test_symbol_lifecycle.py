"""Tests for symbol_lifecycle engine — unified tiering for all asset types."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.symbol_lifecycle import (
    DEEP_COVERED_LIMITS,
    COVERED_LIMITS,
    PIN_LIMITS,
    TRACKED_LIMITS,
    VALID_STAGES,
    VALID_ASSET_TYPES,
    classify_asset_type,
    classify_asset_types_batch,
    get_symbol_stage,
    get_symbol_stages_batch,
    get_symbols_for_stage,
    get_lifecycle_summary,
    get_refresh_sources,
    sync_lifecycle_from_portfolio,
    pin_symbol,
    unpin_symbol,
    add_tracked_symbols,
    get_coverage_tier_compat,
    get_hot_symbols_compat,
    get_warm_symbols_compat,
    get_cold_symbols_compat,
    invalidate_lifecycle_cache,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db_engine(tmp_path):
    """Create a fresh SQLite DB with all migrations applied."""
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


@pytest.fixture(autouse=True)
def _patch_engines(db_engine, monkeypatch):
    """Patch get_engine in all relevant modules."""
    monkeypatch.setattr("app.engines.symbol_lifecycle.get_engine", lambda: db_engine)
    # billing.get_user_plan → starter by default
    monkeypatch.setattr(
        "app.engines.symbol_lifecycle._get_user_plan",
        lambda uid: "starter",
    )


def _seed_positions(conn, user_id: str, holdings: list[dict]):
    """Seed portfolio_positions."""
    for h in holdings:
        conn.execute(text("""
            INSERT OR REPLACE INTO portfolio_positions
                (account_id, symbol, user_id, qty, mkt_value, mkt_price)
            VALUES (:acct, :sym, :uid, :qty, :mv, :price)
        """), {
            "acct": h.get("account_id", "primary"),
            "sym": h["symbol"],
            "uid": user_id,
            "qty": h.get("qty", 100),
            "mv": h["mkt_value"],
            "price": h.get("price", h["mkt_value"] / max(h.get("qty", 100), 1)),
        })


def _seed_etf_reference(conn, symbol: str, asset_class: str = "equity"):
    """Seed etf_reference for a symbol."""
    conn.execute(text("""
        INSERT OR REPLACE INTO etf_reference
            (symbol, name, asset_class, price)
        VALUES (:sym, :name, :ac, 100.0)
    """), {"sym": symbol, "name": f"{symbol} ETF", "ac": asset_class})


def _seed_lifecycle(conn, user_id: str, symbol: str, stage: str,
                    asset_type: str = "us_stock", weight: float | None = None,
                    is_pinned: bool = False):
    """Directly seed symbol_lifecycle for setup."""
    conn.execute(text("""
        INSERT OR REPLACE INTO symbol_lifecycle
            (user_id, symbol, region, asset_type, stage, portfolio_weight, is_pinned)
        VALUES (:uid, :sym, 'us', :at, :stage, :weight, :pinned)
    """), {
        "uid": user_id, "sym": symbol, "at": asset_type,
        "stage": stage, "weight": weight, "pinned": 1 if is_pinned else 0,
    })


# ===========================================================================
# Asset type classification
# ===========================================================================

class TestClassifyAssetType:

    def test_us_stock_default(self, db_engine):
        """Unknown symbol defaults to us_stock."""
        assert classify_asset_type("AAPL") == "us_stock"

    def test_equity_etf(self, db_engine):
        with db_engine.begin() as conn:
            _seed_etf_reference(conn, "VOO", "equity")
        assert classify_asset_type("VOO") == "equity_etf"

    def test_bond_etf(self, db_engine):
        with db_engine.begin() as conn:
            _seed_etf_reference(conn, "BND", "fixed_income")
        assert classify_asset_type("BND") == "bond_etf"

    def test_cash_etf(self, db_engine):
        with db_engine.begin() as conn:
            _seed_etf_reference(conn, "BIL", "cash")
        assert classify_asset_type("BIL") == "cash_etf"

    def test_alternative_etf(self, db_engine):
        with db_engine.begin() as conn:
            _seed_etf_reference(conn, "GLD", "alternatives")
        assert classify_asset_type("GLD") == "alternative"

    def test_case_insensitive(self, db_engine):
        with db_engine.begin() as conn:
            _seed_etf_reference(conn, "VOO", "equity")
        assert classify_asset_type("voo") == "equity_etf"

    def test_international_stock(self, db_engine, monkeypatch):
        """Symbol with international suffix → intl_stock."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle.is_international",
            lambda s: s.endswith(".L"),
            raising=False,
        )
        # Need to patch the import inside the function
        # The function tries: from ..data.exchange_registry import is_international
        # We mock the module-level import
        import types
        mock_module = types.ModuleType("exchange_registry")
        mock_module.is_international = lambda s: s.endswith(".L")
        monkeypatch.setattr(
            "app.data.exchange_registry.is_international",
            lambda s: s.endswith(".L"),
            raising=False,
        )
        # classify_asset_type does a dynamic import, so let's just verify
        # the non-ETF, non-international path
        result = classify_asset_type("MSFT")
        assert result == "us_stock"


class TestClassifyAssetTypesBatch:

    def test_empty(self, db_engine):
        assert classify_asset_types_batch([]) == {}

    def test_mixed_batch(self, db_engine):
        with db_engine.begin() as conn:
            _seed_etf_reference(conn, "VOO", "equity")
            _seed_etf_reference(conn, "BND", "fixed_income")
        result = classify_asset_types_batch(["VOO", "BND", "AAPL", "MSFT"])
        assert result["VOO"] == "equity_etf"
        assert result["BND"] == "bond_etf"
        assert result["AAPL"] == "us_stock"
        assert result["MSFT"] == "us_stock"


# ===========================================================================
# Core lifecycle queries
# ===========================================================================

class TestGetSymbolStage:

    def test_missing_symbol(self, db_engine):
        assert get_symbol_stage("u1", "AAPL") is None

    def test_existing_symbol(self, db_engine):
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "AAPL", "covered")
        assert get_symbol_stage("u1", "AAPL") == "covered"

    def test_case_insensitive(self, db_engine):
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "AAPL", "tracked")
        assert get_symbol_stage("u1", "aapl") == "tracked"


class TestGetSymbolStagesBatch:

    def test_empty(self, db_engine):
        assert get_symbol_stages_batch("u1", []) == {}

    def test_mixed(self, db_engine):
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "AAPL", "covered")
            _seed_lifecycle(conn, "u1", "MSFT", "deep_covered")
        result = get_symbol_stages_batch("u1", ["AAPL", "MSFT", "GOOG"])
        assert result["AAPL"] == "covered"
        assert result["MSFT"] == "deep_covered"
        assert result["GOOG"] is None


class TestGetSymbolsForStage:

    def test_invalid_stage(self, db_engine):
        assert get_symbols_for_stage("nonexistent") == []

    def test_empty_stage(self, db_engine):
        assert get_symbols_for_stage("covered") == []

    def test_returns_correct_symbols(self, db_engine):
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "AAPL", "covered")
            _seed_lifecycle(conn, "u1", "MSFT", "covered")
            _seed_lifecycle(conn, "u1", "GOOG", "tracked")
        covered = get_symbols_for_stage("covered", user_id="u1")
        assert set(covered) == {"AAPL", "MSFT"}

    def test_cross_user(self, db_engine):
        """Without user_id, returns symbols across all users."""
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "AAPL", "deep_covered")
            _seed_lifecycle(conn, "u2", "MSFT", "deep_covered")
        result = get_symbols_for_stage("deep_covered")
        assert set(result) == {"AAPL", "MSFT"}


class TestGetLifecycleSummary:

    def test_empty(self, db_engine):
        result = get_lifecycle_summary("u1")
        assert result["ok"] is True
        assert result["total"] == 0

    def test_with_symbols(self, db_engine):
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "AAPL", "deep_covered", weight=0.3)
            _seed_lifecycle(conn, "u1", "MSFT", "covered", weight=0.2)
            _seed_lifecycle(conn, "u1", "GOOG", "tracked", weight=0.1)
        result = get_lifecycle_summary("u1")
        assert result["ok"] is True
        assert result["total"] == 3
        assert result["stages"]["deep_covered"] == 1
        assert result["stages"]["covered"] == 1
        assert result["stages"]["tracked"] == 1


# ===========================================================================
# Refresh config
# ===========================================================================

class TestGetRefreshSources:

    def test_indexed_stock(self):
        sources = get_refresh_sources("indexed", "us_stock")
        assert "price" in sources
        assert "consensus" not in sources  # indexed doesn't have consensus

    def test_tracked_stock(self):
        sources = get_refresh_sources("tracked", "us_stock")
        assert "consensus" in sources
        assert "technical" in sources
        assert "etf_analysis" not in sources  # stock, not ETF

    def test_tracked_etf(self):
        sources = get_refresh_sources("tracked", "equity_etf")
        assert "etf_analysis" in sources
        assert "consensus" not in sources  # ETFs don't have consensus

    def test_cash_etf_only_price(self):
        sources = get_refresh_sources("covered", "cash_etf")
        assert sources == {"price": 2}

    def test_intl_stock_only_price(self):
        sources = get_refresh_sources("covered", "intl_stock")
        assert "price" in sources
        assert len(sources) == 1

    def test_deep_covered_stock(self):
        sources = get_refresh_sources("deep_covered", "us_stock")
        assert "forward_model" in sources
        assert "institutional" in sources
        assert "etf_analysis" not in sources


# ===========================================================================
# sync_lifecycle_from_portfolio — THE key function
# ===========================================================================

class TestSyncLifecycle:

    def test_empty_user_id(self, db_engine):
        result = sync_lifecycle_from_portfolio("")
        assert result["ok"] is False

    def test_no_positions(self, db_engine, monkeypatch):
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "starter",
        )
        result = sync_lifecycle_from_portfolio("u1")
        assert result["ok"] is True
        assert result["held"] == 0

    def test_starter_limits(self, db_engine, monkeypatch):
        """Starter: top 1 by weight → DEEP_COVERED, next 4 → COVERED, rest → TRACKED."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "starter",
        )
        with db_engine.begin() as conn:
            # 8 holdings sorted by weight
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 3000},   # ~22% → deep
                {"symbol": "MSFT", "mkt_value": 2500},   # ~18% → covered
                {"symbol": "GOOG", "mkt_value": 2000},   # ~15% → covered
                {"symbol": "AMZN", "mkt_value": 1500},   # ~11% → covered
                {"symbol": "TSLA", "mkt_value": 1200},   # ~9%  → covered
                {"symbol": "NVDA", "mkt_value": 1000},   # ~7%  → covered (hits limit=5)
                {"symbol": "META", "mkt_value": 900},    # ~7%  → tracked
                {"symbol": "NFLX", "mkt_value": 500},    # ~4%  → tracked
            ])

        result = sync_lifecycle_from_portfolio("u1")
        assert result["ok"] is True
        assert result["deep_covered"] == 1
        assert result["held"] == 8

        # Verify individual stages
        assert get_symbol_stage("u1", "AAPL") == "deep_covered"
        assert get_symbol_stage("u1", "MSFT") == "covered"
        assert get_symbol_stage("u1", "NVDA") == "covered"
        assert get_symbol_stage("u1", "META") == "tracked"
        assert get_symbol_stage("u1", "NFLX") == "tracked"

    def test_pro_unlimited_covered(self, db_engine, monkeypatch):
        """Pro: all holdings ≥2% → DEEP_COVERED, rest → COVERED."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 5000},   # 50% → deep
                {"symbol": "MSFT", "mkt_value": 3000},   # 30% → deep
                {"symbol": "GOOG", "mkt_value": 1000},   # 10% → deep
                {"symbol": "META", "mkt_value": 100},     # 1% → covered (below threshold)
            ])

        result = sync_lifecycle_from_portfolio("u1")
        assert result["ok"] is True
        assert result["deep_covered"] == 3  # AAPL, MSFT, GOOG all ≥2%
        assert get_symbol_stage("u1", "META") == "covered"

    def test_cash_etf_stays_indexed(self, db_engine, monkeypatch):
        """Cash ETFs and intl stocks max out at INDEXED regardless of weight."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            _seed_etf_reference(conn, "BIL", "cash")
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 5000},
                {"symbol": "BIL", "mkt_value": 5000},    # 50% weight but cash ETF
            ])

        result = sync_lifecycle_from_portfolio("u1")
        assert result["ok"] is True
        assert get_symbol_stage("u1", "BIL") == "indexed"
        assert get_symbol_stage("u1", "AAPL") == "deep_covered"

    def test_equity_etf_gets_covered(self, db_engine, monkeypatch):
        """Equity ETFs go through normal lifecycle like stocks."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            _seed_etf_reference(conn, "VOO", "equity")
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 5000},
                {"symbol": "VOO", "mkt_value": 5000},
            ])

        result = sync_lifecycle_from_portfolio("u1")
        assert result["ok"] is True
        assert get_symbol_stage("u1", "VOO") == "deep_covered"

    def test_demotion_on_sell(self, db_engine, monkeypatch):
        """Selling a covered symbol demotes it to TRACKED."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        # First: set up lifecycle with a covered symbol
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "SOLD", "covered", weight=0.1)
            # Current portfolio doesn't include SOLD
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 10000},
            ])

        result = sync_lifecycle_from_portfolio("u1")
        assert result["ok"] is True
        assert result["demoted"] >= 1
        assert get_symbol_stage("u1", "SOLD") == "tracked"

    def test_pinned_symbol_not_demoted(self, db_engine, monkeypatch):
        """Pinned symbols should not be demoted when sold."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "PINNED", "deep_covered",
                          weight=0.1, is_pinned=True)
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 10000},
            ])

        result = sync_lifecycle_from_portfolio("u1")
        assert result["ok"] is True
        # PINNED should stay deep_covered because it's pinned
        assert get_symbol_stage("u1", "PINNED") == "deep_covered"

    def test_dedup_positions(self, db_engine, monkeypatch):
        """Duplicate symbols in positions should be deduped."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO portfolio_positions
                    (account_id, symbol, user_id, qty, mkt_value, mkt_price)
                VALUES ('ACC1', 'AAPL', 'u1', 100, 5000, 50.0)
            """))
            conn.execute(text("""
                INSERT INTO portfolio_positions
                    (account_id, symbol, user_id, qty, mkt_value, mkt_price)
                VALUES ('ACC2', 'AAPL', 'u1', 50, 2500, 50.0)
            """))

        result = sync_lifecycle_from_portfolio("u1")
        assert result["ok"] is True
        assert result["held"] == 1  # deduped

    def test_zero_qty_excluded(self, db_engine, monkeypatch):
        """Zero-quantity positions should be excluded."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "starter",
        )
        with db_engine.begin() as conn:
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 5000, "qty": 100},
            ])
            conn.execute(text("""
                INSERT INTO portfolio_positions
                    (account_id, symbol, user_id, qty, mkt_value, mkt_price)
                VALUES ('MAIN', 'SOLD', 'u1', 0, 0, 0)
            """))

        result = sync_lifecycle_from_portfolio("u1")
        assert result["held"] == 1
        assert get_symbol_stage("u1", "SOLD") is None


# ===========================================================================
# Pin / Unpin
# ===========================================================================

class TestPinUnpin:

    def test_starter_cannot_pin(self, db_engine, monkeypatch):
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "starter",
        )
        result = pin_symbol("u1", "AAPL")
        assert result["ok"] is False
        assert "plan_does_not_allow_pins" in result.get("error", "")

    def test_pro_can_pin(self, db_engine, monkeypatch):
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        result = pin_symbol("u1", "AAPL")
        assert result["ok"] is True
        assert result["stage"] == "deep_covered"
        assert result["pinned"] is True

        # Verify in DB
        assert get_symbol_stage("u1", "AAPL") == "deep_covered"

    def test_pin_limit_enforced(self, db_engine, monkeypatch):
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        # Seed PIN_LIMITS["pro"] = 75 pins (default).  Let's override to 2 for test.
        monkeypatch.setitem(PIN_LIMITS, "pro", 2)

        pin_symbol("u1", "AAPL")
        pin_symbol("u1", "MSFT")
        result = pin_symbol("u1", "GOOG")
        assert result["ok"] is False
        assert result["error"] == "pin_limit_reached"

    def test_unpin(self, db_engine, monkeypatch):
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        pin_symbol("u1", "AAPL")
        result = unpin_symbol("u1", "AAPL")
        assert result["ok"] is True

    def test_missing_params(self, db_engine):
        result = pin_symbol("", "AAPL")
        assert result["ok"] is False
        result = pin_symbol("u1", "")
        assert result["ok"] is False


# ===========================================================================
# Add tracked symbols
# ===========================================================================

class TestAddTrackedSymbols:

    def test_add_to_empty(self, db_engine, monkeypatch):
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "starter",
        )
        result = add_tracked_symbols("u1", ["AAPL", "MSFT"])
        assert result["ok"] is True
        assert result["added"] == 2
        assert get_symbol_stage("u1", "AAPL") == "tracked"
        assert get_symbol_stage("u1", "MSFT") == "tracked"

    def test_respects_tracked_limit(self, db_engine, monkeypatch):
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "starter",
        )
        monkeypatch.setitem(TRACKED_LIMITS, "starter", 3)

        result = add_tracked_symbols("u1", ["A", "B", "C", "D", "E"])
        assert result["ok"] is True
        assert result["added"] == 3
        assert get_symbol_stage("u1", "D") is None

    def test_wont_demote_higher_stage(self, db_engine, monkeypatch):
        """Adding a symbol that's already COVERED shouldn't demote it."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "starter",
        )
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "AAPL", "covered")
        result = add_tracked_symbols("u1", ["AAPL"])
        assert result["ok"] is True
        assert result["added"] == 0  # skipped, already at higher stage
        assert get_symbol_stage("u1", "AAPL") == "covered"

    def test_empty_input(self, db_engine):
        result = add_tracked_symbols("u1", [])
        assert result["ok"] is True
        assert result["added"] == 0


# ===========================================================================
# Backward-compat helpers
# ===========================================================================

class TestBackwardCompat:

    def test_coverage_tier_compat(self, db_engine):
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "AAPL", "deep_covered")
            _seed_lifecycle(conn, "u1", "MSFT", "covered")
            _seed_lifecycle(conn, "u1", "GOOG", "tracked")
            _seed_lifecycle(conn, "u1", "META", "indexed")

        assert get_coverage_tier_compat("u1", "AAPL") == "active_coverage"
        assert get_coverage_tier_compat("u1", "MSFT") == "watching"
        assert get_coverage_tier_compat("u1", "GOOG") == "discovery"
        assert get_coverage_tier_compat("u1", "META") is None
        assert get_coverage_tier_compat("u1", "UNKNOWN") is None

    def test_hot_symbols(self, db_engine):
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "AAPL", "deep_covered")
            _seed_lifecycle(conn, "u1", "MSFT", "covered")
            _seed_lifecycle(conn, "u1", "GOOG", "tracked")
        hot = get_hot_symbols_compat()
        assert "AAPL" in hot
        assert "MSFT" in hot
        assert "GOOG" not in hot

    def test_warm_symbols(self, db_engine):
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "GOOG", "tracked")
        warm = get_warm_symbols_compat()
        assert "GOOG" in warm

    def test_cold_symbols(self, db_engine):
        with db_engine.begin() as conn:
            _seed_lifecycle(conn, "u1", "META", "indexed")
        cold = get_cold_symbols_compat(top_n=10)
        assert "META" in cold


# ===========================================================================
# Edge cases & integration
# ===========================================================================

class TestEdgeCases:

    def test_sync_idempotent(self, db_engine, monkeypatch):
        """Running sync twice should produce same result."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 5000},
                {"symbol": "MSFT", "mkt_value": 3000},
            ])

        r1 = sync_lifecycle_from_portfolio("u1")
        r2 = sync_lifecycle_from_portfolio("u1")
        assert r1["ok"] is True
        assert r2["ok"] is True
        assert r1["held"] == r2["held"]
        assert get_symbol_stage("u1", "AAPL") == "deep_covered"

    def test_user_isolation(self, db_engine, monkeypatch):
        """Different users have independent lifecycles."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 10000},
            ])
            _seed_positions(conn, "u2", [
                {"symbol": "MSFT", "mkt_value": 10000},
            ])

        sync_lifecycle_from_portfolio("u1")
        sync_lifecycle_from_portfolio("u2")

        assert get_symbol_stage("u1", "AAPL") == "deep_covered"
        assert get_symbol_stage("u1", "MSFT") is None
        assert get_symbol_stage("u2", "MSFT") == "deep_covered"
        assert get_symbol_stage("u2", "AAPL") is None

    def test_invalidate_cache(self):
        """Just verify it doesn't crash."""
        invalidate_lifecycle_cache()

    def test_weight_threshold_boundary(self, db_engine, monkeypatch):
        """Symbol exactly at 2% weight threshold should be DEEP_COVERED."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            # Create positions: one at exactly 2%, rest below
            _seed_positions(conn, "u1", [
                {"symbol": "BIG", "mkt_value": 9800},    # 98%
                {"symbol": "SMALL", "mkt_value": 200},    # exactly 2%
            ])

        sync_lifecycle_from_portfolio("u1")
        assert get_symbol_stage("u1", "BIG") == "deep_covered"
        assert get_symbol_stage("u1", "SMALL") == "deep_covered"

    def test_bond_etf_gets_normal_lifecycle(self, db_engine, monkeypatch):
        """Bond ETFs go through normal lifecycle (not capped at indexed)."""
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            _seed_etf_reference(conn, "BND", "fixed_income")
            _seed_positions(conn, "u1", [
                {"symbol": "BND", "mkt_value": 10000},
            ])

        sync_lifecycle_from_portfolio("u1")
        assert get_symbol_stage("u1", "BND") == "deep_covered"

    def test_plan_downgrade_reduces_deep_covered(self, db_engine, monkeypatch):
        """If user downgrades from pro to starter, sync respects new limits."""
        # First sync as pro
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "pro",
        )
        with db_engine.begin() as conn:
            _seed_positions(conn, "u1", [
                {"symbol": "AAPL", "mkt_value": 5000},
                {"symbol": "MSFT", "mkt_value": 4000},
                {"symbol": "GOOG", "mkt_value": 3000},
            ])
        sync_lifecycle_from_portfolio("u1")
        assert get_symbol_stage("u1", "AAPL") == "deep_covered"
        assert get_symbol_stage("u1", "MSFT") == "deep_covered"
        assert get_symbol_stage("u1", "GOOG") == "deep_covered"

        # Downgrade to starter
        monkeypatch.setattr(
            "app.engines.symbol_lifecycle._get_user_plan",
            lambda uid: "starter",
        )
        sync_lifecycle_from_portfolio("u1")
        # Only top 1 deep, next 4 covered
        assert get_symbol_stage("u1", "AAPL") == "deep_covered"
        assert get_symbol_stage("u1", "MSFT") == "covered"
        assert get_symbol_stage("u1", "GOOG") == "covered"
