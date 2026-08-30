"""S2 — the canonical reasoning-artifact contract.

The contract's whole value is that field names are fixed and tiering changes
PRESENCE, not NAMES. These tests pin both, plus the two normalizations that
exist because the current surfaces get them wrong (`view` vs `analyst_view`,
and `upside_pct` read from a place nothing writes it).
"""
import json

import pytest

from app.engines import reasoning_artifact as ra


def _row(**over):
    row = {
        "symbol": "nvda", "region": "us", "run_ts": "2026-07-20T12:00:00+00:00",
        "view": "POSITIVE", "conviction": 78, "valuation_rank": 82,
        "thesis": "Compute demand outruns supply.", "insight": None,
        "risks": "Customer concentration.", "why_now": "Post-print reset.",
        "upside_pct": None, "model_version": "lead_analyst:v1",
        "target_range": json.dumps({"target_base": 120.0, "target_low": 90.0,
                                    "target_high": 160.0, "expected": 118.0,
                                    "probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2}}),
        "price_snapshot": json.dumps({"price": 100.0}),
        "checklist_json": json.dumps({
            "variant_perception": "Street underrates networking attach.",
            "risk_reward_ratio": 2.4, "risk_reward_prob_weighted": 1.9,
            "time_to_catalyst_days": 45,
            "bull_cases": ["a", "b"], "bear_cases": ["c"], "base_cases": ["d"],
            "catalysts": ["earnings"], "primary_risk": "concentration",
            "falsifier": "attach rate < 30%",
            "scorecard": {"valuation": "NEGATIVE", "quality": "POSITIVE"},
            "methodology_used": ["dcf", "comps"],
            "citations": [{"source": "10-K"}],
        }),
        "thesis_json": None,
    }
    row.update(over)
    return row


# ── the fixed vocabulary ────────────────────────────────────────────────────

def test_maps_the_full_shape():
    a = ra.from_row(_row())
    assert a["schema_version"] == ra.ARTIFACT_SCHEMA_VERSION
    assert a["symbol"] == "NVDA"                      # normalized to upper
    assert a["verdict"] == {"view": "POSITIVE", "conviction": 78.0, "valuation_rank": 82.0}
    assert a["variant_perception"] == "Street underrates networking attach."
    assert a["targets"]["base"] == 120.0
    assert a["targets"]["expected"] == 118.0
    assert a["risk_reward"]["ratio"] == 2.4
    assert a["risk_reward"]["time_to_catalyst_days"] == 45
    assert a["cases"]["bull"] == ["a", "b"]
    assert a["cases"]["risks"] == ["Customer concentration."]
    assert a["scorecard"]["quality"] == "POSITIVE"
    # `methodology` is now VERIFIED — families that actually reached
    # per_scenario_method_prices, plus tool outputs evidencing work that
    # prices nothing. This fixture declares ["dcf","comps"] and prices
    # nothing, so the verified list is empty and the DECLARATION is carried
    # separately. Measured cause: TSM declared five methods while one was
    # priced, and this artifact is what the Brief renders.
    assert a["methodology"] == []
    assert a["methodology_declared"] == ["dcf", "comps"]
    assert a["truncated"] is False


def test_verdict_uses_one_name_regardless_of_source_column():
    """`analyst_research` calls it `view`, `analyst_rankings` calls it
    `analyst_view`. Reading a row from either must yield `verdict.view` —
    the divergence that currently blanks the Starter research card."""
    assert ra.from_row(_row())["verdict"]["view"] == "POSITIVE"
    rankings_style = _row(view=None)
    rankings_style["analyst_view"] = "NEGATIVE"
    assert ra.from_row(rankings_style)["verdict"]["view"] == "NEGATIVE"


def test_upside_is_derived_when_the_column_is_empty():
    """The copilot tool reads upside_pct out of target_range, where nothing
    writes it, so it is always None. Here it is derived from base vs price."""
    a = ra.from_row(_row())
    assert a["targets"]["upside_pct"] == 20.0          # (120-100)/100
    assert a["targets"]["price_at_analysis"] == 100.0


def test_upside_column_wins_and_is_scaled_to_percent():
    """The column stores a FRACTION despite its name (verified across every
    non-null production row). The contract always reports a percent, so the
    column and the derived fallback can never disagree by 100x."""
    a = ra.from_row(_row(upside_pct=0.175))
    assert a["targets"]["upside_pct"] == 17.5


def test_upside_units_match_between_column_and_fallback():
    from_column = ra.from_row(_row(upside_pct=0.20))["targets"]["upside_pct"]
    derived = ra.from_row(_row())["targets"]["upside_pct"]   # base 120 vs price 100
    assert from_column == derived == 20.0


def test_upside_is_none_without_a_price():
    a = ra.from_row(_row(price_snapshot=None))
    assert a["targets"]["upside_pct"] is None


# ── tiering changes presence, not names ─────────────────────────────────────

def test_summarize_drops_fields_without_renaming_anything():
    full = ra.from_row(_row())
    summary = ra.summarize(full)

    assert summary["truncated"] is True
    assert summary["upgrade_feature"] == "research_deep"
    for f in ra.DEEP_FIELDS:
        assert f not in summary
    # Everything retained keeps its exact name AND value — a client written
    # against the full artifact still parses this one.
    for k, v in summary.items():
        if k in ("truncated", "upgrade_feature"):
            continue
        assert full[k] == v
    assert summary["verdict"]["view"] == "POSITIVE"    # the headline survives


def test_summarize_none():
    assert ra.summarize(None) is None


# ── robustness: JSON columns carry junk in the wild ─────────────────────────

def test_tolerates_dict_or_string_json_columns():
    row = _row()
    row["target_range"] = json.loads(row["target_range"])       # already a dict (PG JSONB)
    row["checklist_json"] = json.loads(row["checklist_json"])
    a = ra.from_row(row)
    assert a["targets"]["base"] == 120.0
    assert a["risk_reward"]["ratio"] == 2.4


def test_tolerates_unparseable_json():
    a = ra.from_row(_row(target_range="{not json", checklist_json="oops"))
    assert a["targets"]["base"] is None
    assert a["cases"]["bull"] == []
    assert a["verdict"]["view"] == "POSITIVE"


def test_falls_back_to_thesis_json_checklist():
    """thesis_json is a duplicate of checklist_json; either must work."""
    row = _row(checklist_json=None,
               thesis_json=json.dumps({"checklist": {"variant_perception": "from thesis_json"}}))
    assert ra.from_row(row)["variant_perception"] == "from thesis_json"


def test_non_numeric_conviction_does_not_explode():
    a = ra.from_row(_row(conviction="high", valuation_rank=None))
    assert a["verdict"]["conviction"] is None
    assert a["verdict"]["valuation_rank"] is None


def test_empty_row():
    a = ra.from_row({})
    assert a["symbol"] is None
    assert a["verdict"]["view"] is None
    assert a["schema_version"] == ra.ARTIFACT_SCHEMA_VERSION


# ── staleness ───────────────────────────────────────────────────────────────

def test_stale_flag_uses_the_shared_freshness_window():
    from datetime import datetime, timedelta, timezone
    fresh = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    old = (datetime.now(timezone.utc) - timedelta(days=ra.FRESHNESS_DAYS + 3)).isoformat()
    assert ra.from_row(_row(run_ts=fresh))["stale"] is False
    assert ra.from_row(_row(run_ts=old))["stale"] is True


def test_missing_run_ts_is_not_stale():
    a = ra.from_row(_row(run_ts=None))
    assert a["age_days"] is None and a["stale"] is False


# ── build / build_many ──────────────────────────────────────────────────────

def test_build_returns_none_on_db_failure(monkeypatch):
    monkeypatch.setattr(ra, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert ra.build("NVDA") is None


def test_build_rejects_empty_symbol():
    assert ra.build("") is None


def test_build_many_skips_missing(monkeypatch):
    monkeypatch.setattr(ra, "build", lambda s, r="us", full=True:
                        ra.from_row(_row(symbol=s)) if s == "NVDA" else None)
    out = ra.build_many(["NVDA", "MISSING"])
    assert out["ok"] is True and out["count"] == 1
    assert list(out["artifacts"]) == ["NVDA"]
    assert out["schema_version"] == ra.ARTIFACT_SCHEMA_VERSION


# ── the HTTP surface ────────────────────────────────────────────────────────

@pytest.fixture
def client(monkeypatch):
    """Deliberately does NOT rely on ambient `settings.PLAN_GATING_ENABLED`.

    Other modules mutate that global permanently (`object.__setattr__`), so a
    test that inherits it passes alone and fails in a full run depending on
    ordering. Each test below patches the plan check it wants instead.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.user_scope import get_request_user_id

    app.dependency_overrides[get_request_user_id] = lambda: "test-user"
    c = TestClient(app, raise_server_exceptions=False)
    yield c
    app.dependency_overrides.pop(get_request_user_id, None)


@pytest.fixture
def plan_gating():
    """`settings` is a FROZEN dataclass, so monkeypatch.setattr can't touch it —
    which is why other modules use bare `object.__setattr__` and leak the change
    into every later test. Same write, but restored on teardown."""
    from app.core.config import settings
    old = settings.PLAN_GATING_ENABLED
    yield lambda value: object.__setattr__(settings, "PLAN_GATING_ENABLED", value)
    object.__setattr__(settings, "PLAN_GATING_ENABLED", old)


def _serve(monkeypatch, plan_gating, *, is_pro: bool):
    """Gate ON + an explicit plan answer, so depth is pinned by the test."""
    plan_gating(True)
    monkeypatch.setattr("app.engines.billing.is_plan_at_least", lambda uid, tier: is_pro)
    monkeypatch.setattr(
        "app.engines.reasoning_artifact.build",
        lambda sym, region="us", full=True: (
            ra.from_row(_row(symbol=sym)) if full
            else ra.summarize(ra.from_row(_row(symbol=sym)))),
    )


def test_route_serves_the_full_artifact_to_pro(client, monkeypatch, plan_gating):
    _serve(monkeypatch, plan_gating, is_pro=True)
    r = client.get("/engines/reasoning-artifact/NVDA")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["schema_version"] == ra.ARTIFACT_SCHEMA_VERSION
    assert body["verdict"]["view"] == "POSITIVE"
    assert body["variant_perception"]          # deep field present at full depth
    assert body["truncated"] is False


def test_route_serves_the_same_shape_truncated_below_pro(client, monkeypatch, plan_gating):
    """The tier rule, end to end: fewer keys, identical names."""
    _serve(monkeypatch, plan_gating, is_pro=False)
    r = client.get("/engines/reasoning-artifact/NVDA")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["truncated"] is True
    assert body["schema_version"] == ra.ARTIFACT_SCHEMA_VERSION
    assert body["verdict"]["view"] == "POSITIVE"   # headline survives, same path
    assert "variant_perception" not in body


def test_route_404s_without_a_verdict(client, monkeypatch):
    monkeypatch.setattr("app.engines.reasoning_artifact.build", lambda *a, **k: None)
    assert client.get("/engines/reasoning-artifact/NOPE").status_code == 404
