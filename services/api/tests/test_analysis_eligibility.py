"""Tests for analysis_eligibility.py — single source of truth for which
symbols get Lead Analyst analysis (nightly scheduler) + click-to-trigger
policy (Pro/Starter quota)."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    # universe_scores may not be in the migration set on all paths — ensure
    # the minimum viable schema exists so seed helpers below work.
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS universe_scores (
                symbol TEXT,
                region TEXT,
                run_ts TEXT,
                score_composite REAL,
                view TEXT
            )
        """))
    return eng


def _seed_user(conn, user_id: str, plan_tier: str, status: str = "active"):
    conn.execute(text(
        "INSERT OR IGNORE INTO user_subscriptions (user_id, plan_tier, status) "
        "VALUES (:uid, :tier, :status)"
    ), {"uid": user_id, "tier": plan_tier, "status": status})


def _seed_holdings(conn, user_id: str, symbols: list[str]):
    for sym in symbols:
        conn.execute(text(
            "INSERT INTO portfolio_positions "
            "(user_id, account_id, symbol, qty, mkt_value) "
            "VALUES (:uid, 'acct1', :sym, 10, 1000)"
        ), {"uid": user_id, "sym": sym})


def _seed_universe_scores(conn, symbols_scores: list[tuple[str, float]],
                           region: str = "us",
                           run_ts: str = "2026-04-17 00:00:00"):
    """Seed universe_scores with (symbol, score_composite) pairs."""
    for sym, score in symbols_scores:
        conn.execute(text(
            "INSERT INTO universe_scores "
            "(symbol, region, run_ts, score_composite) "
            "VALUES (:sym, :region, :rt, :score)"
        ), {"sym": sym, "region": region, "rt": run_ts, "score": score})


# ---------------------------------------------------------------------------
# get_analysis_eligible_symbols — the scheduler's source of truth
# ---------------------------------------------------------------------------


def test_pro_holdings_included(db_engine, monkeypatch):
    """Pro user holdings should appear in the eligible list."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_user(conn, "pro1", "pro")
        _seed_holdings(conn, "pro1", ["AAPL", "MSFT", "GOOG"])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = set(get_analysis_eligible_symbols(region="us"))
    assert {"AAPL", "MSFT", "GOOG"} <= eligible


def test_starter_holdings_excluded(db_engine, monkeypatch):
    """Starter user holdings should NOT appear — Pro-only coverage."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_user(conn, "starter1", "starter")
        _seed_holdings(conn, "starter1", ["TSLA"])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = set(get_analysis_eligible_symbols(region="us"))
    assert "TSLA" not in eligible


def test_top_n_from_universe_scores(db_engine, monkeypatch):
    """Top N opportunities come from universe_scores ordered by score_composite DESC."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.analysis_eligibility.ANALYSIS_OPPORTUNITIES_TOP_N", 5)
    with db_engine.begin() as conn:
        _seed_universe_scores(conn, [(f"SYM{i}", 100 - i) for i in range(10)])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = set(get_analysis_eligible_symbols(region="us"))
    # Top 5 by score
    assert {"SYM0", "SYM1", "SYM2", "SYM3", "SYM4"} <= eligible
    # Bottom ones excluded
    assert "SYM9" not in eligible


def test_union_of_holdings_and_opportunities(db_engine, monkeypatch):
    """Eligible set is the union — holdings AND screener top-N together."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_user(conn, "pro1", "pro")
        _seed_holdings(conn, "pro1", ["RARE"])  # Not in screener
        _seed_universe_scores(conn, [("POPULAR", 99)])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = set(get_analysis_eligible_symbols(region="us"))
    assert "RARE" in eligible
    assert "POPULAR" in eligible


def test_deduplicates_overlap(db_engine, monkeypatch):
    """A symbol held by a Pro user AND in screener appears once, not twice."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_user(conn, "pro1", "pro")
        _seed_holdings(conn, "pro1", ["AAPL"])
        _seed_universe_scores(conn, [("AAPL", 95)])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = get_analysis_eligible_symbols(region="us")
    assert eligible.count("AAPL") == 1


def test_empty_db_returns_empty_list(db_engine, monkeypatch):
    """Empty DB returns empty list, not None or error."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    assert get_analysis_eligible_symbols(region="us") == []


