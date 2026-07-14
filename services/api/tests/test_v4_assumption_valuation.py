import pytest
from sqlalchemy import create_engine, text

from app.evals import v4_assumption_valuation as v4
from app.migrations.runner import run_migrations


def _packet():
    return {
        "symbol": "nvda",
        "anchor": "2024-01-02",
        "horizon_days": 365,
        "drivers": {
            "revenue_cagr": {"base": 0.24, "bear": 0.12, "bull": 0.34},
            "ebit_margin": {"base": 0.56},
            "wacc": {"base": 0.10},
        },
        "method_weights": {"dcf": 0.5, "comps": 0.3, "sotp": 0.2, "ignored": 99},
        "scenarios": [
            {
                "name": "bear",
                "probability": 0.20,
                "price_by_method": {"dcf": 70.0, "comps": 90.0, "sotp": 80.0},
            },
            {
                "name": "base",
                "probability": 0.50,
                "price_by_method": {"dcf": 110.0, "comps": 120.0, "sotp": 115.0},
            },
            {
                "name": "bull",
                "probability": 0.30,
                "price_by_method": {"dcf": 150.0, "comps": 170.0, "sotp": 160.0},
            },
        ],
        "substrate_vintages": {
            "macro": "macro:2024-01-02:v1",
            "industry": "semiconductors:2024-01-02:v1",
            "value_chain": "ai_accelerators:2024-01-02:v1",
        },
        "evidence_refs": ["filing:2023-10q", "earnings_call:2023-q3"],
    }


def test_validate_assumption_packet_requires_core_contract():
    got = v4.validate_assumption_packet({"symbol": "A"})

    assert got["ok"] is False
    assert "missing_drivers" in got["errors"]
    assert "missing_substrate_vintages" in got["errors"]
    assert "no_supported_method_weights" in got["errors"]


def test_normalize_method_weights_drops_unknown_and_renormalizes():
    got = v4.normalize_method_weights({"dcf": 2, "comps": 1, "unknown": 100, "sotp": 0})

    assert got == pytest.approx({"dcf": 2 / 3, "comps": 1 / 3})


def test_price_assumption_packet_prices_scenario_mixture():
    got = v4.price_assumption_packet(_packet(), spot=100.0, street_target=130.0)

    assert got["ok"] is True
    assert got["symbol"] == "NVDA"
    assert got["method_weights"] == pytest.approx({"dcf": 0.5, "comps": 0.3, "sotp": 0.2})
    assert got["quantiles"]["p10"] == pytest.approx(78.0)
    assert got["quantiles"]["p50"] == pytest.approx(114.0)
    assert got["quantiles"]["p90"] == pytest.approx(158.0)
    assert got["mean_price"] == pytest.approx(120.0)
    assert got["implied_return"] == pytest.approx(0.14)
    assert got["street_implied_return"] == pytest.approx(0.30)


def test_price_assumption_packet_can_prefer_method_prices_over_direct_price():
    packet = _packet()
    packet["scenarios"][1]["price"] = 80.0

    direct = v4.price_assumption_packet(packet, spot=100.0)
    method = v4.price_assumption_packet(
        packet,
        spot=100.0,
        method_weights_override={"comps": 1.0},
        prefer_method_prices=True,
    )

    assert direct["ok"] is True
    assert direct["quantiles"]["p50"] == pytest.approx(80.0)
    assert method["ok"] is True
    assert method["quantiles"]["p50"] == pytest.approx(120.0)
    assert method["method_weights"] == pytest.approx({"comps": 1.0})
    assert method["method_pricing_policy"]["prefer_method_prices"] is True


def test_street_implied_return_scales_annual_target_to_short_horizon():
    got = v4.street_implied_return_from_target(100.0, 130.0, 180)

    assert got == pytest.approx(0.30 * 180 / 365)


# --- Schema v2: explicit operating paths + exit method + guardrail flags ----


def test_coerce_growth_path_normalizes_percent_and_clamps():
    assert v4.coerce_path([20, 18, 15], kind="growth") == pytest.approx(
        [0.20, 0.18, 0.15])
    # first max_years=5 entries taken, THEN None entries skipped (not fatal).
    assert v4.coerce_path([0.2, None, 0.1, 0.05, 0.05, 0.05], kind="growth") == \
        pytest.approx([0.2, 0.1, 0.05, 0.05])
    assert v4.coerce_path("not-a-path", kind="growth") is None
    assert v4.coerce_path([], kind="growth") is None


def test_coerce_level_path_clamps_margins():
    # 0.9/0.95 clamp to hi=0.6; 1.5 is not > 1.5 so it is treated as a ratio
    # and clamped to 0.6 (a "150"-style percent would be > 1.5 and /100'd).
    assert v4.coerce_path([0.9, 0.95, 1.5], kind="level", lo=-0.2, hi=0.6) == \
        pytest.approx([0.6, 0.6, 0.6])
    assert v4.coerce_path([150, 30], kind="level", lo=-0.2, hi=0.6) == \
        pytest.approx([0.6, 0.3])


def test_normalize_exit_method_whitelists():
    assert v4.normalize_exit_method("EV_EBITDA") == "ev_ebitda"
    assert v4.normalize_exit_method("nonsense") is None
    assert v4.normalize_exit_method(None) is None


