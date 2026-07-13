import pytest

from app.evals import model_scorecard as ms


def _row(model, anchor, symbol, implied, realized, *, sector="Tech", horizon=365):
    spot = 100.0
    p50 = spot * (1.0 + implied)
    return {
        "model_version": model,
        "symbol": symbol,
        "anchor": anchor,
        "horizon": horizon,
        "sector": sector,
        "regime": "test",
        "spot": spot,
        "realized_return": realized,
        "realized_price": spot * (1.0 + realized),
        "quantiles": {"p10": p50 - 20, "p50": p50, "p90": p50 + 20},
        "implied_return": implied,
    }


def test_score_rows_reports_four_metric_groups():
    rows = [
        _row("notch_source", "2021-01-04", "A", 0.00, 0.00),
        _row("notch_source", "2021-01-04", "B", 0.05, 0.10),
        _row("notch_source", "2021-01-04", "C", 0.10, 0.20),
        _row("notch_source", "2021-01-04", "D", 0.15, 0.30),
        _row("model_v1", "2021-01-04", "A", 0.00, 0.00),
        _row("model_v1", "2021-01-04", "B", 0.10, 0.10),
        _row("model_v1", "2021-01-04", "C", 0.20, 0.20),
        _row("model_v1", "2021-01-04", "D", 0.30, 0.30),
    ]

    res = ms.score_rows(rows)

    assert res["ok"] is True
    got = res["by_horizon"]["365"]["models"]["model_v1"]
    assert set(got) == {"distribution", "calibration", "ranking", "economic"}
    assert got["distribution"]["crps_mean"] is not None
    assert got["calibration"]["coverage_p10_p90"] is not None
    assert got["ranking"]["pooled_rank_ic"] == 1.0
    assert got["economic"]["long_short_top_bottom_return_mean"] is not None


def test_canonical_rows_adds_one_notch_source_per_cell():
    ledger = [
        {
            "symbol": "A",
            "run_ts": "2021-01-04T00:00:00+00:00",
            "horizon_days": 365,
            "model_version": "m1",
            "spot_at_publish": 100,
            "payload_json": {
                "quantiles": {"p10": 90, "p50": 110, "p90": 130},
                "source_quantiles": {"p10": 85, "p50": 100, "p90": 125},
            },
        },
        {
            "symbol": "A",
            "run_ts": "2021-01-04T00:00:00+00:00",
            "horizon_days": 365,
            "model_version": "m2",
            "spot_at_publish": 100,
            "payload_json": {
                "quantiles": {"p10": 92, "p50": 112, "p90": 132},
                "source_quantiles": {"p10": 85, "p50": 100, "p90": 125},
            },
        },
    ]
    context = {
        ("A", "2021-01-04"): {
            "realized_365d": 0.2,
            "spot": 100,
            "sector": "Tech",
        }
    }

    rows = ms._canonical_rows(ledger, context)

    assert [r["model_version"] for r in rows].count("notch_source") == 1
    assert {r["model_version"] for r in rows} == {"m1", "m2", "notch_source"}