def test_trialing_pro_eligible(db_engine, monkeypatch):
    """A Pro user in 'trialing' status should still have holdings eligible."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_user(conn, "trial1", "pro", status="trialing")
        _seed_holdings(conn, "trial1", ["TRIAL_SYM"])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    assert "TRIAL_SYM" in get_analysis_eligible_symbols(region="us")


def test_cancelled_pro_not_eligible(db_engine, monkeypatch):
    """Cancelled Pro subscription → holdings no longer eligible."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_user(conn, "cancelled1", "pro", status="cancelled")
        _seed_holdings(conn, "cancelled1", ["CANCEL_SYM"])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    assert "CANCEL_SYM" not in get_analysis_eligible_symbols(region="us")


def test_result_is_sorted_list(db_engine, monkeypatch):
    """Returns a sorted list (deterministic ordering for batch chunking)."""
    monkeypatch.setattr("app.engines.analysis_eligibility.get_engine", lambda: db_engine)
    with db_engine.begin() as conn:
        _seed_user(conn, "pro1", "pro")
        _seed_holdings(conn, "pro1", ["ZZZZ", "AAAA", "MMMM"])

    from app.engines.analysis_eligibility import get_analysis_eligible_symbols
    eligible = get_analysis_eligible_symbols(region="us")
    assert eligible == sorted(eligible)


# ---------------------------------------------------------------------------
# ensure_analysis_for_click — Pro/Starter policy on click
# ---------------------------------------------------------------------------


def test_click_returns_ready_on_cache_hit(db_engine, monkeypatch):
    """When cached analysis exists, return 'ready' without enqueueing."""
    monkeypatch.setattr("app.engines.analyst.get_research",
                        lambda symbol, region, user_id: {"symbol": symbol, "thesis": "stub"})
    # Should never need these because cache hit short-circuits
    monkeypatch.setattr("app.engines.billing.is_plan_at_least",
                        lambda u, t: (_ for _ in ()).throw(AssertionError("tier check not needed")))

    from app.engines.analysis_eligibility import ensure_analysis_for_click
    result = ensure_analysis_for_click("user1", "AAPL")
    assert result == {"status": "ready", "cached": True}


def test_force_refresh_bypasses_cache_and_enqueues_current_engine(db_engine, monkeypatch):
    """Explicit reanalysis should enqueue the symbol engine even when a cached read exists."""
    monkeypatch.setattr("app.engines.analyst.get_research",
                        lambda symbol, region, user_id: {"symbol": symbol, "thesis": "cached"})
    monkeypatch.setattr("app.engines.billing.is_plan_at_least",
                        lambda u, t: True)

    submitted = {}
    class _FakeState:
        run_id = "run-force"
    def _submit(*, job_name, fn, payload, max_attempts=2, idempotency_key=None):
        submitted["job_name"] = job_name
        submitted["payload"] = payload
        submitted["idempotency_key"] = idempotency_key
        return _FakeState()
    monkeypatch.setattr("app.workers.durable_jobs.queue.submit", _submit)

    from app.engines.analysis_eligibility import ensure_analysis_for_click
    result = ensure_analysis_for_click("pro1", "TSM", force=True)
    assert result["status"] == "pending"
    assert result["forced"] is True
    assert submitted["job_name"] == "xe.symbol"
    assert submitted["payload"] == {"user_id": "pro1", "symbol": "TSM", "region": "us", "force": True}
    assert submitted["idempotency_key"].startswith("xe-force:pro1:TSM:us:")


def test_click_pro_enqueues_on_miss(db_engine, monkeypatch):
    """Pro user + no cached data → enqueue and return 'pending'."""
    monkeypatch.setattr("app.engines.analyst.get_research",
                        lambda symbol, region, user_id: None)
    monkeypatch.setattr("app.engines.billing.is_plan_at_least",
                        lambda u, t: True)

    submitted = {}
    class _FakeState:
        run_id = "run-123"
    def _submit(*, job_name, fn, payload, max_attempts=2, idempotency_key=None):
        submitted["job_name"] = job_name
        submitted["fn_ref"] = fn
        submitted["payload"] = payload
        return _FakeState()
    monkeypatch.setattr("app.workers.durable_jobs.queue.submit", _submit)

    from app.engines.analysis_eligibility import ensure_analysis_for_click
    result = ensure_analysis_for_click("pro1", "MSFT")
    assert result["status"] == "pending"
    assert result["enqueued"] is True
    assert result["run_id"] == "run-123"
    assert submitted["job_name"] == "xe.symbol"
    assert submitted["payload"]["symbol"] == "MSFT"


