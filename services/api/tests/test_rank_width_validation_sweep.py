import pytest

from app.evals import rank_width_validation_sweep as rwv


def test_variant_rows_adds_rank_and_width_combinations():
    rows = [
        {
            "symbol": "A",
            "anchor": "2021-01-04",
            "notch_p_exceed": 1.0,
            "notch": {
                "spot_at_anchor": 100,
                "upside_pct": 0.0,
                "fair_value": {"p10": 80, "p50": 100, "p90": 120},
            },
        },
        {
            "symbol": "B",
            "anchor": "2021-01-04",
            "notch_p_exceed": -1.0,
            "notch": {
                "spot_at_anchor": 100,
                "upside_pct": 0.0,
                "fair_value": {"p10": 80, "p50": 100, "p90": 120},
            },
        },
    ]

    out = rwv._variant_rows(
        rows, rank_specs=(("notch_p_exceed", 0.20),), width_mult=0.75)

    assert set(out) == {
        "notch",
        "width_only_0.75",
        "notch_p_exceed_lam_0.20",
        "notch_p_exceed_lam_0.20_width_0.75",
    }
    shifted = out["notch_p_exceed_lam_0.20"]["A"]["fair_value"]
    combined = out["notch_p_exceed_lam_0.20_width_0.75"]["A"]["fair_value"]
    assert shifted["p50"] > 100
    assert combined["p50"] == shifted["p50"]
    assert combined["p90"] - combined["p10"] == pytest.approx(
        0.75 * (shifted["p90"] - shifted["p10"]))


def test_fit_width_rule_uses_anchor_aware_training(monkeypatch):
    calls = []

    def fake_score(rows_by_anchor, candidate_by_anchor, horizon):
        calls.append(sorted(candidate_by_anchor))
        name = next(iter(next(iter(candidate_by_anchor.values()))))
        mult = float(name.split("_")[1])
        return {
            "per_anchor": [
                {"score": {"metrics": {name: {"crps_mean": abs(mult - 0.65)}}}}
            ]
        }

    monkeypatch.setattr(rwv, "_score_candidate_rows", fake_score)
    train = {
        "a1": [{"symbol": "A", "anchor": "a1", "regime": "r", "gap_bucket": "g",
                "width_bucket": "w", "notch": {}}],
        "a2": [{"symbol": "A", "anchor": "a2", "regime": "r", "gap_bucket": "g",
                "width_bucket": "w", "notch": {}}],
    }

    rule = rwv._fit_width_rule_loo(train, "global", (0.5, 0.65, 1.0), 180)

    assert rule["mult_by_bucket"]["all"] == 0.65
    assert calls and calls[0] == ["a1", "a2"]
