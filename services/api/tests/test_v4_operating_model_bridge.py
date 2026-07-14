import json

import pytest
from sqlalchemy import create_engine, text

from app.evals import rank_ic_iterate as ri
from app.evals import v4_assumption_valuation as v4
from app.evals import v4_method_bridge_validation as mb
from app.evals import v4_operating_bridge_diagnostics as obd
from app.evals import v4_operating_model_bridge as omb
from app.evals import v4_sota_hybrid_validation as hybrid
from app.migrations.runner import run_migrations


def _engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'operating_bridge.db'}")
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


def _seed_facts(conn, symbol, anchor, *, revenue, margin, shares, price):
    conn.execute(text("""
        INSERT INTO market_price_daily(symbol, region, ts, close)
        VALUES(:symbol, 'us', :anchor, :price)
    """), {"symbol": symbol, "anchor": anchor, "price": price})
    for i, year in enumerate((2019, 2020, 2021)):
        rev = revenue * (0.86 + 0.07 * i)
        oi = rev * margin
        _insert_fact(
            conn,
            symbol,
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            rev,
            f"{year}-12-31",
            anchor,
        )
        _insert_fact(conn, symbol, "OperatingIncomeLoss", oi, f"{year}-12-31", anchor)
        _insert_fact(
            conn,
            symbol,
            "DepreciationAndAmortization",
            rev * 0.04,
            f"{year}-12-31",
            anchor,
        )
        _insert_fact(conn, symbol, "NetIncomeLoss", oi * 0.72, f"{year}-12-31", anchor)
        _insert_fact(
            conn,
            symbol,
            "NetCashProvidedByUsedInOperatingActivities",
            rev * 0.17,
            f"{year}-12-31",
            anchor,
        )
        _insert_fact(
            conn,
            symbol,
            "PaymentsToAcquirePropertyPlantAndEquipment",
            rev * 0.05,
            f"{year}-12-31",
            anchor,
        )
    _insert_fact(
        conn, symbol, "CommonStockSharesOutstanding", shares, "2021-12-31", anchor, "shares")
    _insert_fact(conn, symbol, "CashAndCashEquivalentsAtCarryingValue", revenue * 0.10, "2021-12-31", anchor)
    _insert_fact(conn, symbol, "LongTermDebt", revenue * 0.20, "2021-12-31", anchor)


def _packet(symbol: str, anchor: str, horizon: int, realized: float, seat_bias: float):
    return {
        "symbol": symbol,
        "anchor": anchor,
        "horizon_days": horizon,
        "drivers": {
            "revenue_cagr": {
                "bear": max(-0.08, realized - 0.06 + seat_bias),
                "base": realized + seat_bias,
                "bull": realized + 0.08 + seat_bias,
            },
            "eps_cagr": {
                "bear": max(-0.10, realized - 0.07 + seat_bias),
                "base": realized + 0.02 + seat_bias,
                "bull": realized + 0.11 + seat_bias,
            },
            "fcf_margin": {"bear": 0.08, "base": 0.12, "bull": 0.16},
            "ebit_margin": {"bear": 0.13, "base": 0.18, "bull": 0.22},
            "terminal_growth": {"base": 0.025},
            "wacc": {"base": 0.09},
        },
        "method_weights": {"dcf": 0.45, "comps": 0.35, "residual_income": 0.20},
        "scenarios": [
            {"name": "bear", "probability": 0.20, "price": 92.0},
            {"name": "base", "probability": 0.55, "price": 105.0},
            {"name": "bull", "probability": 0.25, "price": 122.0},
        ],
        "substrate_vintages": {"macro": "unit"},
        "evidence_refs": [{"source": "unit"}],
        "street_implied": {"target_mean": 110.0},
    }


