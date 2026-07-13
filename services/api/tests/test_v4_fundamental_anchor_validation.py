import json

import pytest
from sqlalchemy import create_engine, text

from app.evals import rank_ic_iterate as ri
from app.evals import v4_fundamental_anchor_validation as fa
from app.evals import v4_sota_hybrid_validation as hybrid
from app.migrations.runner import run_migrations


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'fund_anchor.db'}")
    run_migrations(engine=eng)
    with eng.begin() as conn:
        ri.ensure_cache_tables(conn)
    with eng.begin() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS company_facts (
              symbol TEXT,
              concept TEXT,
              value REAL,
              period_end TEXT,
              fp TEXT,
              unit TEXT,
              filed TEXT
            )
        """))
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


def _insert_fact(conn, symbol, concept, value, period_end, filed, unit="USD"):
    conn.execute(text("""
        INSERT INTO company_facts(symbol, concept, value, period_end, fp, unit, filed)
        VALUES(:symbol, :concept, :value, :period_end, 'FY', :unit, :filed)
    """), {
        "symbol": symbol,
        "concept": concept,
        "value": value,
        "period_end": period_end,
        "filed": filed,
        "unit": unit,
    })


def _seed_facts(conn, symbol, anchor, revenue, margin, shares, price):
    conn.execute(text("""
        INSERT INTO market_price_daily(symbol, region, ts, close)
        VALUES(:symbol, 'us', :anchor, :price)
    """), {"symbol": symbol, "anchor": anchor, "price": price})
    for i, year in enumerate((2019, 2020, 2021)):
        rev = revenue * (0.85 + 0.075 * i)
        _insert_fact(
            conn,
            symbol,
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            rev,
            f"{year}-12-31",
            anchor,
        )
        _insert_fact(
            conn,
            symbol,
            "OperatingIncomeLoss",
            rev * margin,
            f"{year}-12-31",
            anchor,
        )
        _insert_fact(
            conn,
            symbol,
            "DepreciationAndAmortization",
            rev * 0.04,
            f"{year}-12-31",
            anchor,
        )
    _insert_fact(conn, symbol, "CommonStockSharesOutstanding", shares, "2021-12-31", anchor, "shares")
    _insert_fact(conn, symbol, "CashAndCashEquivalentsAtCarryingValue", revenue * 0.10, "2021-12-31", anchor)
    _insert_fact(conn, symbol, "LongTermDebt", revenue * 0.20, "2021-12-31", anchor)


def _seed(eng):
    anchors = ["2022-01-03", "2023-01-03"]
    symbols = ["A", "B", "C", "D"]
    with eng.begin() as conn:
        for anchor_idx, anchor in enumerate(anchors):
            for sym_idx, symbol in enumerate(symbols):
                spot = 100.0 + sym_idx
                realized = 0.03 * sym_idx + 0.01 * anchor_idx
                _seed_facts(
                    conn,
                    symbol,
                    anchor,
                    revenue=1_000_000_000.0 + 120_000_000.0 * sym_idx,
                    margin=0.18 + 0.015 * sym_idx,
                    shares=10_000_000.0,
                    price=spot,
                )
                conn.execute(text("""
                    INSERT INTO xe_iter_context
                      (symbol, region, anchor, spot, realized_180d, realized_365d,
                       inversion_json, prior_growth_json, built_at)
                    VALUES
                      (:symbol, 'us', :anchor, :spot, :r180, :r365,
                       :inv, :prior, :anchor)
                """), {
                    "symbol": symbol,
                    "anchor": anchor,
                    "spot": spot,
                    "r180": realized,
                    "r365": realized + 0.04,
                    "inv": json.dumps({"sector": "Technology"}),
                    "prior": json.dumps({"sector": "Technology"}),
                })
                conn.execute(text("""
                    INSERT INTO sell_side_ratings
                      (symbol, region, target_low, target_mean, target_high,
                       source, run_ts)
                    VALUES
                      (:symbol, 'us', 90.0, 110.0, 130.0, 'unit', :anchor)
                """), {"symbol": symbol, "anchor": anchor})
                for horizon in (180, 365):
                    cal_center = spot + sym_idx
                    source_center = spot * (1.0 + realized + (0.04 if horizon == 365 else 0.0))
                    for alias, model in hybrid.SOURCE_MODELS.items():
                        center = cal_center if alias == "calibrated" else source_center
                        _insert_ledger(
                            conn,
                            model=model,
                            symbol=symbol,
                            anchor=anchor,
                            horizon=horizon,
                            spot=spot,
                            q={"p10": center - 8.0, "p50": center, "p90": center + 8.0},
                        )


def test_fundamental_snapshot_builds_peer_multiple_anchor(tmp_path):
    eng = _engine(tmp_path)
    _seed(eng)
    with eng.connect() as conn:
        snap = fa._fundamental_snapshot(
            conn, symbol="A", anchor="2022-01-03", sector="Technology")
        sources = hybrid._load_source_rows(
            conn,
            anchors=["2022-01-03"],
            horizons=[180, 365],
            region="us",
        )
        context = {("A", "2022-01-03"): {"sector": "Technology"}}
        anchors = fa._build_fundamental_anchors(
            conn, sources=sources, context=context, anchors=["2022-01-03"])

    assert snap is not None
    assert snap["ev_sales"] is not None
    assert anchors[("A", "2022-01-03")]["prices"]["fundamental_comps"] > 0


def test_run_scores_fundamental_anchor_candidates(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _seed(eng)
    monkeypatch.setattr(fa, "get_engine", lambda: eng)

    candidates = [
        fa.default_candidates()[0],
        fa.FundamentalCandidate(
            "a1_fundamental_comps_test",
            "a1",
            "fundamental_comps",
            0.75,
            0.25,
            "calibrated",
            1.0,
            0.75,
            0.25,
            "calibrated",
            1.0,
        ),
    ]
    got = fa.run(
        anchors=["2022-01-03", "2023-01-03"],
        horizons=[180, 365],
        candidates=candidates,
        write_best=True,
        dry_run=True,
    )

    assert got["ok"] is True
    assert got["coverage"]["fundamental_anchor_cells"] == 8
    assert got["coverage"]["fundamental_comps_cells"] == 8
    assert got["candidate_rows"]["a1_fundamental_comps_test"] == 16
    assert got["write"]["dry_run"] is True
    assert "crps" in got["loo"]


def test_scale_price_to_horizon_scales_return_not_absolute_price():
    got = fa._scale_price_to_horizon(100.0, 130.0, 180)

    assert got == pytest.approx(100.0 * (1.0 + 0.30 * 180 / 365))
