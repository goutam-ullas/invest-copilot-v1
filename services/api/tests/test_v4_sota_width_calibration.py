"""Tests for Workstream B width calibration.

Core invariant: the width transform moves only p10/p90, never p50 — so it must
be orthogonal to the center (rank/SN-IC/abs-p50 unchanged) and only widen tails.
"""
from __future__ import annotations

import pytest

from app.evals import v4_sota_width_calibration as wc
from app.evals import v4_sota_sector_neutral_repair as snr
from app.evals import v4_sota_hybrid_validation as hyb

# Reuse the synthetic panel builder from the SN-repair tests.
from tests.test_v4_sota_sector_neutral_repair import _synthetic, SPOT


def _cells():
    sources, context = _synthetic()
    cells = snr._assemble_cells(sources, context)
    sm = snr._sector_means(cells, aliases=tuple(hyb.SOURCE_MODELS))
    return cells, sm, context


def test_width_leaves_p50_untouched():
    cells, sm, _ = _cells()
    narrow = wc._rows_for_width(
        cells, sm, left_mult={365: 1.10}, right_mult={365: 1.10},
        region="us", model_version="narrow")
    wide = wc._rows_for_width(
        cells, sm, left_mult={365: 2.00}, right_mult={365: 1.70},
        region="us", model_version="wide")
    n = {(r["symbol"], r["run_ts"]): r["payload_json"]["quantiles"] for r in narrow}
    for r in wide:
        q = r["payload_json"]["quantiles"]
        base = n[(r["symbol"], r["run_ts"])]
        # p50 identical
        assert q["p50"] == pytest.approx(base["p50"])
        # wider tails
        assert q["p10"] < base["p10"]
        assert q["p90"] > base["p90"]


def test_left_mult_widens_downside_only():
    cells, sm, _ = _cells()
    base = wc._rows_for_width(
        cells, sm, left_mult={365: 1.10}, right_mult={365: 1.10},
        region="us", model_version="b")
    skew = wc._rows_for_width(
        cells, sm, left_mult={365: 2.00}, right_mult={365: 1.10},
        region="us", model_version="s")
    b = {(r["symbol"], r["run_ts"]): r["payload_json"]["quantiles"] for r in base}
    for r in skew:
        q = r["payload_json"]["quantiles"]
        ref = b[(r["symbol"], r["run_ts"])]
        assert q["p10"] < ref["p10"]              # downside wider
        assert q["p90"] == pytest.approx(ref["p90"])  # upside unchanged


def test_width_objective_rewards_coverage_toward_nominal():
    # baseline under-covers (0.65); candidate reaches 0.80 at equal CRPS -> positive
    base = {"180": {"crps": 23.0, "coverage": 0.70},
            "365": {"crps": 32.0, "coverage": 0.65}}
    better = {"180": {"crps": 23.0, "coverage": 0.78},
              "365": {"crps": 32.0, "coverage": 0.80}}
    assert wc._width_objective(better, base) > 0
    # overshooting coverage past nominal is not rewarded more than hitting it
    over = {"180": {"crps": 23.0, "coverage": 0.95},
            "365": {"crps": 32.0, "coverage": 0.98}}
    assert wc._width_objective(better, base) > wc._width_objective(over, base)


def test_candidate_defs_grid():
    defs = wc._candidate_defs()
    assert len(defs) == len(wc.MULT_180) * len(wc.LEFT_365) * len(wc.RIGHT_365)
    assert all(365 in d["left_mult"] and 180 in d["left_mult"] for d in defs)
