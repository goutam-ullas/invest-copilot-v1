# services/api/tests/test_theme_cascade.py
"""Phase 5 — theme cascade engine tests.

Covers:
- _validate_themes / _validate_edges enum + range rules
- _slugify
- identify_active_themes happy path + reject malformed
- trace_cascade happy path + reject malformed
- refresh_theme_cascade with force_themes (skip identification)
- Persistence + idempotent upsert (theme + edge tables)
- Disabled-flag short-circuit
- themes_touching_industry / industries_touched_by_theme read paths
- Migration creates expected schema
"""
from __future__ import annotations

import importlib

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def eng(tmp_path):
    db = tmp_path / "test.db"
    e = create_engine(f"sqlite:///{db}")
    with e.connect() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS analyst_research (id INTEGER PRIMARY KEY, symbol TEXT)"
        ))
        conn.commit()
    run_migrations(engine=e)
    return e


def _reload_tc(monkeypatch, *, enabled: bool, eng, budget_usd: float | None = None):
    monkeypatch.setenv("THEME_CASCADE_ENABLED", "1" if enabled else "0")
    if budget_usd is not None:
        monkeypatch.setenv("THEME_CASCADE_QUARTERLY_BUDGET_USD", str(budget_usd))
    import app.engines.theme_cascade as tc
    importlib.reload(tc)
    monkeypatch.setattr(tc, "THEME_CASCADE_ENABLED", enabled)
    if budget_usd is not None:
        monkeypatch.setattr(tc, "THEME_CASCADE_QUARTERLY_BUDGET_USD", float(budget_usd))
    import app.db as db
    monkeypatch.setattr(db, "get_engine", lambda: eng)
    return tc


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------


def _valid_themes(n: int = 5) -> list[dict]:
    return [
        {
            "theme_name": f"Theme {i}",
            "description": f"This is a thorough description of theme {i} that exceeds 30 chars.",
            "maturity": "accelerating",
            "time_horizon_months": 18,
            "confidence": 0.7,
        }
        for i in range(n)
    ]


def _valid_edges(n: int = 3) -> list[dict]:
    return [
        {
            "industry": f"Industry {i}",
            "hop_distance": (i % 3) + 1,
            "direction": "positive",
            "magnitude": 0.6,
            "rationale": f"Direct exposure rationale for industry {i} (long enough).",
        }
        for i in range(n)
    ]


def test_validate_themes_happy_path():
    from app.engines.theme_cascade import _validate_themes
    cleaned, err = _validate_themes(_valid_themes(5))
    assert err is None
    assert len(cleaned) == 5


def test_validate_themes_rejects_short_count():
    from app.engines.theme_cascade import _validate_themes
    cleaned, err = _validate_themes(_valid_themes(2))
    assert cleaned is None and "themes_count_out_of_range" in err


def test_validate_themes_rejects_bad_maturity():
    from app.engines.theme_cascade import _validate_themes
    bad = _valid_themes(5)
    bad[0]["maturity"] = "explosive"
    cleaned, err = _validate_themes(bad)
    assert cleaned is None and "maturity_invalid" in err


def test_validate_themes_rejects_horizon_out_of_range():
    from app.engines.theme_cascade import _validate_themes
    bad = _valid_themes(5)
    bad[0]["time_horizon_months"] = 60
    cleaned, err = _validate_themes(bad)
    assert cleaned is None and "horizon_out_of_range" in err


def test_validate_edges_dedupe_by_industry_hop():
    from app.engines.theme_cascade import _validate_edges
    bad = _valid_edges(3)
    bad[0] = {**bad[0], "industry": "Banks", "hop_distance": 1}
    bad[1] = {**bad[1], "industry": "Banks", "hop_distance": 1}  # duplicate
    cleaned, err = _validate_edges(bad)
    assert cleaned is None and "duplicate" in err


def test_validate_edges_allows_same_industry_diff_hops():
    from app.engines.theme_cascade import _validate_edges
    edges = _valid_edges(3)
    edges[0] = {**edges[0], "industry": "Banks", "hop_distance": 1}
    edges[1] = {**edges[1], "industry": "Banks", "hop_distance": 2}
    edges[2] = {**edges[2], "industry": "Banks", "hop_distance": 3}
    cleaned, err = _validate_edges(edges)
    assert err is None
    assert len(cleaned) == 3


def test_slugify():
    from app.engines.theme_cascade import _slugify
    assert _slugify("Generative AI infrastructure capex") == "generative_ai_infrastructure_capex"
    assert _slugify("GLP-1 obesity TAM") == "glp_1_obesity_tam"
    assert _slugify("...") == "theme"


# ---------------------------------------------------------------------------
# LLM mocks
# ---------------------------------------------------------------------------


class _FakeUsage:
    def __init__(self, in_t=2000, out_t=400):
        self.input_tokens = in_t
        self.output_tokens = out_t
        self.cache_read_input_tokens = 0
        self.cache_creation_input_tokens = 0