def test_click_starter_blocked_when_quota_exhausted(db_engine, monkeypatch):
    """Starter over quota + no cache → 'blocked' with starter_quota reason,
    no enqueue, no counter increment."""
    monkeypatch.setattr("app.engines.analyst.get_research",
                        lambda symbol, region, user_id: None)
    monkeypatch.setattr("app.engines.billing.is_plan_at_least",
                        lambda u, t: False)
    monkeypatch.setattr("app.engines.usage_tracker.check_limit",
                        lambda u, f: {"allowed": False, "used": 1, "limit": 1})

    incremented = {"count": 0}
    monkeypatch.setattr("app.engines.usage_tracker.increment",
                        lambda u, f: incremented.__setitem__("count", incremented["count"] + 1))
    submit_called = {"count": 0}
    monkeypatch.setattr("app.workers.durable_jobs.queue.submit",
                        lambda **kwargs: submit_called.__setitem__("count", submit_called["count"] + 1))

    from app.engines.analysis_eligibility import ensure_analysis_for_click
    result = ensure_analysis_for_click("starter1", "TSLA")
    assert result["status"] == "blocked"
    assert result["reason"] == "starter_quota"
    assert result.get("used") == 1
    assert result.get("limit") == 1
    # Critical: no counter bump, no enqueue
    assert incremented["count"] == 0
    assert submit_called["count"] == 0


def test_click_starter_allowed_increments_and_enqueues(db_engine, monkeypatch):
    """Starter with quota available + cache miss → counter bumps, job enqueues."""
    monkeypatch.setattr("app.engines.analyst.get_research",
                        lambda symbol, region, user_id: None)
    monkeypatch.setattr("app.engines.billing.is_plan_at_least",
                        lambda u, t: False)
    monkeypatch.setattr("app.engines.usage_tracker.check_limit",
                        lambda u, f: {"allowed": True, "used": 0, "limit": 1})

    incremented = []
    monkeypatch.setattr("app.engines.usage_tracker.increment",
                        lambda u, f: incremented.append((u, f)))

    class _FakeState:
        run_id = "run-456"
    submitted = []
    monkeypatch.setattr("app.workers.durable_jobs.queue.submit",
                        lambda *, job_name, fn, payload, max_attempts=2, idempotency_key=None:
                            (submitted.append((job_name, payload["symbol"])), _FakeState())[1])

    from app.engines.analysis_eligibility import ensure_analysis_for_click
    result = ensure_analysis_for_click("starter1", "NVDA")
    assert result["status"] == "pending"
    assert result["enqueued"] is True
    assert incremented == [("starter1", "research")]
    assert submitted == [("xe.symbol", "NVDA")]


def test_click_starter_cached_view_is_free(db_engine, monkeypatch):
    """Starter over quota BUT data is cached → returns ready, counter untouched.
    Critical: viewing previously-analyzed symbols never costs the Starter their
    daily quota."""
    monkeypatch.setattr("app.engines.analyst.get_research",
                        lambda symbol, region, user_id: {"symbol": symbol})
    monkeypatch.setattr("app.engines.billing.is_plan_at_least",
                        lambda u, t: False)

    # Pretend quota is exhausted — must NOT matter because cache hit short-circuits
    check_called = {"count": 0}
    def _check(u, f):
        check_called["count"] += 1
        return {"allowed": False, "used": 1, "limit": 1}
    monkeypatch.setattr("app.engines.usage_tracker.check_limit", _check)

    from app.engines.analysis_eligibility import ensure_analysis_for_click
    result = ensure_analysis_for_click("starter1", "AAPL")
    assert result == {"status": "ready", "cached": True}
    assert check_called["count"] == 0  # quota check never happened


def test_click_rejects_invalid_symbol(monkeypatch):
    """Empty / whitespace symbol returns blocked without hitting any DB."""
    from app.engines.analysis_eligibility import ensure_analysis_for_click
    for bad in ("", "   ", None):
        result = ensure_analysis_for_click("user1", bad or "")
        assert result["status"] == "blocked"
        assert result["reason"] == "invalid_symbol"
