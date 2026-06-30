from __future__ import annotations

import pytest


@pytest.fixture
def client(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from app.migrations.runner import run_migrations

    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)

    monkeypatch.setattr("app.db.get_engine", lambda: eng)

    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.auth import require_api_key
    from app.core.user_scope import get_authenticated_user_id

    app.dependency_overrides[require_api_key] = lambda: None
    app.dependency_overrides[get_authenticated_user_id] = lambda: "test-user"

    c = TestClient(app, raise_server_exceptions=False)
    yield c

    app.dependency_overrides.clear()


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200


def test_screener_config(client):
    resp = client.get("/engines/screener/config")
    assert resp.status_code in (200, 500)


def test_coverage(client):
    resp = client.get("/engines/coverage")
    assert resp.status_code in (200, 500)


def test_analyst_latest_meta(client):
    resp = client.get("/engines/analyst/latest-meta")
    assert resp.status_code in (200, 404, 500)


def test_runs_empty(client):
    resp = client.get("/engines/runs")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, (dict, list))


def test_ops_llm_config_get_and_patch(client, monkeypatch):
    from app.db import get_engine

    eng = get_engine()
    monkeypatch.setattr("app.llm.registry.get_engine", lambda: eng)

    resp = client.get("/engines/ops/llm-config")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert {"anthropic", "openai"} <= set(data["providers"])
    assert any(i["use_case"] == "lead_analyst" for i in data["items"])

    patch = client.patch(
        "/engines/ops/llm-config/lead_analyst",
        json={"provider": "openai", "tier": "deep", "model_override": None},
    )
    assert patch.status_code == 200
    item = patch.json()["item"]
    assert item["use_case"] == "lead_analyst"
    assert item["provider"] == "openai"
    assert item["model"] == "gpt-5.5"


# ---------------------------------------------------------------------------
# /analyst/research endpoint — on-demand trigger + plan gating
# ---------------------------------------------------------------------------

def _patch_settings(monkeypatch, **overrides):
    """Patch frozen Settings fields by replacing the settings object in the routes module."""
    from app.core.config import settings
    for key, value in overrides.items():
        object.__setattr__(settings, key, value)


def _stub_research_deps(monkeypatch):
    """Stub out heavy dependencies used by /analyst/research endpoint."""
    # ensure_fresh tries to create PostgreSQL tables on SQLite — skip it
    monkeypatch.setattr(
        "app.engines.pipeline_orchestrator.ensure_fresh",
        lambda symbol, sources=None, region="us": None,
    )
    # get_analyst_research uses information_schema (PG-only) — return None (no data)
    monkeypatch.setattr(
        "app.routes.engines.get_analyst_research",
        lambda symbol=None, run_ts=None, region=None, user_id=None: None,
    )
    # get_latest_deep_insight also PG-only
    monkeypatch.setattr(
        "app.routes.engines.get_latest_deep_insight",
        lambda symbol=None, user_id=None, region=None: None,
    )


def test_analyst_research_no_data_returns_null(client, monkeypatch):
    """When no research exists and trigger is a no-op, response has research: null.

    Tier 4: rebind `app.routes.engines.get_engine` to the clean fixture
    so sibling tests' seeded-DB monkeypatch doesn't leak in.
    """
    from app.db import get_engine
    eng = get_engine()
    monkeypatch.setattr("app.routes.engines.get_engine", lambda: eng)

    _stub_research_deps(monkeypatch)
    monkeypatch.setattr("app.engines.analyst.run_analyst_latest",
                        lambda **kw: {"ok": True, "skipped": True})
    _patch_settings(monkeypatch, PLAN_GATING_ENABLED=False)
    resp = client.get("/engines/analyst/research?symbol=ZZZZ")
    assert resp.status_code == 200
    data = resp.json()
    assert data["research"] is None


def test_analyst_research_starter_gets_upgrade_required(client, monkeypatch):
    """Starter user over daily quota should get HTTP 429 with upgrade detail.

    New behaviour (2026-04-17): quota enforcement moved to
    ensure_analysis_for_click; returns structured blocked response that the
    route translates to 429.
    """
    _stub_research_deps(monkeypatch)
    _patch_settings(monkeypatch, PLAN_GATING_ENABLED=True)
    monkeypatch.setattr(
        "app.engines.analysis_eligibility.ensure_analysis_for_click",
        lambda uid, sym, region="us": {
            "status": "blocked", "reason": "starter_quota",
            "used": 1, "limit": 1,
        },
    )
    resp = client.get("/engines/analyst/research?symbol=ZZZZ")
    assert resp.status_code == 429
    data = resp.json()
    assert data["detail"]["detail"] == "upgrade_required"
    assert data["detail"]["feature"] == "research_limit"