class _FakeBlock:
    def __init__(self, payload):
        self.type = "tool_use"
        self.input = payload


class _FakeResponse:
    def __init__(self, payload, usage):
        self.content = [_FakeBlock(payload)]
        self.usage = usage


class _FakeMessages:
    """Returns different payloads based on tool_choice in the request.

    The orchestrator makes 1 identify call + N trace calls — we route
    on the tool_choice name.
    """
    def __init__(self, ident_payload, trace_payload, usage):
        self._ident = ident_payload
        self._trace = trace_payload
        self._u = usage

    def create(self, **kwargs):
        choice = (kwargs.get("tool_choice") or {}).get("name")
        payload = self._ident if choice == "submit_theme_identification" else self._trace
        return _FakeResponse(payload, self._u)


class _FakeClient:
    def __init__(self, ident_payload, trace_payload, usage=None):
        self.messages = _FakeMessages(ident_payload, trace_payload, usage or _FakeUsage())


# ---------------------------------------------------------------------------
# identify + trace happy paths
# ---------------------------------------------------------------------------


def test_identify_active_themes_happy(monkeypatch, eng):
    tc = _reload_tc(monkeypatch, enabled=True, eng=eng)
    client = _FakeClient(
        ident_payload={"themes": _valid_themes(6)},
        trace_payload={"edges": _valid_edges(3)},
    )
    out = tc.identify_active_themes({"macro": {}}, client=client)
    assert out["ok"] is True
    assert len(out["themes"]) == 6


def test_identify_rejects_malformed(monkeypatch, eng):
    tc = _reload_tc(monkeypatch, enabled=True, eng=eng)
    bad = _valid_themes(5)
    bad[0]["maturity"] = "INVALID"
    client = _FakeClient(
        ident_payload={"themes": bad},
        trace_payload={"edges": _valid_edges(3)},
    )
    out = tc.identify_active_themes({"macro": {}}, client=client)
    assert out["ok"] is False
    assert "schema_invalid" in out["reason"]


def test_trace_cascade_happy(monkeypatch, eng):
    tc = _reload_tc(monkeypatch, enabled=True, eng=eng)
    client = _FakeClient(
        ident_payload={"themes": _valid_themes(5)},
        trace_payload={"edges": _valid_edges(4)},
    )
    out = tc.trace_cascade(
        {"theme_name": "AI capex", "description": "...", "maturity": "accelerating",
         "time_horizon_months": 24},
        snapshot={"industries": []},
        client=client,
    )
    assert out["ok"] is True
    assert len(out["edges"]) == 4


def test_trace_rejects_invalid_hop(monkeypatch, eng):
    tc = _reload_tc(monkeypatch, enabled=True, eng=eng)
    bad = _valid_edges(3)
    bad[0]["hop_distance"] = 5
    client = _FakeClient(
        ident_payload={"themes": _valid_themes(5)},
        trace_payload={"edges": bad},
    )
    out = tc.trace_cascade({"theme_name": "X", "description": "..."},
                           snapshot={}, client=client)
    assert out["ok"] is False and "schema_invalid" in out["reason"]


# ---------------------------------------------------------------------------
# Refresh orchestrator
# ---------------------------------------------------------------------------


def test_refresh_theme_cascade_with_force_themes(monkeypatch, eng):
    tc = _reload_tc(monkeypatch, enabled=True, eng=eng)
    forced = _valid_themes(3)
    client = _FakeClient(
        ident_payload={"themes": forced},  # not used because force_themes
        trace_payload={"edges": _valid_edges(2)},
    )
    res = tc.refresh_theme_cascade(force_themes=forced, client=client)
    assert res["ok"] is True
    assert res["themes_succeeded"] == 3
    assert res["edges_written"] == 6  # 3 themes × 2 edges
    with eng.connect() as conn:
        tc_count = int(conn.execute(text("SELECT COUNT(*) FROM theme_cascade")).scalar() or 0)
        edge_count = int(conn.execute(text("SELECT COUNT(*) FROM theme_industry_impact")).scalar() or 0)
    assert tc_count == 3
    assert edge_count == 6


def test_refresh_idempotent_upsert(monkeypatch, eng):
    tc = _reload_tc(monkeypatch, enabled=True, eng=eng)
    forced = _valid_themes(2)
    client = _FakeClient(
        ident_payload={"themes": forced},
        trace_payload={"edges": _valid_edges(2)},
    )
    tc.refresh_theme_cascade(force_themes=forced, client=client)
    tc.refresh_theme_cascade(force_themes=forced, client=client)
    with eng.connect() as conn:
        tc_count = int(conn.execute(text("SELECT COUNT(*) FROM theme_cascade")).scalar() or 0)
        edge_count = int(conn.execute(text("SELECT COUNT(*) FROM theme_industry_impact")).scalar() or 0)
    assert tc_count == 2
    assert edge_count == 4  # PK collision triggers UPDATE, not INSERT


