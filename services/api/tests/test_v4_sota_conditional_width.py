"""Tests for Workstream C conditional width (analyst-disagreement -> per-cell width)."""
from __future__ import annotations

import pytest

from app.evals import v4_sota_conditional_width as cw
from app.evals import v4_sota_sector_neutral_repair as snr
from app.evals import v4_sota_hybrid_validation as hyb
from tests.test_v4_sota_sector_neutral_repair import _synthetic


def _cells():
    sources, context = _synthetic()
    cells = snr._assemble_cells(sources, context)
    sm = snr._sector_means(cells, aliases=tuple(hyb.SOURCE_MODELS))
    return cells, sm, context


def test_kappa_zero_is_uniform_width():
    cells, sm, _ = _cells()
    rows = cw._rows_conditional(cells, sm, kind="a1_a2", kappa=0.0,
                                region="us", model_version="k0")
    # kappa=0 -> scale 1.0 everywhere; all 365d cells share the B upside mult
    for r in rows:
        q = r["payload_json"]["quantiles"]
        assert q["p90"] > q["p50"] > q["p10"]


def test_disagreement_widens_relative_to_agreement():
    cells, sm, _ = _cells()
    # a1 and a2 are equal in the synthetic panel -> a1_a2 disagreement is 0 for all.
    # Use spread4 which varies (calibrated/blend differ), and a positive kappa.
    rows_lo = cw._rows_conditional(cells, sm, kind="spread4", kappa=0.0,
                                   region="us", model_version="lo")
    rows_hi = cw._rows_conditional(cells, sm, kind="spread4", kappa=0.5,
                                   region="us", model_version="hi")
    lo = {(r["symbol"], r["run_ts"], r["horizon_days"]):
          r["payload_json"]["quantiles"] for r in rows_lo}
    # p50 must be identical (width-only); at least one cell must change width
    changed = False
    for r in rows_hi:
        q = r["payload_json"]["quantiles"]
        b = lo[(r["symbol"], r["run_ts"], r["horizon_days"])]
        assert q["p50"] == pytest.approx(b["p50"])
        if abs((q["p90"] - q["p10"]) - (b["p90"] - b["p10"])) > 1e-6:
            changed = True
    assert changed


def test_disagreement_z_is_zero_mean_within_group():
    # Explicit non-degenerate panel: three distinct a1-a2 gaps in one group.
    cells = [
        {"anchor": "A", "horizon": 365, "symbol": "S1",
         "implied": {"a1": 0.0, "a2": 0.10}},
        {"anchor": "A", "horizon": 365, "symbol": "S2",
         "implied": {"a1": 0.0, "a2": 0.20}},
        {"anchor": "A", "horizon": 365, "symbol": "S3",
         "implied": {"a1": 0.0, "a2": 0.40}},
    ]
    cw._attach_disagreement_z(cells, kind="a1_a2")
    zs = [c["_disagree_z"] for c in cells]
    assert sum(zs) == pytest.approx(0.0, abs=1e-9)
    # monotone: the widest-disagreement cell has the largest z
    assert cells[2]["_disagree_z"] == max(zs)


def test_none_disagreement_cells_get_zero_z():
    # A cell missing a2 gets z=0 and must not be adjusted.
    cells = [
        {"anchor": "A", "horizon": 365, "symbol": "S1",
         "implied": {"a1": 0.0, "a2": 0.10}},
        {"anchor": "A", "horizon": 365, "symbol": "S2",
         "implied": {"a1": 0.0, "a2": 0.30}},
        {"anchor": "A", "horizon": 365, "symbol": "S3",
         "implied": {"a1": 0.0}},  # no a2 -> disagreement None
    ]
    cw._attach_disagreement_z(cells, kind="a1_a2")
    assert cells[2]["_disagree"] is None
    assert cells[2]["_disagree_z"] == 0.0


def test_candidate_defs_dedupes_kappa_zero():
    defs = cw._candidate_defs()
    zero = [d for d in defs if d["kappa"] == 0.0]
    assert len(zero) == 1  # kappa=0 identical across kinds -> kept once