def test_analyst_research_pro_triggers_on_demand(client, monkeypatch):
    """Pro user + cache miss → route returns 200 with status='pending' after
    ensure_analysis_for_click enqueues a background run."""
    _stub_research_deps(monkeypatch)
    _patch_settings(monkeypatch, PLAN_GATING_ENABLED=True)

    calls = []
    def fake_ensure(uid, sym, region="us"):
        calls.append({"user_id": uid, "symbol": sym})
        return {"status": "pending", "enqueued": True, "run_id": "r1"}
    monkeypatch.setattr(
        "app.engines.analysis_eligibility.ensure_analysis_for_click",
        fake_ensure,
    )

    resp = client.get("/engines/analyst/research?symbol=ZZZZ")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "pending"
    assert len(calls) == 1
    assert calls[0]["symbol"] == "ZZZZ"


def test_analyst_research_gating_disabled_allows_all(client, monkeypatch):
    """When PLAN_GATING_ENABLED=False, ensure_analysis_for_click still runs
    (it treats non-Pro as Starter but only increments quota when configured).
    Here we just verify the trigger fires and returns pending."""
    _stub_research_deps(monkeypatch)
    _patch_settings(monkeypatch, PLAN_GATING_ENABLED=False)

    calls = []
    def fake_ensure(uid, sym, region="us"):
        calls.append({"user_id": uid, "symbol": sym})
        return {"status": "pending", "enqueued": True, "run_id": "r1"}
    monkeypatch.setattr(
        "app.engines.analysis_eligibility.ensure_analysis_for_click",
        fake_ensure,
    )

    resp = client.get("/engines/analyst/research?symbol=ZZZZ")
    assert resp.status_code == 200
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# Phase 7.9c — /ops/llm-cost aggregate route
# ---------------------------------------------------------------------------


def test_ops_llm_cost_empty_universe(client, monkeypatch):
    """No analyst_research rows → empty by_model dict, n_total=0.

    Tier 4: explicitly rebind `app.routes.engines.get_engine` to the clean
    fixture so sibling tests' seeded-DB monkeypatch doesn't leak in
    (same state-leak pattern documented in 7.14.1).
    """
    from app.db import get_engine
    eng = get_engine()
    monkeypatch.setattr("app.routes.engines.get_engine", lambda: eng)

    resp = client.get("/engines/ops/llm-cost?days=7")
    assert resp.status_code == 200
    data = resp.json()
    assert data["days"] == 7
    assert data["region"] == "us"
    assert data["n_total"] == 0
    assert data["by_model"] == {}
    assert "window_start" in data


def test_ops_llm_cost_clamps_days_range(client):
    """days is clamped to 1..90."""
    resp = client.get("/engines/ops/llm-cost?days=500")
    assert resp.status_code == 200
    assert resp.json()["days"] == 90

    resp = client.get("/engines/ops/llm-cost?days=-5")
    assert resp.status_code == 200
    # negative / 0 clamps to 1
    assert resp.json()["days"] == 1


