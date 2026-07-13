from app.evals import notch_rank_width_validation_sweep as nrv


def test_parse_rank_specs():
    assert nrv._parse_rank_specs("notch_p_exceed:0.20,notch_proxy:0.30") == (
        ("notch_p_exceed", 0.20),
        ("notch_proxy", 0.30),
    )


def test_score_all_calls_variant_rows(monkeypatch):
    seen = {}

    def fake_variant_rows(rows, *, rank_specs, width_mult):
        seen["rows"] = rows
        seen["rank_specs"] = rank_specs
        seen["width_mult"] = width_mult
        return {"notch": {"A": {"fair_value": {"p50": 100}}}}

    def fake_score(rows_by_anchor, candidates, horizon):
        return {"summary": {"variants": candidates}, "horizon": horizon}

    monkeypatch.setattr(nrv.rwv, "_variant_rows", fake_variant_rows)
    monkeypatch.setattr(nrv.rwv, "_score_candidate_rows", fake_score)

    out = nrv._score_all(
        {"2021-01-04": [{"symbol": "A"}]},
        rank_specs=(("notch_proxy", 0.2),),
        width_mult=0.75,
        horizon=180,
    )

    assert seen["rank_specs"] == (("notch_proxy", 0.2),)
    assert seen["width_mult"] == 0.75
    assert out["horizon"] == 180
