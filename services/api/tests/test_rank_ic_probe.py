"""Sprint-1 E1.1 — tests for the cross-sectional rank-IC probe.

No network. Rank-IC math is checked on hand-built fixtures; the dry-run path is
exercised end-to-end with the deterministic fake engine (zero LLM).
"""
from __future__ import annotations

from app.evals import rank_ic_probe as p


# ── rank correlation math ──────────────────────────────────────────────────

def test_spearman_perfect_rank():
    x = [1.0, 2.0, 3.0, 4.0]
    y = [10.0, 20.0, 30.0, 40.0]
    assert abs(p._spearman(x, y) - 1.0) < 1e-9


def test_spearman_reversed_rank():
    x = [1.0, 2.0, 3.0, 4.0]
    y = [40.0, 30.0, 20.0, 10.0]
    assert abs(p._spearman(x, y) + 1.0) < 1e-9


def test_spearman_zero_variance_none():
    assert p._spearman([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]) is None


def test_spearman_too_few_points_none():
    assert p._spearman([1.0], [2.0]) is None


def test_spearman_nonmonotonic_between():
    x = [1.0, 2.0, 3.0, 4.0]
    y = [1.0, 3.0, 2.0, 4.0]
    rho = p._spearman(x, y)
    assert 0.0 < rho < 1.0


def test_numpy_fallback_matches_perfect():
    # exercise the pure-python fallback directly
    assert abs(p._spearman_numpy([1.0, 2.0, 3.0], [5.0, 6.0, 7.0]) - 1.0) < 1e-9


# ── paired-universe intersection ───────────────────────────────────────────

def test_paired_universe_intersection():
    arm_rows = {
        "spine": {"A": {"implied": 0.1, "realized": 0.2},
                  "B": {"implied": 0.1, "realized": 0.2},
                  "C": {"implied": None, "realized": 0.2}},   # C dropped (None)
        "notch": {"A": {"implied": 0.1, "realized": 0.2},
                  "B": {"implied": 0.1, "realized": 0.2}},
        "analyst": {"A": {"implied": 0.1, "realized": 0.2},
                    "B": {"implied": 0.1, "realized": None}},  # B dropped in analyst
    }
    u = p._paired_universe(arm_rows)
    assert u == ["A"]   # only A usable in ALL arms


def test_anchor_rank_ic_perfect():
    # implied ranks == realized ranks in every arm → IC +1 everywhere
    arm_rows = {arm: {
        "A": {"implied": 0.1, "realized": 0.1},
        "B": {"implied": 0.2, "realized": 0.2},
        "C": {"implied": 0.3, "realized": 0.3},
    } for arm in p.ARMS}
    res = p._anchor_rank_ic(arm_rows)
    assert res["n"] == 3
    for arm in p.ARMS:
        assert abs(res["ic"][arm] - 1.0) < 1e-9
    assert abs(res["delta"]["analyst_minus_notch"]) < 1e-9


def test_anchor_rank_ic_too_small_universe():
    arm_rows = {arm: {"A": {"implied": 0.1, "realized": 0.1}}
                for arm in p.ARMS}
    res = p._anchor_rank_ic(arm_rows)
    assert res["ic"] == {arm: None for arm in p.ARMS}


# ── sign test ──────────────────────────────────────────────────────────────

def test_sign_test_all_positive():
    st = p._sign_test([0.1, 0.2, 0.05])
    assert st["positive"] == 3
    assert st["negative"] == 0
    assert st["p_value"] is not None and st["p_value"] <= 0.5


def test_sign_test_ignores_none_and_zero():
    st = p._sign_test([0.1, None, 0.0, -0.2])
    assert st["n"] == 2
    assert st["positive"] == 1
    assert st["negative"] == 1


# ── dry-run end-to-end (zero network) ──────────────────────────────────────

def test_probe_dry_run_via_fake_engine():
    fake = p._fake_engine_pit_factory()
    res = p.run_rank_ic_probe(["AAPL", "MSFT", "GOOGL", "NVDA"],
                              ["2023-01-03", "2023-06-01"],
                              run_engine_pit=fake)
    assert res["ok"] is True
    assert res["arms"] == list(p.ARMS)
    assert len(res["per_anchor"]) == 2
    # each anchor has a paired universe and per-arm IC (may be None if <2)
    for a in res["per_anchor"]:
        assert "universe" in a and "ic" in a and "delta" in a
    assert set(res["pooled_rank_ic"].keys()) == set(p.ARMS)
    assert "sign_test" in res


def test_probe_cli_dry_run(capsys):
    rc = p.main(["--symbols", "AAPL,MSFT,GOOGL", "--anchors",
                 "2023-01-03,2023-06-01", "--dry-run"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "rank-IC probe" in out
    assert "pooled rank-IC" in out


def test_probe_cli_requires_confirmation_without_dry_run(capsys):
    rc = p.main(["--symbols", "AAPL", "--anchors", "2023-01-03"])
    assert rc == 2
    out = capsys.readouterr().out
    assert "cost" in out.lower()
    assert "abort" in out.lower()


def test_probe_json_output(capsys):
    rc = p.main(["--symbols", "AAPL,MSFT", "--anchors", "2023-01-03",
                 "--dry-run", "--json"])
    assert rc == 0
    import json
    out = capsys.readouterr().out
    # the JSON is the last block; find the opening brace
    payload = out[out.index("{"):]
    parsed = json.loads(payload)
    assert parsed["ok"] is True