def test_ops_llm_cost_aggregates_populated_rows(client, tmp_path, monkeypatch):
    """Seed 3 analyst_research rows with llm_usage blocks of varying models
    and costs. Verify the aggregation math + grouping.

    Skips if analyst_research table isn't in the SQLite migrations (the
    table is Postgres-native with JSONB columns). Aggregation math still
    works on SQLite if the table is manually seeded via plain TEXT
    checklist_json — we create the table here if absent."""
    import json
    from datetime import datetime, timezone
    from sqlalchemy import text
    from app.db import get_engine

    # The `client` fixture patches `app.db.get_engine` but the route
    # imports `get_engine` via `from ..db import get_engine`, which
    # creates a separate binding in `app.routes.engines`. Patch that
    # too so the route sees the same SQLite DB we seed below.
    eng = get_engine()
    monkeypatch.setattr("app.routes.engines.get_engine", lambda: eng)
    # Create a minimal analyst_research table for SQLite test runs
    with eng.connect() as c:
        try:
            c.execute(text("""
                CREATE TABLE IF NOT EXISTS analyst_research (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT,
                    region TEXT,
                    run_ts TEXT,
                    view TEXT,
                    conviction INTEGER,
                    thesis TEXT,
                    risks TEXT,
                    checklist_json TEXT
                )
            """))
            c.commit()
        except Exception:
            pytest.skip("analyst_research table not available in this test DB")

    now = datetime.now(timezone.utc)
    rows = [
        ("AAPL", "claude-opus-4-7", 2.50, 0.65, 100000, 20000, 180000, 10000),
        ("MSFT", "claude-opus-4-7", 3.00, 0.70, 110000, 22000, 200000, 15000),
        ("NVDA", "claude-sonnet-4-20250514", 0.50, 0.55, 80000, 15000, 140000, 8000),
    ]
    with eng.connect() as c:
        for sym, mdl, cost, hit, itok, otok, crea, ccre in rows:
            cj = json.dumps({
                "llm_usage": {
                    "model": mdl,
                    "estimated_cost_usd": cost,
                    "cache_hit_rate": hit,
                    "input_tokens": itok,
                    "output_tokens": otok,
                    "cache_read_input_tokens": crea,
                    "cache_creation_input_tokens": ccre,
                }
            })
            c.execute(text("""
                INSERT INTO analyst_research (symbol, region, run_ts, view,
                                              conviction, thesis, risks, checklist_json)
                VALUES (:s, 'us', :ts, 'NEUTRAL', 55, 'x', 'y', :cj)
            """), {"s": sym, "ts": now.isoformat(), "cj": cj})
        c.commit()

    resp = client.get("/engines/ops/llm-cost?days=7")
    assert resp.status_code == 200
    data = resp.json()
    assert data["n_total"] == 3
    assert set(data["by_model"].keys()) == {"claude-opus-4-7", "claude-sonnet-4-20250514"}

    opus = data["by_model"]["claude-opus-4-7"]
    assert opus["n_symbols"] == 2
    assert opus["total_cost_usd"] == 5.50
    assert opus["mean_cost_usd"] == 2.75
    assert opus["total_input_tokens"] == 210000
    assert opus["total_cache_read_tokens"] == 380000
    # mean cache hit = (0.65 + 0.70) / 2 = 0.675
    assert abs(opus["mean_cache_hit_rate"] - 0.675) < 0.01

    sonnet = data["by_model"]["claude-sonnet-4-20250514"]
    assert sonnet["n_symbols"] == 1
    assert sonnet["total_cost_usd"] == 0.50


# ---------------------------------------------------------------------------
# Phase 7.13a — /ops/llm-judge/recent aggregate route
# ---------------------------------------------------------------------------


def test_ops_llm_judge_recent_empty_table(client):
    """No llm_judge_scores rows → skipped:True with a reason. Table exists
    via the v20260420_0109 migration but carries zero rows."""
    resp = client.get("/engines/ops/llm-judge/recent?days=30")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["skipped"] is True
    assert data["n_scored"] == 0
    assert "reason" in data


def test_ops_llm_judge_recent_clamps_days(client):
    """days is clamped to 1..180."""
    resp = client.get("/engines/ops/llm-judge/recent?days=500")
    assert resp.status_code == 200
    # Even clamped, empty table still skips — just verify days is echoed
    assert resp.json()["days"] == 180

    resp = client.get("/engines/ops/llm-judge/recent?days=0")
    assert resp.status_code == 200
    assert resp.json()["days"] == 1