def test_rank_overlay_rows_score_ranking_without_distribution_metrics():
    rows = [
        _row("notch_source", "2021-01-04", "A", 0.0, 0.0),
        _row("notch_source", "2021-01-04", "B", 0.1, 0.2),
        _row("notch_source", "2021-01-04", "C", 0.2, 0.3),
        _row("notch_source", "2021-01-04", "D", 0.3, 0.4),
        {
            "model_version": "pod_rank_overlay:v1",
            "symbol": "A",
            "anchor": "2021-01-04",
            "horizon": 365,
            "sector": "Tech",
            "regime": "test",
            "spot": 100.0,
            "realized_return": 0.0,
            "realized_price": 100.0,
            "forecast_kind": "rank_overlay",
            "quantiles": {},
            "implied_return": 0.1,
        },
        {
            "model_version": "pod_rank_overlay:v1",
            "symbol": "B",
            "anchor": "2021-01-04",
            "horizon": 365,
            "sector": "Tech",
            "regime": "test",
            "spot": 100.0,
            "realized_return": 0.2,
            "realized_price": 120.0,
            "forecast_kind": "rank_overlay",
            "quantiles": {},
            "implied_return": 0.9,
        },
        {
            "model_version": "pod_rank_overlay:v1",
            "symbol": "C",
            "anchor": "2021-01-04",
            "horizon": 365,
            "sector": "Tech",
            "regime": "test",
            "spot": 100.0,
            "realized_return": 0.3,
            "realized_price": 130.0,
            "forecast_kind": "rank_overlay",
            "quantiles": {},
            "implied_return": 1.0,
        },
        {
            "model_version": "pod_rank_overlay:v1",
            "symbol": "D",
            "anchor": "2021-01-04",
            "horizon": 365,
            "sector": "Tech",
            "regime": "test",
            "spot": 100.0,
            "realized_return": 0.4,
            "realized_price": 140.0,
            "forecast_kind": "rank_overlay",
            "quantiles": {},
            "implied_return": 1.1,
        },
    ]

    res = ms.score_rows(rows)
    got = res["by_horizon"]["365"]["models"]["pod_rank_overlay:v1"]

    assert got["distribution"]["crps_mean"] is None
    assert got["calibration"]["coverage_p10_p90"] is None
    assert got["ranking"]["pooled_rank_ic"] == 1.0
    assert got["economic"]["long_top_quintile_return_mean"] is not None


def test_canonical_rank_overlay_rows_uses_payload_signal():
    ledger = [{
        "symbol": "A",
        "run_ts": "2021-01-04T00:00:00+00:00",
        "horizon_days": 365,
        "model_version": "pod_rank_overlay:v1",
        "spot_at_publish": 100,
        "payload_json": {
            "raw_signal": 0.42,
            "sector": "Technology",
            "source_model_version": "xe_iter_analyst",
        },
    }]
    context = {
        ("A", "2021-01-04"): {
            "realized_365d": 0.2,
            "spot": 100,
            "sector": "Tech",
        }
    }

    rows = ms._canonical_rank_overlay_rows(ledger, context)

    assert len(rows) == 1
    assert rows[0]["model_version"] == "pod_rank_overlay:v1"
    assert rows[0]["implied_return"] == 0.42
    assert rows[0]["quantiles"] == {}


def test_canonical_sell_side_target_rows_scales_12m_targets_to_horizon():
    targets = [{
        "symbol": "A",
        "anchor": "2021-01-04",
        "target_low": 90.0,
        "target_mean": 120.0,
        "target_high": 150.0,
        "source": "test",
    }]
    context = {
        ("A", "2021-01-04"): {
            "realized_180d": 0.05,
            "realized_365d": 0.2,
            "spot": 100.0,
            "sector": "Tech",
        }
    }

    rows = ms._canonical_sell_side_target_rows(targets, context, horizons=[180, 365])

    assert len(rows) == 4
    row180 = next(
        r for r in rows
        if r["horizon"] == 180 and r["model_version"] == ms.SELL_SIDE_TARGET_MODEL
    )
    row365 = next(
        r for r in rows
        if r["horizon"] == 365 and r["model_version"] == ms.SELL_SIDE_TARGET_MODEL
    )
    mean365 = next(
        r for r in rows
        if r["horizon"] == 365
        and r["model_version"] == ms.SELL_SIDE_TARGET_MEAN_MODEL
    )
    assert row365["quantiles"]["p10"] == 90.0
    assert row365["quantiles"]["p50"] == 120.0
    assert row365["quantiles"]["p90"] == 150.0
    assert mean365["quantiles"] == {"p50": 120.0}
    assert row180["quantiles"]["p50"] == pytest.approx(
        100.0 * (1.0 + 0.20 * 180.0 / 365.0))
    assert row365["implied_return"] == pytest.approx(0.2)