def test_disabled_flag_short_circuits(monkeypatch, eng):
    tc = _reload_tc(monkeypatch, enabled=False, eng=eng)
    res = tc.refresh_theme_cascade()
    assert res["ok"] is True
    assert res["skipped"] is True
    assert res["reason"] == "feature_disabled"


# ---------------------------------------------------------------------------
# Graph helpers
# ---------------------------------------------------------------------------


def test_themes_touching_industry(monkeypatch, eng):
    tc = _reload_tc(monkeypatch, enabled=True, eng=eng)
    forced = _valid_themes(2)
    edges_for_first = [
        {"industry": "Semiconductors & Semiconductor Equipment", "hop_distance": 1,
         "direction": "positive", "magnitude": 0.9,
         "rationale": "Direct AI capex exposure for semis fabs and tools."},
        {"industry": "Utilities", "hop_distance": 2,
         "direction": "positive", "magnitude": 0.5,
         "rationale": "Datacenter power demand drives utility revenue."},
    ]
    edges_for_second = [
        {"industry": "Semiconductors & Semiconductor Equipment", "hop_distance": 2,
         "direction": "positive", "magnitude": 0.4,
         "rationale": "Second-order exposure via reshoring CHIPS Act buildout."},
    ]

    # Use a custom client that emits different edges per call.
    counter = {"i": 0}

    class _RoutedMessages:
        def create(self, **kwargs):
            choice = (kwargs.get("tool_choice") or {}).get("name")
            if choice == "submit_theme_identification":
                return _FakeResponse({"themes": forced}, _FakeUsage())
            counter["i"] += 1
            payload = {"edges": edges_for_first if counter["i"] == 1 else edges_for_second}
            return _FakeResponse(payload, _FakeUsage())

    class _RoutedClient:
        def __init__(self):
            self.messages = _RoutedMessages()

    res = tc.refresh_theme_cascade(force_themes=forced, client=_RoutedClient())
    assert res["themes_succeeded"] == 2

    from app.engines.theme_cascade_graph import (
        themes_touching_industry,
        industries_touched_by_theme,
    )
    out = themes_touching_industry("Semiconductors & Semiconductor Equipment", limit=5)
    assert len(out) == 2  # both themes touch semis
    # Sort: hop=1 first, hop=2 second.
    assert out[0]["hop_distance"] == 1
    assert out[1]["hop_distance"] == 2

    # Reverse direction — first theme touches 2 industries.
    industries = industries_touched_by_theme(out[0]["theme_slug"])
    assert {i["industry"] for i in industries} == {
        "Semiconductors & Semiconductor Equipment", "Utilities",
    }


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def test_load_snapshot_uses_savepoints(monkeypatch, eng):
    """If one of the 3 snapshot sub-queries fails (e.g. industry_outlook
    table dropped), the others must still run thanks to savepoint isolation."""
    from app.engines.theme_cascade import _load_snapshot

    # Seed macro_outlook + sector_strategy so two of three reads have data.
    with eng.connect() as conn:
        conn.execute(text("""
            INSERT INTO macro_outlook
              (as_of_date, indicator, horizon, value, source)
            VALUES ('2026-05-01', 'fed_funds', 'spot', 5.0, 'fred')
        """))
        conn.execute(text("""
            INSERT INTO sector_strategy
              (as_of_date, sector, composite_score, macro_fit_score,
               cycle_fit_score, industry_aggregate_score, recommendation,
               inputs_json)
            VALUES ('2026-05-01', 'Energy', 0.4, 0.3, 0.2, 0.5, 'overweight', '{}')
        """))
        # Drop industry_outlook to force the middle sub-query to fail.
        conn.execute(text("DROP TABLE industry_outlook"))
        conn.commit()

    with eng.connect() as conn:
        snap = _load_snapshot(conn)

    assert snap["macro"], "macro sub-query should still have run"
    assert snap["industries"] == [], "industries sub-query failed and got rolled back"
    assert any(s["sector"] == "Energy" for s in snap["sectors"]), \
        "sectors sub-query should still have run after industries failed"


def test_theme_cascade_schema(eng):
    with eng.connect() as conn:
        for tbl in ("theme_cascade", "theme_industry_impact"):
            row = conn.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=:n"
            ), {"n": tbl}).first()
            assert row is not None, f"missing table: {tbl}"
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(theme_cascade)")).fetchall()}
        for c in ("as_of_date", "theme_slug", "theme_name", "maturity",
                  "time_horizon_months", "confidence", "sources_json",
                  "sonnet_cost_usd"):
            assert c in cols, f"theme_cascade missing column: {c}"
        edge_cols = {r[1] for r in conn.execute(text("PRAGMA table_info(theme_industry_impact)")).fetchall()}
        for c in ("as_of_date", "theme_slug", "industry", "hop_distance",
                  "direction", "magnitude", "rationale"):
            assert c in edge_cols, f"theme_industry_impact missing column: {c}"