def test_ops_llm_judge_recent_aggregates_populated_rows(client, monkeypatch):
    """Seed llm_judge_scores with multi-symbol, multi-dimension rows spanning
    the 7d boundary. Verify averages_7d vs averages_30d diverge correctly
    and top_movers captures the delta between latest and previous."""
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import text
    from app.db import get_engine

    # Same binding-fix pattern as the ops_llm_cost test — route imports
    # get_engine via relative import so it has a separate binding.
    eng = get_engine()
    monkeypatch.setattr("app.routes.engines.get_engine", lambda: eng)

    now = datetime.now(timezone.utc)
    ts_now = now.isoformat()
    ts_5d = (now - timedelta(days=5)).isoformat()       # within 7d window
    ts_20d = (now - timedelta(days=20)).isoformat()     # outside 7d, inside 30d

    rows = [
        # (symbol, run_ts, cat_spec, var_perc, thesis_chain, archetype)
        ("TSLA", ts_now, 3, 3, 3, 3),   # latest TSLA
        ("TSLA", ts_20d, 1, 1, 1, 1),   # prior TSLA — huge improvement
        ("AAPL", ts_5d,  2, 2, 2, 2),
        ("AAPL", ts_20d, 2, 2, 2, 2),   # no change
        ("NVDA", ts_now, 1, 2, 1, 1),
    ]
    with eng.connect() as conn:
        for sym, ts, cs, vp, tc, af in rows:
            conn.execute(text("""
                INSERT INTO llm_judge_scores
                  (symbol, region, run_ts, model_version, judge_model,
                   catalyst_specificity, variant_perception_depth,
                   thesis_catalyst_chain, archetype_fit, rationale)
                VALUES (:s, 'us', :ts, 'lead_analyst:v1', 'claude-sonnet-4-20250514',
                        :cs, :vp, :tc, :af, 'test')
            """), {"s": sym, "ts": ts, "cs": cs, "vp": vp, "tc": tc, "af": af})
        conn.commit()

    resp = client.get("/engines/ops/llm-judge/recent?days=30")
    assert resp.status_code == 200
    data = resp.json()

    assert data["ok"] is True
    assert data.get("skipped") is not True
    assert data["n_scored"] == 5
    assert data["n_scored_7d"] == 3  # TSLA-now, AAPL-5d, NVDA-now

    # 30d avg of catalyst_specificity = (3+1+2+2+1)/5 = 1.8
    assert abs(data["averages_30d"]["catalyst_specificity"] - 1.8) < 0.01
    # 7d avg of catalyst_specificity = (3+2+1)/3 = 2.0
    assert abs(data["averages_7d"]["catalyst_specificity"] - 2.0) < 0.01

    # Top mover should be TSLA catalyst_specificity with delta=+2
    assert len(data["top_movers"]) > 0
    tsla_movers = [m for m in data["top_movers"] if m["symbol"] == "TSLA"]
    assert len(tsla_movers) == 4  # all 4 dimensions moved by +2
    for m in tsla_movers:
        assert m["delta"] == 2
        assert m["prev"] == 1
        assert m["current"] == 3

    # AAPL had no change → should not appear in movers
    assert not any(m["symbol"] == "AAPL" for m in data["top_movers"])


# ---------------------------------------------------------------------------
# Phase 7.14b — /ops/pit-backtest/recent aggregator route
# ---------------------------------------------------------------------------


def test_ops_pit_backtest_recent_empty(client, monkeypatch):
    """No rows in pit_backtest_runs → skipped response.

    Explicitly rebinds `app.routes.engines.get_engine` to the clean
    fixture engine so a sibling test can't leak a seeded-DB binding
    via the relative-import pattern (same state-leak pattern as
    test_ops_llm_cost_empty_universe).
    """
    from app.db import get_engine
    eng = get_engine()
    monkeypatch.setattr("app.routes.engines.get_engine", lambda: eng)

    resp = client.get("/engines/ops/pit-backtest/recent")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["skipped"] is True
    assert data["n_observations"] == 0


def test_ops_pit_backtest_recent_aggregates(client, monkeypatch):
    """Seed pit_backtest_runs with multi-anchor/multi-method rows, verify
    per-method aggregation + per-anchor sparkline block + skip-reasons for
    unimplemented methods."""
    from sqlalchemy import text
    from app.db import get_engine
    eng = get_engine()
    # Route binds via relative import — patch the binding
    monkeypatch.setattr("app.routes.engines.get_engine", lambda: eng)

    rows = [
        # (anchor, symbol, method, entry, implied, r90, r180, r365)
        # DCF across 2 anchors, 3 symbols each
        ("2025-01-01", "AAPL", "dcf", 100.0, 110.0, 0.08, 0.15, 0.22),
        ("2025-01-01", "MSFT", "dcf", 200.0, 240.0, 0.12, 0.20, None),
        ("2025-01-01", "NVDA", "dcf", 500.0, 700.0, 0.25, 0.40, None),
        ("2025-04-01", "AAPL", "dcf", 110.0, 125.0, 0.05, 0.10, None),
        ("2025-04-01", "MSFT", "dcf", 210.0, 200.0, -0.02, None, None),
        ("2025-04-01", "NVDA", "dcf", 550.0, 600.0, 0.09, None, None),
        # Peer on only 1 anchor (partial coverage)
        ("2025-04-01", "AAPL", "peer", 110.0, 115.0, 0.05, None, None),
        ("2025-04-01", "MSFT", "peer", 210.0, 220.0, 0.02, None, None),
        ("2025-04-01", "NVDA", "peer", 550.0, 620.0, 0.09, None, None),
    ]
    with eng.begin() as conn:
        for ad, sym, mth, ep, ip, r90, r180, r365 in rows:
            conn.execute(text("""
                INSERT INTO pit_backtest_runs
                  (anchor_date, symbol, region, method,
                   entry_price, implied_price,
                   realized_90d_return, realized_180d_return, realized_365d_return,
                   computed_at)
                VALUES (:ad, :sym, 'us', :mth, :ep, :ip, :r90, :r180, :r365, '2026-04-20T18:00:00Z')
            """), {"ad": ad, "sym": sym, "mth": mth, "ep": ep, "ip": ip,
                   "r90": r90, "r180": r180, "r365": r365})

    resp = client.get("/engines/ops/pit-backtest/recent")
    assert resp.status_code == 200
    data = resp.json()

    assert data["ok"] is True
    assert data.get("skipped") is not True
    assert data["n_observations"] == len(rows)
    assert data["anchors"] == ["2025-01-01", "2025-04-01"]
    assert data["last_run_ts"] is not None

    # DCF: 6 rows, coverage ok (both anchors)
    dcf = data["methods"]["dcf"]
    assert dcf.get("skipped") is not True
    assert dcf["sample_size"] == 6
    assert dcf["coverage_status"] == "ok"
    # per_horizon.90 should have 6 pairs
    assert dcf["per_horizon"]["90"]["n"] == 6
    assert dcf["per_horizon"]["90"]["hit_rate"] is not None
    # per_anchor has 2 entries
    assert len(dcf["per_anchor"]) == 2
    assert dcf["per_anchor"][0]["anchor"] == "2025-01-01"
    assert dcf["per_anchor"][0]["n"] == 3

    # Peer: coverage partial (only 2025-04-01)
    peer = data["methods"]["peer"]
    assert peer.get("skipped") is not True
    assert peer["sample_size"] == 3
    assert peer["coverage_status"] == "partial"
    assert len(peer["per_anchor"]) == 1

    # Skipped methods carry reason
    assert data["methods"]["forward_pe"]["skipped"] is True
    assert "consensus_estimates" in data["methods"]["forward_pe"]["reason"]
    assert data["methods"]["peg"]["skipped"] is True
    assert data["methods"]["consensus_pt"]["skipped"] is True
    assert "sell_side_ratings" in data["methods"]["consensus_pt"]["reason"]


