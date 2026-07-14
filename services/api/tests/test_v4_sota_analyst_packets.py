import json

import pytest
from sqlalchemy import create_engine, text

from app.evals import v4_sota_analyst_packets as sota
from app.evals import rank_ic_iterate as ri
from app.migrations.runner import run_migrations


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'v4sota.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        ri.ensure_cache_tables(conn)
    return eng


def _seed_cell(eng):
    with eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO xe_iter_context
              (symbol, region, anchor, spot, realized_180d, realized_365d,
               inversion_json, prior_growth_json, built_at)
            VALUES
              ('NVDA', 'us', '2024-01-02', 100.0, 0.18, 0.28,
               :inv, :prior, '2024-01-02')
        """), {
            "inv": json.dumps({"sector": "Information Technology"}),
            "prior": json.dumps({"sector": "Information Technology"}),
        })
        conn.execute(text("""
            INSERT INTO sell_side_ratings
              (symbol, region, target_low, target_mean, target_high, source,
               run_ts)
            VALUES
              ('NVDA', 'us', 90.0, 120.0, 160.0, 'unit', '2023-12-15')
        """))


def _context():
    return {
        "symbol": "NVDA",
        "anchor": "2024-01-02",
        "region": "us",
        "sector": "Information Technology",
        "spot": 100.0,
        "price_context_allowed": True,
        "sell_side": {
            "run_ts": "2023-12-15",
            "target_low": 90.0,
            "target_mean": 120.0,
            "target_high": 160.0,
            "source": "unit",
        },
        "substrate": {
            "vintages": {
                "version": "shared:test",
                "artifact_ids": [11, 12],
            }
        },
    }


def test_normalize_llm_packets_builds_valid_horizon_packets():
    raw = {
        "thesis": "AI accelerator demand remains above Street.",
        "evidence_refs": [{"source": "filing", "ref": "10-Q"}],
        "packets": [{
            "horizon_days": 180,
            "drivers": {
                "revenue_cagr": {"base": 0.22},
                "unsupported": {"base": 1},
            },
            "method_weights": {"dcf": 0.6, "comps": 0.4, "other": 9},
            "scenarios": [
                {"name": "bear", "probability": 20, "price": 92},
                {"name": "base", "probability": 55, "price": 126},
                {"name": "bull", "probability": 25, "price": 175},
            ],
            "confidence": 0.7,
        }],
    }

    packets = sota.normalize_llm_packets(
        raw,
        context=_context(),
        horizons=[180],
        seat={"seat_id": "a1", "provider": "anthropic", "model": "claude-opus-4-8"},
    )

    assert len(packets) == 1
    packet = packets[0]
    assert packet["symbol"] == "NVDA"
    assert packet["drivers"] == {"revenue_cagr": {"base": 0.22}}
    assert packet["method_weights"] == pytest.approx({"dcf": 0.6, "comps": 0.4})
    assert packet["substrate_vintages"]["artifact_ids"] == [11, 12]
    assert packet["analyst_packet"]["seat_id"] == "a1"
    assert sum(s["probability"] for s in packet["scenarios"]) == pytest.approx(1.0)


def test_cost_estimator_uses_frontier_price_table():
    got = sota.estimate_call_cost_usd(
        provider="openai",
        model="gpt-5.6-sol",
        input_tokens=25_000,
        output_tokens=3_500,
    )

    assert got["estimated_usd"] == pytest.approx(
        (25_000 * 5.0 + 3_500 * 30.0) / 1_000_000.0)


def test_run_stub_dry_run_estimates_cost_without_writes(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _seed_cell(eng)
    monkeypatch.setattr(sota, "get_engine", lambda: eng)

    got = sota.run(
        symbols=["NVDA"],
        anchors=["2024-01-02"],
        horizons=[180, 365],
        dry_run=True,
        run_llm=False,
    )

    assert got["ok"] is True
    assert got["totals"]["cells"] == 1
    assert got["totals"]["llm_calls"] == 0
    assert got["totals"]["seat_packets"] == 4
    assert got["totals"]["blend_packets"] == 2
    assert got["totals"]["ledger_written"] == 6
    assert got["estimated_cost"]["total_usd"] > 0
    with eng.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM forecast_ledger")).scalar() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM v4_assumption_packets")).scalar() == 0


def test_run_stub_write_journals_a1_a2_and_blend_idempotently(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _seed_cell(eng)
    monkeypatch.setattr(sota, "get_engine", lambda: eng)

    first = sota.run(
        symbols=["NVDA"],
        anchors=["2024-01-02"],
        horizons=[180, 365],
        dry_run=False,
        run_llm=False,
    )
    second = sota.run(
        symbols=["NVDA"],
        anchors=["2024-01-02"],
        horizons=[180, 365],
        dry_run=False,
        run_llm=False,
    )

    assert first["totals"]["ledger_written"] == 6
    assert second["totals"]["ledger_written"] == 0
    with eng.connect() as conn:
        ledger = conn.execute(text("""
            SELECT model_version, horizon_days, payload_json
              FROM forecast_ledger
             ORDER BY model_version, horizon_days
        """)).mappings().all()
        packets = conn.execute(text("""
            SELECT model_version, status
              FROM v4_assumption_packets
             ORDER BY model_version
        """)).mappings().all()

    assert len(ledger) == 6
    assert len(packets) == 6
    assert {row["model_version"] for row in ledger} == {
        sota.MODEL_VERSION_A1,
        sota.MODEL_VERSION_A2,
        sota.MODEL_VERSION_BLEND,
    }
    assert {row["status"] for row in packets} == {"priced"}
    payload = json.loads(ledger[0]["payload_json"])
    assert payload["basis"] == "v4_assumption_priced_target"
    assert payload["ship_dark"] is True


def test_apply_variant_tag_suffixes_before_version():
    from app.evals.v4_sota_analyst_packets import (
        _apply_variant, MODEL_VERSION_A1, MODEL_VERSION_BLEND)
    assert _apply_variant(MODEL_VERSION_A1, "schema2") == \
        "assumption_priced_targets_v4_sota_a1_schema2:v1"
    assert _apply_variant(MODEL_VERSION_BLEND, "schema2") == \
        "assumption_priced_targets_v4_sota_blend_schema2:v1"
    # no tag -> unchanged
    assert _apply_variant(MODEL_VERSION_A1, None) == MODEL_VERSION_A1
    assert _apply_variant(MODEL_VERSION_A1, "") == MODEL_VERSION_A1


def test_seat_spec_variant_tag_applies():
    from app.evals.v4_sota_analyst_packets import _seat_spec
    seat = _seat_spec(seat_id="a1", default_provider="anthropic", variant_tag="schema2")
    assert seat["model_version"] == "assumption_priced_targets_v4_sota_a1_schema2:v1"


def test_load_pack_summary_extracts_evidence(monkeypatch):
    from app.evals import v4_sota_analyst_packets as sota
    fake = {
        "ok": True, "content_hash": "abc",
        "financials": None, "business_summary": None,  # legacy keys that don't populate
        "evidence": {
            "name": "Foo Inc.", "sector": "Technology",
            "fundamentals": {"piotroski_f": 8},
            "growth_margin_history": {"rev_cagr_5y": 0.12},
            "guidance_track_record": {"guidance_credibility_band": "HIGH"},
            "consensus_growth": {"beat_streak": 5},
            "segments": [{"name": "Cloud", "fraction_of_revenue": 0.6}],
            "snippets": [{"source": "news", "text": "raised guidance", "published_at": "2024-11-01"}],
        },
    }
    monkeypatch.setattr("app.engines.quant_briefing.build_pack",
                        lambda *a, **k: fake)
    out = sota._load_pack_summary(None, symbol="FOO", anchor="2025-01-02", region="us")
    # PIT-safe snippets + static name/sector are fed
    assert out["news_snippets"][0]["text"] == "raised guidance"
    assert out["sector"] == "Technology"
    # NON-PIT structured evidence (leaks the future) must NOT be fed
    for leaked in ("growth_margin_history", "quality_forensics",
                   "guidance_track_record", "consensus_growth", "segments"):
        assert leaked not in out
