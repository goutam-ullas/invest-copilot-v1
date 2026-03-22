"""
Tests for plan-based coverage slot enforcement.
Verifies that active_coverage slots are capped per plan tier.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.coverage_manager import (
    add_to_coverage,
    get_coverage_summary,
    get_coverage_tiers_batch,
    get_plan_coverage_limit,
    remove_from_coverage,
    set_tier,
)


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


def _mock_plan(tier: str, status: str = "active"):
    """Return a function that mimics billing.get_user_plan."""
    def _get_user_plan(user_id: str) -> dict:
        return {
            "tier": tier,
            "status": status,
            "is_trial": False,
            "trial_ends_at": None,
            "days_remaining": None,
        }
    return _get_user_plan


def _patch_engine_and_plan(monkeypatch, db_engine, tier: str, status: str = "active"):
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.COVERAGE_PLAN_ENFORCEMENT", True)
    monkeypatch.setattr("app.engines.billing.get_user_plan", _mock_plan(tier, status))


# -----------------------------------------------------------------------
# 1. Starter plan: 0 active_coverage slots
# -----------------------------------------------------------------------
def test_starter_cannot_add_active_coverage(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "starter")

    result = add_to_coverage("user1", "AAPL", tier="active_coverage")
    assert result["ok"] is False
    assert result["slots_max"] == 0
    assert result["slots_used"] == 0
    assert "full" in result["error"].lower() or "upgrade" in result["error"].lower()


def test_starter_can_add_discovery(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "starter")

    result = add_to_coverage("user1", "AAPL", tier="discovery")
    assert result["ok"] is True
    assert result["action"] == "added"


# -----------------------------------------------------------------------
# 2. Investor plan: capped at 75 active_coverage
# -----------------------------------------------------------------------
def test_investor_capped_at_75(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "investor")

    # Add 75 active_coverage symbols
    for i in range(75):
        sym = f"SYM{i:02d}"
        r = add_to_coverage("user1", sym, tier="active_coverage")
        assert r["ok"] is True, f"Failed to add {sym}: {r}"

    # 76th should be rejected
    r76 = add_to_coverage("user1", "EXTRA", tier="active_coverage")
    assert r76["ok"] is False
    assert r76["slots_used"] == 75
    assert r76["slots_max"] == 75


# -----------------------------------------------------------------------
# 3. Pro plan: capped at 75 active_coverage (2-tier model)
# -----------------------------------------------------------------------
def test_pro_capped_at_75(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "pro")

    # Add 75 active_coverage symbols
    for i in range(75):
        sym = f"S{i:03d}"
        r = add_to_coverage("user1", sym, tier="active_coverage")
        assert r["ok"] is True, f"Failed to add {sym}: {r}"

    # 76th should be rejected
    r76 = add_to_coverage("user1", "OVRLMT", tier="active_coverage")
    assert r76["ok"] is False
    assert r76["slots_used"] == 75
    assert r76["slots_max"] == 75


# -----------------------------------------------------------------------
# 4. Coverage summary returns slot info
# -----------------------------------------------------------------------
def test_coverage_summary_returns_slot_info(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "investor")

    add_to_coverage("user1", "AAPL", tier="active_coverage")
    add_to_coverage("user1", "GOOG", tier="active_coverage")
    add_to_coverage("user1", "MSFT", tier="discovery")

    summary = get_coverage_summary("user1")
    assert summary["ok"] is True
    assert summary["slots_used"] == 2
    assert summary["slots_max"] == 75
    assert summary["plan_tier"] in ("investor", "pro")  # investor maps to pro in 2-tier model
    assert len(summary["coverage"]) == 3  # 2 active + 1 discovery


# -----------------------------------------------------------------------
# 5. Batch tier lookup
# -----------------------------------------------------------------------
def test_coverage_tiers_batch(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "investor")

    add_to_coverage("user1", "AAPL", tier="active_coverage")
    add_to_coverage("user1", "GOOG", tier="watching")
    add_to_coverage("user1", "AMZN", tier="discovery")

    result = get_coverage_tiers_batch("user1", ["AAPL", "GOOG", "AMZN", "TSLA"])
    assert result["AAPL"] == "active_coverage"
    assert result["GOOG"] == "watching"
    assert result["AMZN"] == "discovery"
    assert result["TSLA"] is None


# -----------------------------------------------------------------------
# 6. add_to_coverage returns slot info on success
# -----------------------------------------------------------------------
def test_add_returns_slot_info_on_success(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "investor")

    r = add_to_coverage("user1", "AAPL", tier="active_coverage")
    assert r["ok"] is True
    assert r["slots_used"] == 1
    assert r["slots_max"] == 75


# -----------------------------------------------------------------------
# 7. Downgrading tier frees slot
# -----------------------------------------------------------------------
def test_downgrade_frees_slot(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "investor")

    # Fill 75 slots
    for i in range(75):
        add_to_coverage("user1", f"SYM{i:02d}", tier="active_coverage")

    # Can't add more
    r = add_to_coverage("user1", "NEW1", tier="active_coverage")
    assert r["ok"] is False

    # Downgrade one to watching
    dr = set_tier("user1", "SYM00", new_tier="watching")
    assert dr["ok"] is True
    assert dr["slots_used"] == 74
    assert dr["slots_max"] == 75

    # Now can add one more
    r2 = add_to_coverage("user1", "NEW1", tier="active_coverage")
    assert r2["ok"] is True
    assert r2["slots_used"] == 75


# -----------------------------------------------------------------------
# 8. Enforcement disabled uses global cap
# -----------------------------------------------------------------------
def test_enforcement_disabled_uses_global_cap(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.coverage_manager.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.coverage_manager.COVERAGE_PLAN_ENFORCEMENT", False)
    monkeypatch.setattr("app.engines.coverage_manager.MAX_ACTIVE_COVERAGE", 5)

    # Can add up to 5 without plan checks
    for i in range(5):
        r = add_to_coverage("user1", f"S{i}", tier="active_coverage")
        assert r["ok"] is True

    # 6th blocked by global cap
    r6 = add_to_coverage("user1", "S5", tier="active_coverage")
    assert r6["ok"] is False
    assert r6["slots_max"] == 5


# -----------------------------------------------------------------------
# 9. Removing from coverage frees slot
# -----------------------------------------------------------------------
def test_remove_frees_slot(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "investor")

    # Fill 30 slots
    for i in range(30):
        add_to_coverage("user1", f"SYM{i:02d}", tier="active_coverage")

    # Remove one
    rm = remove_from_coverage("user1", "SYM00")
    assert rm["ok"] is True

    # Now can add
    r = add_to_coverage("user1", "FRESH", tier="active_coverage")
    assert r["ok"] is True
    assert r["slots_used"] == 30


# -----------------------------------------------------------------------
# 10. Cancelled subscription treated as starter (0 slots)
# -----------------------------------------------------------------------
def test_cancelled_subscription_treated_as_starter(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "investor", status="cancelled")

    r = add_to_coverage("user1", "AAPL", tier="active_coverage")
    assert r["ok"] is False
    assert r["slots_max"] == 0


# -----------------------------------------------------------------------
# 11. set_tier promotion respects cap
# -----------------------------------------------------------------------
def test_set_tier_promotion_respects_cap(db_engine, monkeypatch):
    _patch_engine_and_plan(monkeypatch, db_engine, "starter")

    # Add as discovery
    add_to_coverage("user1", "AAPL", tier="discovery")

    # Promote to active_coverage — starter has 0 slots
    r = set_tier("user1", "AAPL", new_tier="active_coverage")
    assert r["ok"] is False
    assert r["slots_max"] == 0