def _seed(eng):
    anchors = ["2022-01-03", "2023-01-03"]
    symbols = ["A", "B", "C", "D"]
    with eng.begin() as conn:
        for anchor_idx, anchor in enumerate(anchors):
            for sym_idx, symbol in enumerate(symbols):
                spot = 100.0 + sym_idx * 2.0
                realized = 0.025 * sym_idx + 0.01 * anchor_idx
                _seed_facts(
                    conn,
                    symbol,
                    anchor,
                    revenue=1_000_000_000.0 + 140_000_000.0 * sym_idx,
                    margin=0.16 + 0.012 * sym_idx,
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
                    for _alias, model in hybrid.SOURCE_MODELS.items():
                        _insert_ledger(
                            conn,
                            model=model,
                            symbol=symbol,
                            anchor=anchor,
                            horizon=horizon,
                            spot=spot,
                            q={"p10": cal_center - 8.0, "p50": cal_center, "p90": cal_center + 8.0},
                        )
                    for model, bias in (
                        (mb.SOURCE_MODELS["a1"], 0.00),
                        (mb.SOURCE_MODELS["a2"], -0.005),
                    ):
                        packet = _packet(symbol, anchor, horizon, realized, bias)
                        priced = v4.price_assumption_packet(packet, spot=spot)
                        v4.upsert_assumption_packet(
                            conn,
                            packet=packet,
                            priced=priced,
                            model_version=model,
                            source_model_version="unit",
                        )


def test_operating_quantiles_prices_packet_from_drivers(tmp_path):
    eng = _engine(tmp_path)
    _seed(eng)
    with eng.connect() as conn:
        sources = hybrid._load_source_rows(
            conn,
            anchors=["2022-01-03"],
            horizons=[180, 365],
            region="us",
        )
        context = {("A", "2022-01-03"): {"sector": "Technology"}}
        snapshots = omb._build_operating_snapshots(
            conn, sources=sources, context=context, anchors=["2022-01-03"])
        packets = mb._load_packet_rows(
            conn,
            anchors=["2022-01-03"],
            horizons=[365],
            region="us",
        )
    key = ("A", "2022-01-03", 365)
    got = omb.operating_quantiles(
        packet_row=packets["a1"][key],
        snapshot=snapshots[("A", "2022-01-03")],
        policy="sector_rules",
    )

    assert got is not None
    assert got["coverage"] == pytest.approx(1.0)
    assert got["quantiles"]["p10"] < got["quantiles"]["p50"] < got["quantiles"]["p90"]
    assert "dcf" in got["method_weights"]


def test_repaired_methods_emit_staged_dcf_and_capped_ev_sales(tmp_path):
    eng = _engine(tmp_path)
    _seed(eng)
    with eng.connect() as conn:
        sources = hybrid._load_source_rows(
            conn,
            anchors=["2022-01-03"],
            horizons=[365],
            region="us",
        )
        context = {("A", "2022-01-03"): {"sector": "Technology"}}
        snapshots = omb._build_operating_snapshots(
            conn, sources=sources, context=context, anchors=["2022-01-03"])
        packets = mb._load_packet_rows(
            conn,
            anchors=["2022-01-03"],
            horizons=[365],
            region="us",
        )
    packet = omb._json_load(packets["a1"][("A", "2022-01-03", 365)]["packet_json"])
    snapshot = snapshots[("A", "2022-01-03")]
    scenario = v4.normalize_probabilities(packet["scenarios"])[1]
    prices = omb._scenario_method_prices(
        packet,
        scenario,
        snapshot={
            **snapshot,
            "peer_medians": {**snapshot["peer_medians"], "ev_sales": 4.0},
        },
        horizon=365,
    )

    assert prices["dcf_staged"] > 0
    assert prices["ev_sales_repaired"] > 0
    assert prices["ev_sales_repaired"] <= prices["ev_sales"]
    assert prices["ev_sales_repaired"] <= snapshot["spot"] * 2.25


def _snapshot_for(tmp_path):
    eng = _engine(tmp_path)
    _seed(eng)
    with eng.connect() as conn:
        sources = hybrid._load_source_rows(
            conn, anchors=["2022-01-03"], horizons=[365], region="us")
        context = {("A", "2022-01-03"): {"sector": "Technology"}}
        snapshots = omb._build_operating_snapshots(
            conn, sources=sources, context=context, anchors=["2022-01-03"])
    snap = snapshots[("A", "2022-01-03")]
    return {**snap, "peer_medians": {**snap["peer_medians"], "ev_sales": 4.0}}


def test_dcf_pathed_diverges_from_staged_only_when_path_present(tmp_path):
    snapshot = _snapshot_for(tmp_path)

    # Pathless scenario: dcf_pathed must equal dcf_staged (byte-compatible).
    pathless_packet = {"drivers": {"revenue_cagr": {"base": 0.08},
                                   "wacc": {"base": 0.09},
                                   "terminal_growth": {"base": 0.025}}}
    pathless_scen = {"name": "base", "probability": 1.0}
    prices = omb._scenario_method_prices(
        pathless_packet, pathless_scen, snapshot=snapshot, horizon=365)
    assert prices["dcf_pathed"] == pytest.approx(prices["dcf_staged"])

    # Path scenario: an explicit front-loaded trajectory (kept within the 5x
    # sanity cap) should move the price relative to the fade heuristic.
    pathed_scen = {
        "name": "base",
        "probability": 1.0,
        "exit_method": "dcf_pathed",
        "drivers": {
            "revenue_path": [0.18, 0.15, 0.12, 0.10, 0.08],
            "fcf_margin_path": [0.16, 0.17, 0.18, 0.19, 0.20],
            "ebit_margin_path": [0.24, 0.25, 0.26, 0.27, 0.28],
            "terminal_growth": 0.03,
        },
    }
    pathed = omb._scenario_method_prices(
        pathless_packet, pathed_scen, snapshot=snapshot, horizon=365)
    assert "dcf_pathed" in pathed
    assert pathed["dcf_pathed"] != pytest.approx(pathed["dcf_staged"])
    # Higher front-loaded growth + margins prices above the pathless staged fade.
    assert pathed["dcf_pathed"] > prices["dcf_staged"]


def test_native_exit_policy_routes_per_scenario_exit_method(tmp_path):
    snapshot = _snapshot_for(tmp_path)
    packet = {"drivers": {"wacc": {"base": 0.09}, "terminal_growth": {"base": 0.025}}}

    ev_ebitda_scen = {"name": "base", "probability": 1.0, "exit_method": "ev_ebitda"}
    eps_scen = {"name": "base", "probability": 1.0, "exit_method": "eps"}

    w_ebitda = omb._scenario_policy_weights(
        packet, ev_ebitda_scen, snapshot, "native_exit")
    w_eps = omb._scenario_policy_weights(packet, eps_scen, snapshot, "native_exit")

    assert w_ebitda.get("ev_ebitda", 0) > 0 and w_ebitda.get("eps", 0) == 0
    assert w_eps.get("eps", 0) > 0 and w_eps.get("ev_ebitda", 0) == 0
    # Both keep a path-DCF anchor.
    assert w_ebitda.get("dcf_pathed", 0) > 0 and w_eps.get("dcf_pathed", 0) > 0


def test_high_growth_subscription_flag_unblocks_comm_services_ev_sales(tmp_path):
    snapshot = _snapshot_for(tmp_path)
    comm = {**snapshot, "sector": "Communication Services"}
    packet = {"drivers": {"revenue_cagr": {"base": 0.05},
                          "fcf_margin": {"base": 0.03},
                          "wacc": {"base": 0.09}}}
    # Low growth + low FCF in Comm Services is suppressed by default...
    plain = omb._scenario_method_prices(
        packet, {"name": "base", "probability": 1.0}, snapshot=comm, horizon=365)
    assert "ev_sales_repaired" not in plain
    # ...unless the analyst flags it a genuine high-growth subscription name.
    flagged = omb._scenario_method_prices(
        packet,
        {"name": "base", "probability": 1.0,
         "guardrail_flags": {"high_growth_subscription": True}},
        snapshot=comm,
        horizon=365,
    )
    assert flagged.get("ev_sales_repaired", 0) > 0


def _seed_segments(conn, symbol, period_end, segs):
    for name, rev, oi in segs:
        conn.execute(text("""
            INSERT INTO company_segments
              (symbol, period_end, segment_name, revenue, operating_income, source, fy, fp)
            VALUES(:s, :pe, :name, :rev, :oi, 'xbrl', 2020, 'FY')
        """), {"s": symbol, "pe": period_end, "name": name, "rev": rev, "oi": oi})


def test_segment_pit_snapshot_prefers_clean_reportable_financials(tmp_path):
    eng = _engine(tmp_path)
    with eng.begin() as conn:
        # FMP-fed company_segments: revenue-only, no margin differentiation.
        _seed_segments(conn, "Q", "2022-12-31",
                       [("Retail", 60e9, None), ("Cloud", 40e9, None)])
        # Clean reportable financials with REAL divergent margins, filed 2024.
        conn.execute(text("""
            INSERT INTO company_segment_financials
              (symbol, region, period_end, segment_name, revenue, operating_income,
               fy, fp, accession_no, filed, source)
            VALUES
              ('Q','us','2023-12-31','Cloud', 40e9, 14e9, 2023,'FY','a1','2024-02-01','sec_rfile'),
              ('Q','us','2023-12-31','Retail', 60e9, 3e9, 2023,'FY','a1','2024-02-01','sec_rfile')
        """))
    with eng.connect() as conn:
        segs = omb._segment_pit_snapshot(
            conn, symbol="Q", anchor="2025-01-02",
            total_revenue=100e9, default_ebit_margin=0.10)
    byname = {s["name"]: s for s in segs}
    # Clean table wins: Cloud ~35% margin vs Retail ~5% (not the blended 10%).
    assert byname["Cloud"]["ebit_margin"] == pytest.approx(0.35, abs=0.01)
    assert byname["Retail"]["ebit_margin"] == pytest.approx(0.05, abs=0.01)


def test_segment_pit_snapshot_is_leak_proof(tmp_path):
    eng = _engine(tmp_path)
    with eng.begin() as conn:
        # A leak-proof period (well before anchor-90d) and a leaky one (after).
        _seed_segments(conn, "Z", "2020-12-31",
                       [("Cloud", 40e9, 12e9), ("Core", 60e9, 18e9)])
        _seed_segments(conn, "Z", "2021-12-31",
                       [("Cloud", 99e9, 30e9), ("Core", 1e9, 0.1e9)])
    with eng.connect() as conn:
        segs = omb._segment_pit_snapshot(
            conn, symbol="Z", anchor="2022-01-03",
            total_revenue=100e9, default_ebit_margin=0.2)
    # anchor 2022-01-03 - 90d = 2021-10-05, so the 2021-12-31 period is a leak
    # and must be excluded; only the 2020-12-31 mix is used.
    names = {s["name"]: s for s in segs}
    assert set(names) == {"Cloud", "Core"}
    assert names["Cloud"]["fraction"] == pytest.approx(0.40, abs=0.01)
    assert names["Cloud"]["ebit_margin"] == pytest.approx(0.30, abs=0.01)


def test_segment_sotp_prices_structurally_and_honours_authored_paths(tmp_path):
    snap = _snapshot_for(tmp_path)
    # Two segments: a high-margin cloud part and a low-margin core part.
    snap = {
        **snap,
        "fcf_conversion": 0.6,
        "segments": [
            {"name": "Cloud", "fraction": 0.4, "ebit_margin": 0.30},
            {"name": "Core", "fraction": 0.6, "ebit_margin": 0.12},
        ],
    }
    packet = {"drivers": {"revenue_cagr": {"base": 0.08}, "wacc": {"base": 0.09},
                          "terminal_growth": {"base": 0.025}}}

    # Structural SOTP: no authored segments, but per-segment margins/mix apply.
    structural = omb._segment_sotp_price(
        packet, {"name": "base", "probability": 1.0}, snapshot=snap, horizon=365)
    assert structural is not None and structural > 0

    # Authored SOTP: cloud grows faster than the consolidated 8% -> lifts the
    # price, while staying inside the sane-anchor band (a too-aggressive
    # ev_sales exit would blow past 5x spot and correctly return None).
    authored = omb._segment_sotp_price(
        packet,
        {"name": "base", "probability": 1.0,
         "segments": [
             {"name": "Cloud", "revenue_path": [0.16, 0.14, 0.12, 0.10, 0.08],
              "ebit_margin_path": [0.30, 0.32, 0.34, 0.35, 0.36], "exit_method": "ev_sales",
              "terminal_multiple": 5.0},
             {"name": "Core", "revenue_path": [0.03, 0.03, 0.02, 0.02, 0.02],
              "ebit_margin_path": [0.12, 0.12, 0.12, 0.12, 0.12], "exit_method": "ev_ebitda"},
         ]},
        snapshot=snap, horizon=365)
    assert authored is not None
    assert authored > structural


def test_segment_sotp_returns_none_for_single_segment(tmp_path):
    snap = _snapshot_for(tmp_path)  # symbol A has no seeded segments
    assert snap.get("segments") in (None, [])
    packet = {"drivers": {"revenue_cagr": {"base": 0.08}, "wacc": {"base": 0.09}}}
    got = omb._segment_sotp_price(
        packet, {"name": "base", "probability": 1.0}, snapshot=snap, horizon=365)
    assert got is None
    # and the sotp method key is absent from the consolidated method prices
    prices = omb._scenario_method_prices(
        packet, {"name": "base", "probability": 1.0}, snapshot=snap, horizon=365)
    assert "sotp" not in prices


def test_run_scores_operating_bridge_candidates(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _seed(eng)
    monkeypatch.setattr(omb, "get_engine", lambda: eng)

    candidates = [
        omb.default_candidates()[0],
        omb.OperatingBridgeCandidate(
            "a1_sector_rules_test",
            "a1",
            "sector_rules",
            1.0,
            "operating",
            1.0,
            1.0,
            "operating",
            1.0,
        ),
    ]
    got = omb.run(
        anchors=["2022-01-03", "2023-01-03"],
        horizons=[180, 365],
        candidates=candidates,
        write_best=True,
        dry_run=True,
    )

    assert got["ok"] is True
    assert got["coverage"]["operating_snapshot_cells"] == 8
    assert got["packet_counts"]["a1"] == 16
    assert got["candidate_rows"]["a1_sector_rules_test"] == 16
    assert got["write"]["dry_run"] is True
    assert "crps" in got["loo"]
    assert any(c.name.startswith("repaired_") for c in omb.default_candidates())


def test_operating_bridge_diagnostics_groups_translation_errors(tmp_path, monkeypatch):
    eng = _engine(tmp_path)
    _seed(eng)
    monkeypatch.setattr(obd, "get_engine", lambda: eng)

    got = obd.run(
        anchors=["2022-01-03", "2023-01-03"],
        horizons=[180, 365],
        sources_filter=["a1"],
        policies=["sector_rules", "dcf_comps"],
        top_n=3,
    )

    assert got["ok"] is True
    assert got["coverage"]["operating_snapshot_cells"] == 8
    assert got["coverage"]["diagnostic_rows"] == 32
    assert got["coverage"]["method_rows"] > 0
    assert got["by_source_policy_horizon"]
    assert got["by_operating_method"]
    assert len(got["top_error_cells"]) == 3
    assert {"symbol", "operating_abs_error_pp"}.issubset(got["top_error_cells"][0])
