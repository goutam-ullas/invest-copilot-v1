import json

from sqlalchemy import create_engine, text

from app.evals import rank_ic_iterate as ri
from app.evals import v4_sota_hybrid_validation as hv
from app.migrations.runner import run_migrations


def test_hybrid_quantiles_moves_center_and_preserves_width_shape():
    got = hv.hybrid_quantiles(
        calibrated={"p10": 80.0, "p50": 100.0, "p90": 130.0},
        center={"p10": 90.0, "p50": 120.0, "p90": 150.0},
        width={"p10": 70.0, "p50": 110.0, "p90": 160.0},
        center_weight=0.50,
        width_mult=1.0,
    )

    assert got == {"p10": 70.0, "p50": 110.0, "p90": 160.0}


def test_default_candidates_include_split_and_passthrough():
    names = [c.name for c in hv.default_candidates()]

    assert "calibrated_passthrough" in names
    assert any(name.startswith("only365_") for name in names)
    assert any(name.startswith("split_180a1") for name in names)
    assert any(name.startswith("same_blend") for name in names)


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'hybrid.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        ri.ensure_cache_tables(conn)
    return eng


def _insert_ledger(conn, *, model, symbol, anchor, horizon, spot, q):
    conn.execute(text("""
        INSERT INTO forecast_ledger
          (symbol, region, run_ts, model_version, object_type, payload_json,
           horizon_days, resolve_at, spot_at_publish)
        VALUES
          (:symbol, 'us', :anchor, :model, 'price_quantiles', :payload,
           :horizon, :resolve_at, :spot)
    """), {
        "symbol": symbol,
        "anchor": anchor,
        "model": model,
        "payload": json.dumps({"quantiles": q}),
        "horizon": horizon,
        "resolve_at": anchor,
        "spot": spot,
    })


def _seed_sources(eng):
    anchors = ["2022-01-03", "2023-01-03", "2024-01-02"]
    symbols = ["A", "B", "C", "D"]
    with eng.begin() as conn:
        for anchor_idx, anchor in enumerate(anchors):
            for sym_idx, symbol in enumerate(symbols):
                realized = 0.05 * sym_idx + 0.01 * anchor_idx
                conn.execute(text("""
                    INSERT INTO xe_iter_context
                      (symbol, region, anchor, spot, realized_180d, realized_365d,
                       inversion_json, prior_growth_json, built_at)
                    VALUES
                      (:symbol, 'us', :anchor, 100.0, :r180, :r365,
                       :inv, :prior, :anchor)
                """), {
                    "symbol": symbol,
                    "anchor": anchor,
                    "r180": realized,
                    "r365": realized + 0.05,
                    "inv": json.dumps({"sector": "Tech"}),
                    "prior": json.dumps({"sector": "Tech"}),
                })
                conn.execute(text("""
                    INSERT INTO sell_side_ratings
                      (symbol, region, target_low, target_mean, target_high,
                       source, run_ts)
                    VALUES
                      (:symbol, 'us', 90.0, 110.0, 130.0, 'unit', :anchor)
                """), {"symbol": symbol, "anchor": anchor})
                for horizon in (180, 365):
                    cal_center = 100.0 + 2.0 * sym_idx
                    src_center = 100.0 * (1.0 + realized + (0.05 if horizon == 365 else 0.0))
                    for alias, model in hv.SOURCE_MODELS.items():
                        center = cal_center if alias == "calibrated" else src_center
                        _insert_ledger(
                            conn,
                            model=model,
                            symbol=symbol,
                            anchor=anchor,
                            horizon=horizon,
                            spot=100.0,
                            q={"p10": center - 10.0, "p50": center, "p90": center + 10.0},
                        )


def test_run_scores_and_write_best_dry_run(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _seed_sources(eng)
    monkeypatch.setattr(hv, "get_engine", lambda: eng)

    got = hv.run(
        anchors=["2022-01-03", "2023-01-03", "2024-01-02"],
        horizons=[180, 365],
        candidates=hv.default_candidates()[:8],
        write_best=True,
        dry_run=True,
    )

    assert got["ok"] is True
    assert got["source_counts"]["calibrated"] == 24
    assert got["best_fixed"]["name"]
    assert got["write"]["dry_run"] is True
    assert got["write"]["rows"] == 24
    assert "crps" in got["loo"]