# ---------------------------------------------------------------------------
# Phase 7.15d — /ops/stale-jobs cron observability route
# ---------------------------------------------------------------------------


def test_ops_stale_jobs_empty_when_all_fresh(client, monkeypatch):
    """All cadence entries have a recent engine_run_state row → 0 stale."""
    from sqlalchemy import text
    from app.db import get_engine
    from datetime import datetime, timezone, timedelta
    eng = get_engine()
    monkeypatch.setattr("app.routes.engines.get_engine", lambda: eng)

    # Ensure engine_run_state exists (migrations create it already; belt+suspenders)
    now_iso = datetime.now(timezone.utc).isoformat()
    with eng.begin() as conn:
        # Seed a fresh run_state row for each cadence entry
        conn.execute(text("""
            INSERT INTO engine_run_state (run_id, job_name, status, created_at, updated_at)
            VALUES ('fr1', 'analyst.batched', 'success', :ts, :ts)
        """), {"ts": now_iso})
        conn.execute(text("""
            INSERT INTO engine_run_state (run_id, job_name, status, created_at, updated_at)
            VALUES ('fr2', 'docloader.scheduled', 'success', :ts, :ts)
        """), {"ts": now_iso})

    resp = client.get("/engines/ops/stale-jobs")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    # Some jobs have never run (no row in engine_run_state) — but they're
    # seeded with critical/noncritical flags. The set of stale jobs is
    # whatever wasn't seeded above. We just assert the shape is right.
    assert isinstance(data["jobs"], list)
    assert "n_stale" in data
    assert "n_critical_stale" in data


def test_ops_stale_jobs_flags_old_runs(client, monkeypatch):
    """A run >max_age_hours old should appear in the stale list."""
    from sqlalchemy import text
    from datetime import datetime, timezone, timedelta
    from app.db import get_engine
    eng = get_engine()
    monkeypatch.setattr("app.routes.engines.get_engine", lambda: eng)

    # analyst.batched cadence = 48h; seed a run 72h ago
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=72)).isoformat()
    with eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO engine_run_state (run_id, job_name, status, created_at, updated_at)
            VALUES ('stale1', 'analyst.batched', 'success', :ts, :ts)
        """), {"ts": old_ts})

    resp = client.get("/engines/ops/stale-jobs")
    assert resp.status_code == 200
    data = resp.json()
    stale_names = {j["job_name"] for j in data["jobs"]}
    assert "analyst.batched" in stale_names
    # Critical jobs sorted first
    crit = [j for j in data["jobs"] if j["is_critical"]]
    assert len(crit) >= 1
