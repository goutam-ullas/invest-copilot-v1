from app.evals import v4_rank_tilt_validation as val


def test_default_candidates_include_fixed_heuristic_and_current_rank_tilt():
    names = [c.name for c in val.default_candidates()]

    assert "heuristic_v1" in names
    assert "rank_tilt_current" in names


def test_rank_specs_blends_global_and_sector_centered_ranks():
    candidate = val.Candidate(
        name="test",
        global_weight=0.35,
        sector_weight=0.65,
        tilt_scale_180=0.08,
        tilt_scale_365=0.10,
    )
    inputs = [
        {"symbol": "A", "sector": "Tech", "pod": {"proxy_scalar": -1.0}, "substrate": {}},
        {"symbol": "B", "sector": "Tech", "pod": {"proxy_scalar": 1.0}, "substrate": {}},
        {"symbol": "C", "sector": "Health", "pod": {"proxy_scalar": 0.0}, "substrate": {}},
    ]

    got = val._rank_specs_custom(inputs, candidate=candidate, horizon=365)

    assert got["B"]["rank_blend"] > got["A"]["rank_blend"]
    assert got["B"]["rank_tilt_return"] == got["B"]["rank_blend"] * 0.10
    assert got["C"]["rank_blend"] == 0.0