def test_canonical_sell_side_target_rows_keeps_mean_when_spread_missing():
    targets = [{
        "symbol": "A",
        "anchor": "2021-01-04",
        "target_low": None,
        "target_mean": 120.0,
        "target_high": None,
        "source": "test",
    }]
    context = {
        ("A", "2021-01-04"): {
            "realized_365d": 0.2,
            "spot": 100.0,
            "sector": "Tech",
        }
    }

    rows = ms._canonical_sell_side_target_rows(targets, context, horizons=[365])

    assert len(rows) == 1
    assert rows[0]["model_version"] == ms.SELL_SIDE_TARGET_MEAN_MODEL
    assert rows[0]["quantiles"] == {"p50": 120.0}


def test_score_rows_adds_sell_side_disagreement_and_overlap_panel():
    rows = [
        _row(ms.SELL_SIDE_TARGET_MODEL, "2021-01-04", "A", 0.4, 0.0),
        _row(ms.SELL_SIDE_TARGET_MODEL, "2021-01-04", "B", 0.3, 0.1),
        _row(ms.SELL_SIDE_TARGET_MODEL, "2021-01-04", "C", 0.2, 0.2),
        _row(ms.SELL_SIDE_TARGET_MODEL, "2021-01-04", "D", 0.1, 0.3),
        _row("pod_overlay", "2021-01-04", "A", 0.1, 0.0),
        _row("pod_overlay", "2021-01-04", "B", 0.2, 0.1),
        _row("pod_overlay", "2021-01-04", "C", 0.3, 0.2),
        _row("pod_overlay", "2021-01-04", "D", 0.4, 0.3),
    ]

    res = ms.score_rows(rows)

    models = res["by_horizon"]["365"]["models"]
    diff_model = f"pod_overlay{ms.SELL_SIDE_DISAGREEMENT_SUFFIX}"
    assert diff_model in models
    assert models[diff_model]["distribution"]["crps_mean"] is None
    assert models[diff_model]["ranking"]["pooled_rank_ic"] == 1.0

    overlap = res["sell_side_overlap"]["365"]["models"]["pod_overlay"]
    assert overlap["n_overlap"] == 4
    assert overlap["delta_vs_sell_side"]["rank_ic"] == pytest.approx(2.0)
    assert res["street_overlap_price_target_scorecard"] == res["sell_side_overlap"]
    assert "abs_p50_error_pp" in overlap["delta_vs_sell_side"]
    assert "coverage_p10_p90" in overlap["delta_vs_sell_side"]


def test_markdown_summary_contains_core_table():
    res = ms.score_rows([
        _row("notch_source", "2021-01-04", "A", 0.0, 0.0),
        _row("notch_source", "2021-01-04", "B", 0.1, 0.2),
    ])

    md = ms.markdown_summary(res)

    assert "# Model Scorecard" in md
    assert "| Model | N | CRPS |" in md
    assert "notch_source" in md


def test_markdown_summary_contains_street_overlap_price_target_scorecard():
    res = ms.score_rows([
        _row(ms.SELL_SIDE_TARGET_MODEL, "2021-01-04", "A", 0.2, 0.1),
        _row(ms.SELL_SIDE_TARGET_MODEL, "2021-01-04", "B", 0.1, 0.2),
        _row(ms.SELL_SIDE_TARGET_MEAN_MODEL, "2021-01-04", "A", 0.2, 0.1),
        _row(ms.SELL_SIDE_TARGET_MEAN_MODEL, "2021-01-04", "B", 0.1, 0.2),
        _row("model_v1", "2021-01-04", "A", 0.1, 0.1),
        _row("model_v1", "2021-01-04", "B", 0.2, 0.2),
    ])

    md = ms.markdown_summary(res)

    assert "## Street-Overlap Price-Target Scorecard" in md
    assert "## Street-Mean Price-Target Scorecard" in md
    assert "Model Abs P50 Err" in md
    assert "Street Coverage" in md
