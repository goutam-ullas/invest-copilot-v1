"""Tests for the sector-neutral center repair (Workstream A).

These are pure-function tests over synthetic cached sources + context, so they
need no DB. The core property under test: sector-neutral IC is driven by the
WITHIN-sector residual ordering, so (a) lambda=1 must reproduce the champion
exactly, and (b) blending in a donor with better within-sector order at lambda=0
must raise sector-neutral IC.
"""
from __future__ import annotations

import pytest

from app.evals import v4_sota_sector_neutral_repair as snr
from app.evals import v4_sota_hybrid_validation as hyb


SPOT = 100.0


def _row(symbol, anchor, horizon, implied):
    p50 = SPOT * (1.0 + implied)
    return {
        "symbol": symbol,
        "region": "us",
        "run_ts": f"{anchor} 00:00:00",
        "horizon_days": horizon,
        "spot_at_publish": SPOT,
        "payload_json": {"quantiles": {
            "p10": p50 * 0.8, "p50": p50, "p90": p50 * 1.2}},
    }


# Two anchors, two sectors, three names each. Realized returns define the
# "truth". calibrated implied == realized (perfect within-sector order); a1
# implied is reversed within each sector but shares the sector mean (so pooled
# level is identical, only within-sector order differs).
ANCHORS = ["2022-01-03", "2023-01-03"]
SECTORS = {
    "Tech": [("T1", 0.30), ("T2", 0.10), ("T3", -0.10)],
    "Energy": [("E1", 0.20), ("E2", 0.00), ("E3", -0.20)],
}


def _synthetic():
    sources = {a: {} for a in hyb.SOURCE_MODELS}
    context = {}
    for anchor in ANCHORS:
        for sector, names in SECTORS.items():
            realized = [r for _, r in names]
            mean = sum(realized) / len(realized)
            for (sym, real) in names:
                a1_implied = mean - (real - mean)      # reversed within sector
                cal_implied = real                      # perfect within sector
                blend_implied = 0.5 * a1_implied + 0.5 * cal_implied
                a2_implied = a1_implied                 # as bad as a1
                key = (sym, anchor, 365)
                sources["a1"][key] = _row(sym, anchor, 365, a1_implied)
                sources["calibrated"][key] = _row(sym, anchor, 365, cal_implied)
                sources["blend"][key] = _row(sym, anchor, 365, blend_implied)
                sources["a2"][key] = _row(sym, anchor, 365, a2_implied)
                context[(sym, anchor)] = {
                    "sector": sector, "spot": SPOT,
                    "realized_365d": real, "realized_180d": real,
                }
    return sources, context


def _sn_ic(rows, context, horizon=365):
    metric_rows = hyb._candidate_metric_rows(rows, context=context)
    m = hyb._metrics_from_metric_rows(metric_rows, horizons=[horizon])
    return m[str(horizon)]["sector_neutral_ic"]


def test_assemble_cells_counts():
    sources, context = _synthetic()
    cells = snr._assemble_cells(sources, context)
    assert len(cells) == len(ANCHORS) * 6  # 2 anchors * 6 names
    assert all(c["horizon"] == 365 for c in cells)
    assert {c["sector"] for c in cells} == {"Tech", "Energy"}


def test_sector_means():
    sources, context = _synthetic()
    cells = snr._assemble_cells(sources, context)
    sm = snr._sector_means(cells, aliases=("a1", "calibrated"))
    # calibrated Tech mean == 0.10, Energy mean == 0.0
    assert sm[("2022-01-03", 365, "Tech", "calibrated")] == pytest.approx(0.10)
    assert sm[("2022-01-03", 365, "Energy", "calibrated")] == pytest.approx(0.0)
    # a1 shares the same sector means by construction
    assert sm[("2022-01-03", 365, "Tech", "a1")] == pytest.approx(0.10)