def test_normalize_guardrail_flags_filters_and_bools():
    got = v4.normalize_guardrail_flags(
        {"high_growth_subscription": 1, "unknown_flag": True, "cyclical_peak": 0})
    assert got == {"high_growth_subscription": True, "cyclical_peak": False}
    assert v4.normalize_guardrail_flags("nope") == {}


def test_normalize_segments_coerces_and_drops_nameless():
    got = v4.normalize_segments([
        {"name": "Cloud", "revenue_path": [30, 25, 20, 16, 13],
         "ebit_margin_path": [0.2, 0.25, 0.28, 0.3, 0.31],
         "exit_method": "EV_SALES", "terminal_multiple": 8, "revenue_share": 40},
        {"revenue_path": [0.05]},  # no name -> dropped
        {"name": "Core", "terminal_growth": 250},  # nonsense terminal growth /100
    ])
    assert [s["name"] for s in got] == ["Cloud", "Core"]
    assert got[0]["revenue_path"] == pytest.approx([0.30, 0.25, 0.20, 0.16, 0.13])
    assert got[0]["exit_method"] == "ev_sales"
    assert got[0]["revenue_share"] == pytest.approx(0.40)
    assert got[1]["terminal_growth"] == pytest.approx(2.5)
    assert v4.normalize_segments("nope") == []


def test_path_drivers_are_supported_and_validate():
    packet = _packet()
    packet["drivers"] = {
        "revenue_path": [0.2, 0.18, 0.15, 0.12, 0.10],
        "ebit_margin_path": [0.5, 0.52, 0.54, 0.55, 0.56],
    }
    got = v4.validate_assumption_packet(packet)
    assert got["ok"] is True
    # Path drivers survive the price output's driver filter.
    priced = v4.price_assumption_packet(packet, spot=100.0)
    assert "revenue_path" in priced["drivers"]


def test_direct_scenario_prices_do_not_require_method_prices():
    packet = _packet()
    packet["scenarios"] = [
        {"name": "low", "probability": 1, "price": 95},
        {"name": "high", "probability": 1, "price": 125},
    ]

    got = v4.price_assumption_packet(packet, spot=100.0)

    assert got["ok"] is True
    assert got["quantiles"]["p50"] == pytest.approx(95.0)
    assert got["mean_price"] == pytest.approx(110.0)


def test_journal_assumption_priced_target_dry_run_does_not_write(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'v4.db'}")
    run_migrations(engine=eng)

    with eng.begin() as conn:
        got = v4.journal_assumption_priced_target(
            conn, _packet(), spot=100.0, street_target=130.0, dry_run=True)

    assert got["ok"] is True
    assert got["dry_run"] is True
    assert got["ledger_written"] is True
    assert got["payload"]["basis"] == "v4_assumption_priced_target"
    with eng.connect() as conn:
        packets = conn.execute(text("SELECT COUNT(*) FROM v4_assumption_packets")).scalar()
        ledger = conn.execute(text("SELECT COUNT(*) FROM forecast_ledger")).scalar()
    assert packets == 0
    assert ledger == 0


def test_journal_assumption_priced_target_writes_packet_and_ledger_idempotently(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'v4.db'}")
    run_migrations(engine=eng)

    with eng.begin() as conn:
        first = v4.journal_assumption_priced_target(
            conn,
            _packet(),
            spot=100.0,
            street_target=130.0,
            source_model_version="test_llm:v1",
        )
        second = v4.journal_assumption_priced_target(
            conn,
            _packet(),
            spot=100.0,
            street_target=130.0,
            source_model_version="test_llm:v1",
        )

    assert first["ok"] is True
    assert first["packet"]["written"] is True
    assert first["ledger_written"] is True
    assert second["ok"] is True
    assert second["packet"]["written"] is False
    assert second["ledger_written"] is False
    assert first["packet_hash"] == second["packet_hash"]

    with eng.connect() as conn:
        packets = conn.execute(text("""
            SELECT symbol, horizon_days, model_version, source_model_version,
                   packet_hash, packet_json, priced_json, status
              FROM v4_assumption_packets
        """)).mappings().all()
        ledger = conn.execute(text("""
            SELECT symbol, model_version, object_type, horizon_days,
                   payload_json, spot_at_publish
              FROM forecast_ledger
        """)).mappings().all()

    assert len(packets) == 1
    assert packets[0]["symbol"] == "NVDA"
    assert packets[0]["source_model_version"] == "test_llm:v1"
    assert packets[0]["packet_hash"] == first["packet_hash"]
    assert packets[0]["status"] == "priced"
    assert len(ledger) == 1
    assert ledger[0]["model_version"] == v4.MODEL_VERSION
    assert ledger[0]["object_type"] == v4.OBJECT_TYPE
    assert ledger[0]["spot_at_publish"] == 100.0
    payload = v4._json_load(ledger[0]["payload_json"])
    assert payload["packet_hash"] == first["packet_hash"]
    assert payload["quantiles"]["p50"] == pytest.approx(114.0)
    assert payload["ship_dark"] is True