def test_lambda_one_reproduces_champion():
    sources, context = _synthetic()
    cells = snr._assemble_cells(sources, context)
    sm = snr._sector_means(cells, aliases=tuple(hyb.SOURCE_MODELS))
    champ = snr._passthrough_rows(cells, alias="a1", region="us", model_version="champ")
    rep = snr._repaired_rows(
        cells, sm, donor="calibrated", lam=1.0, apply_horizons={365},
        region="us", model_version="rep")
    champ_p50 = {(r["symbol"], r["run_ts"]): r["payload_json"]["quantiles"]["p50"] for r in champ}
    for r in rep:
        assert r["payload_json"]["quantiles"]["p50"] == pytest.approx(
            champ_p50[(r["symbol"], r["run_ts"])])


def test_lambda_zero_calibrated_lifts_sector_neutral_ic():
    sources, context = _synthetic()
    cells = snr._assemble_cells(sources, context)
    sm = snr._sector_means(cells, aliases=tuple(hyb.SOURCE_MODELS))
    champ = snr._passthrough_rows(cells, alias="a1", region="us", model_version="champ")
    rep0 = snr._repaired_rows(
        cells, sm, donor="calibrated", lam=0.0, apply_horizons={365},
        region="us", model_version="rep0")
    champ_sn = _sn_ic(champ, context)
    rep_sn = _sn_ic(rep0, context)
    # champion within-sector order is reversed -> strongly negative; the repair
    # imports calibrated's perfect within-sector order -> strongly positive.
    assert champ_sn < 0
    assert rep_sn > 0
    assert rep_sn - champ_sn > 1.0


def test_365only_keeps_180_as_champion():
    sources, context = _synthetic()
    # add a 180d a1 cell
    key = ("T1", "2022-01-03", 180)
    sources["a1"][key] = _row("T1", "2022-01-03", 180, 0.05)
    sources["calibrated"][key] = _row("T1", "2022-01-03", 180, -0.05)
    context[("T1", "2022-01-03")] = {
        "sector": "Tech", "spot": SPOT, "realized_365d": 0.30, "realized_180d": 0.02}
    cells = snr._assemble_cells(sources, context)
    sm = snr._sector_means(cells, aliases=tuple(hyb.SOURCE_MODELS))
    rep = snr._repaired_rows(
        cells, sm, donor="calibrated", lam=0.0, apply_horizons={365},
        region="us", model_version="rep")
    r180 = next(r for r in rep if r["horizon_days"] == 180 and r["symbol"] == "T1")
    # 180 not in apply set -> equals champion a1 center (spot*(1+0.05))
    assert r180["payload_json"]["quantiles"]["p50"] == pytest.approx(SPOT * 1.05)


def test_sn_objective_rewards_sector_neutral_gain():
    base = {"180": {"sector_neutral_ic": 0.15, "crps": 25.0, "coverage": 0.7},
            "365": {"sector_neutral_ic": 0.15, "crps": 39.0, "coverage": 0.6}}
    better = {"180": {"sector_neutral_ic": 0.20, "crps": 25.0, "coverage": 0.7},
              "365": {"sector_neutral_ic": 0.30, "crps": 39.0, "coverage": 0.6}}
    assert snr._sn_objective(better, base) > 0
    # CRPS regression is penalised
    worse_crps = {"180": {"sector_neutral_ic": 0.20, "crps": 25.0, "coverage": 0.7},
                  "365": {"sector_neutral_ic": 0.30, "crps": 60.0, "coverage": 0.6}}
    assert snr._sn_objective(worse_crps, base) < snr._sn_objective(better, base)


def test_candidate_defs_shape():
    defs = snr._candidate_defs(("calibrated", "blend"), (0.0, 0.5, 1.0), ("365only", "both"))
    assert len(defs) == 2 * 3 * 2
    names = {d["name"] for d in defs}
    assert "snrepair_calibrated_l0.00_365only" in names
    assert all(d["apply_horizons"] in ({365}, {180, 365}) for d in defs)
