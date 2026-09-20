"""Integrity repair: gate blockers should be turned into deterministic fixes
when the root cause is structural."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine, text

from app.engines.drivers import consultation as C
from app.engines.drivers import repair as R
from app.engines.drivers.store import latest_structure, store_structure


@pytest.fixture
def db_engine(tmp_path):
    from app.migrations.runner import run_migrations
    eng = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    run_migrations(engine=eng)
    return eng


def _structure(margin_expr: str = "0 - adjusted_ebitda_margin") -> dict:
    return {
        "archetype": "marketplace",
        "segments": [{
            "id": "total",
            "label": "Total",
            "weight": 1.0,
            "drivers": [{"id": "total_growth", "label": "Revenue growth", "unit": "pct", "kind": "growth", "history_source": "company_segments"}],
            "growth_expr": "total_growth",
        }],
        "margin_drivers": [{"id": "adjusted_ebitda_margin", "label": "Adjusted EBITDA margin", "unit": "ratio", "kind": "rate", "history_source": "xbrl"}],
        "margin_expr": margin_expr,
        "margin_basis": "adjusted_ebitda_margin",
        "constants": {},
    }


def _blocked(code: str, did: str) -> dict:
    return {"audit": {"gate": {"status": "blocked", "blockers": [{"code": code, "driver_id": did, "text": "blocked"}]}}}


def test_coverage_accepts_provenanced_annual_audited_history(db_engine):
    from app.engines.drivers.observations import coverage

    with db_engine.connect() as conn:
        store_structure(conn, "TSM", "us", _structure("adjusted_ebitda_margin"),
                        status="active", identity={"ok": True}, authored_by="test")
        for did in ("total_growth", "adjusted_ebitda_margin"):
            for year, value in (("2024-12-31", 0.18), ("2023-12-31", 0.14), ("2022-12-31", 0.11)):
                conn.execute(text("""
                    INSERT INTO driver_kpi_observations
                      (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                    VALUES
                      ('TSM', 'us', :did, :pe, 'annual', :v, 'pct', :src, :ref, :quote)
                """), {
                    "did": did,
                    "pe": year,
                    "v": value,
                    "src": "company_segments" if did == "total_growth" else "xbrl",
                    "ref": f"{did}:{year}",
                    "quote": f"{did} audited annual observation for {year}",
                })
        conn.commit()
        out = coverage("TSM", conn, "us")

    assert out["n_drivers"] == 2
    assert out["n_meeting"] == 2
    assert out["drivers"]["total_growth"]["meets_basis"] == "annual_audited"
    assert out["drivers"]["adjusted_ebitda_margin"]["annual_authoritative"] == 3


def test_repair_removes_unobservable_theme_segment_instead_of_synthesizing_driver(db_engine, monkeypatch):
    structure = {
        "archetype": "accelerated_compute",
        "segments": [
            {
                "id": "data_center",
                "label": "Data Center",
                "weight": 0.92,
                "drivers": [{
                    "id": "data_center_revenue_growth",
                    "label": "Data Center Revenue",
                    "unit": "pct",
                    "kind": "growth",
                    "history_source": "press_release",
                }],
                "growth_expr": "data_center_revenue_growth",
            },
            {
                "id": "edge_computing",
                "label": "Edge Computing",
                "weight": 0.08,
                "drivers": [{
                    "id": "edge_computing_revenue_growth",
                    "label": "Edge Computing revenue growth",
                    "unit": "pct",
                    "kind": "growth",
                    "history_source": "press_release",
                }],
                "growth_expr": "edge_computing_revenue_growth",
            },
        ],
        "margin_drivers": [{
            "id": "gross_margin",
            "label": "Gross margin",
            "unit": "ratio",
            "kind": "rate",
            "history_source": "xbrl",
        }],
        "margin_expr": "gross_margin",
    }

    def fake_segment_layer(symbol, conn):  # noqa: ANN001
        assert symbol == "NVDA"
        return {"segments": []}

    def fake_targeted_refresh(*args, **kwargs):  # noqa: ANN001
        return {"ok": True, "remaining_stale": ["edge_computing_revenue_growth"]}

    def fake_identity(symbol, conn, st):  # noqa: ANN001
        return {"ok": True, "reason": "test"}

    monkeypatch.setattr("app.engines.drivers.model.segment_layer_from_data", fake_segment_layer)
    monkeypatch.setattr("app.engines.drivers.observations.targeted_refresh_driver_kpis", fake_targeted_refresh)
    monkeypatch.setattr(R, "_identity_for", fake_identity)

    with db_engine.connect() as conn:
        store_structure(conn, "NVDA", "us", structure, status="active", identity={"ok": True}, authored_by="test")
        read = {
            "ok": True,
            "symbol": "NVDA",
            "structure": {"version": 1, "status": "active"},
            "drivers": {
                "edge_computing_revenue_growth": {
                    "label": "Edge Computing revenue growth",
                    "reported": {"value": None, "period_end": None, "n_observations": 0},
                }
            },
            "audit": {
                "gate": {
                    "status": "blocked",
                    "blockers": [{
                        "code": "issuer_driver_missing_print_material",
                        "driver_id": "edge_computing_revenue_growth",
                        "text": "missing print",
                    }],
                }
            },
        }

        out = R.repair_read("NVDA", "us", read, conn)
        latest = latest_structure(conn, "NVDA", "us")["structure"]

    assert out["changed"] is True
    assert any(a.get("kind") == "remove_unobservable_theme_segment" for a in out["actions"])
    assert [s["id"] for s in latest["segments"]] == ["data_center"]
    assert latest["segments"][0]["weight"] == pytest.approx(1.0)


def _degraded_warning(code: str, did: str = "total_growth") -> dict:
    return {
        "ok": True,
        "symbol": "UBER",
        "structure": {"version": 1, "status": "active"},
        "price": {"spot": 100.0, "at_trend": 95.0},
        "drivers": {
            "total_growth": {
                "label": "Revenue growth",
                "unit": "pct",
                "kind": "growth",
                "reported": {"period_end": "2026-06-30", "value": 0.10},
                "trend": {"path": [0.10]},
                "price_implied": {"value": 0.14, "price_at": 100.0},
            }
        },
        "sensitivities": [{"driver_id": "total_growth", "span_pct": 0.6}],
        "evidence": {"total_growth": {"n": 1, "for": 1}},
        "fragile": [{"driver_id": "total_growth"}],
        "variant_perception": {"total_growth": {"price_implied": 0.14, "trend": 0.10, "delta": 0.04}},
        "audit": {"gate": {"status": "degraded", "warnings": [{
            "code": code,
            "driver_id": did,
            "text": "warning",
            "root_cause": "test",
        }]}}
    }


def test_targeted_refresh_uses_quarterly_fmp_segments_for_company_segment_growth(db_engine, monkeypatch):
    from app.engines.drivers.observations import targeted_refresh_driver_kpis

    structure = {
        "archetype": "hardware",
        "segments": [
            {"id": "iphone", "label": "iPhone", "weight": 0.65,
             "drivers": [{"id": "iphone_growth", "label": "iPhone revenue", "unit": "pct",
                          "kind": "growth", "history_source": "company_segments"}],
             "growth_expr": "iphone_growth"},
            {"id": "service", "label": "Service", "weight": 0.35,
             "drivers": [{"id": "service_growth", "label": "Service revenue growth", "unit": "pct",
                          "kind": "growth", "history_source": "company_segments"}],
             "growth_expr": "service_growth"},
        ],
        "margin_drivers": [{"id": "operating_margin", "unit": "ratio", "kind": "rate"}],
        "margin_expr": "operating_margin",
    }

    def fake_revenue_segmentation(symbol, *, structure="flat", period="annual"):  # noqa: ANN001
        assert symbol == "AAPL"
        if period != "quarterly":
            return []
        return [
            {"symbol": "AAPL", "fiscalYear": 2026, "period": "Q3", "date": "2026-06-27",
             "data": {"iPhone": 54252000000, "Service": 30739000000}},
            {"symbol": "AAPL", "fiscalYear": 2026, "period": "Q2", "date": "2026-03-28",
             "data": {"iPhone": 56994000000, "Service": 30976000000}},
            {"symbol": "AAPL", "fiscalYear": 2025, "period": "Q3", "date": "2025-06-28",
             "data": {"iPhone": 44582000000, "Service": 27423000000}},
        ]

    monkeypatch.setattr("app.integrations.fmp.get_revenue_segmentation", fake_revenue_segmentation)
    monkeypatch.setattr("app.integrations.fmp.last_error", lambda: None)

    with db_engine.connect() as conn:
        conn.execute(text("""CREATE TABLE IF NOT EXISTS company_facts
                             (symbol TEXT, concept TEXT, unit TEXT, value REAL, period_end TEXT,
                              fy INTEGER, fp TEXT, form TEXT, frame TEXT, filed TEXT, accn TEXT)"""))
        for pe, fp, value in (("2025-06-28", "Q3", 94036000000),
                              ("2026-03-28", "Q2", 111184000000),
                              ("2026-06-27", "Q3", 109417000000)):
            conn.execute(text("""INSERT INTO company_facts
                                 (symbol, concept, unit, value, period_end, fy, fp, form)
                                 VALUES ('AAPL', 'RevenueFromContractWithCustomerExcludingAssessedTax',
                                         'USD', :value, :pe, 2026, :fp, '10-Q')"""),
                         {"pe": pe, "fp": fp, "value": value})
        conn.commit()
        store_structure(conn, "AAPL", "us", structure, status="active", identity={"ok": True}, authored_by="test")
        conn.execute(text("""INSERT INTO driver_kpi_observations
                             (symbol, region, driver_id, period_end, cadence, value, unit, source, source_ref, quote)
                             VALUES
                             ('AAPL', 'us', 'iphone_growth', '2026-03-28', 'quarterly', 0.17, 'pct', 'transcript', 'old', 'old'),
                             ('AAPL', 'us', 'service_growth', '2026-03-28', 'quarterly', 0.17, 'pct', 'transcript', 'old', 'old')"""))
        conn.commit()

        out = targeted_refresh_driver_kpis("AAPL", "us", conn=conn,
                                           driver_ids={"iphone_growth", "service_growth"},
                                           require_current_period=True,
                                           releases=False, filings=False, transcripts=False)
        rows = conn.execute(text("""SELECT driver_id, period_end, value, source, quote
                                    FROM driver_kpi_observations
                                    WHERE symbol = 'AAPL' AND region = 'us'
                                      AND driver_id IN ('iphone_growth', 'service_growth')
                                      AND period_end = '2026-06-27'
                                    ORDER BY driver_id""")).fetchall()

    values = {r[0]: float(r[2]) for r in rows}
    assert out["remaining_stale"] == []
    assert len(rows) == 2
    assert values["iphone_growth"] == pytest.approx(54252000000 / 44582000000 - 1.0)
    assert values["service_growth"] == pytest.approx(30739000000 / 27423000000 - 1.0)
    assert {r[3] for r in rows} == {"company_segments"}
    assert all("a year earlier" in r[4] for r in rows)


def test_total_growth_can_be_sourced_from_xbrl_revenue(db_engine):
    from app.engines.drivers.observations import xbrl_observations

    with db_engine.connect() as conn:
        conn.execute(text("""CREATE TABLE IF NOT EXISTS company_facts
                             (symbol TEXT, concept TEXT, unit TEXT, value REAL, period_end TEXT,
                              fy INTEGER, fp TEXT, form TEXT, frame TEXT, filed TEXT, accn TEXT)"""))
        for pe, value in (("2025-12-31", 100.0), ("2026-12-31", 125.0)):
            conn.execute(text("""INSERT INTO company_facts
                                 (symbol, concept, unit, value, period_end, fy, fp, form, frame, filed, accn)
                                 VALUES ('TSM', 'Revenue', 'USD', :value, :pe, 2026, 'FY',
                                         '20-F', :frame, :filed, :accn)"""),
                         {"pe": pe, "value": value, "frame": f"CY{pe[:4]}",
                          "filed": f"{int(pe[:4]) + 1}-04-01", "accn": f"accn-{pe}"})
            conn.execute(text("""INSERT INTO company_facts
                                 (symbol, concept, unit, value, period_end, fy, fp, form, frame, filed, accn)
                                 VALUES ('TSM', 'Revenue', 'TWD', :value, :pe, 2026, 'FY',
                                         '20-F', :frame, :filed, :accn)"""),
                         {"pe": pe, "value": value * 32.0, "frame": f"CY{pe[:4]}",
                          "filed": f"{int(pe[:4]) + 1}-04-01", "accn": f"local-{pe}"})
        conn.commit()

        rows = xbrl_observations("TSM", conn, {"total_growth"})

    row = next(r for r in rows if r["driver_id"] == "total_growth")
    assert row["period_end"] == "2026-12-31"
    assert row["value"] == pytest.approx(0.25)
    assert row["source"] == "xbrl"


def test_consensus_growth_scales_local_currency_estimates_to_model_currency(db_engine):
    from app.engines.drivers.values import consensus_growth

    with db_engine.connect() as conn:
        conn.execute(text("""CREATE TABLE IF NOT EXISTS company_facts
                             (symbol TEXT, concept TEXT, unit TEXT, value REAL, period_end TEXT,
                              fy INTEGER, fp TEXT, form TEXT, frame TEXT, filed TEXT, accn TEXT)"""))
        conn.execute(text("""INSERT INTO company_facts
                             (symbol, concept, unit, value, period_end, fy, fp, form, frame, filed, accn)
                             VALUES
                             ('TSM', 'Revenue', 'TWD', 2894307700000, '2026-12-31', 2026, 'FY', '20-F', 'CY2026', '2027-04-01', 'local'),
                             ('TSM', 'Revenue', 'USD', 88268000000, '2026-12-31', 2026, 'FY', '20-F', 'CY2026', '2027-04-01', 'usd')"""))
        conn.execute(text("""INSERT INTO consensus_estimates
                             (symbol, region, period_type, period_end, rev_est_mean, eps_est_mean, num_analysts)
                             VALUES ('TSM', 'us', 'annual', '2027-12-31', 3806872700000, 323.3, 8)"""))
        conn.commit()

        path, basis = consensus_growth("TSM", conn, {"hist": {"latest_revenue": 88268000000}})

    scaled = 3806872700000 * (88268000000 / 2894307700000)
    assert path[0] == pytest.approx(scaled / 88268000000 - 1.0)
    assert "converted from TWD to USD" in basis["basis"]


def test_opex_ratio_can_be_derived_from_gross_profit_minus_operating_income(db_engine):
    from app.engines.drivers.observations import xbrl_observations

    with db_engine.connect() as conn:
        conn.execute(text("""CREATE TABLE IF NOT EXISTS company_facts
                             (symbol TEXT, concept TEXT, unit TEXT, value REAL, period_end TEXT,
                              fy INTEGER, fp TEXT, form TEXT, frame TEXT, filed TEXT, accn TEXT)"""))
        for concept, value in (("Revenue", 100.0), ("GrossProfit", 56.0),
                               ("ProfitLossFromOperatingActivities", 45.0)):
            conn.execute(text("""INSERT INTO company_facts
                                 (symbol, concept, unit, value, period_end, fy, fp, form, frame, filed, accn)
                                 VALUES ('TSM', :concept, 'USD', :value, '2026-12-31', 2026, 'FY',
                                         '20-F', 'CY2026', '2027-04-01', :accn)"""),
                         {"concept": concept, "value": value, "accn": concept})
        conn.commit()

        rows = xbrl_observations("TSM", conn, {"opex_ratio"})

    row = next(r for r in rows if r["driver_id"] == "opex_ratio")
    assert row["period_end"] == "2026-12-31"
    assert row["value"] == pytest.approx(0.11)
    assert "GrossProfit-ProfitLossFromOperatingActivities" in row["quote"]


def test_repair_rewrites_inverted_margin_expression(db_engine):
    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", _structure(), status="draft", identity={"ok": True}, authored_by="test")
        out = R.repair_read("UBER", "us", _blocked("math_direction_inverted", "adjusted_ebitda_margin"), conn)
        cur = latest_structure(conn, "UBER", "us")

    assert out["ok"] is True and out["changed"] is True
    assert out["actions"][0]["kind"] == "rewrite_margin_expr"
    assert cur["version"] == 2
    assert cur["structure"]["margin_expr"] == "adjusted_ebitda_margin"
    assert cur["structure"]["margin_drivers"][0]["kind"] == "rate"


def test_repair_replaces_invalid_margin_ratio_with_operating_margin(db_engine):
    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", _structure("adjusted_ebitda_margin"), status="draft", identity={"ok": True}, authored_by="test")
        out = R.repair_read("UBER", "us", _blocked("accounting_ratio_out_of_bounds", "adjusted_ebitda_margin"), conn)
        cur = latest_structure(conn, "UBER", "us")

    assert out["ok"] is True and out["changed"] is True
    assert out["actions"][0]["kind"] == "replace_invalid_margin_with_operating_margin"
    assert cur["structure"]["margin_expr"] == "operating_margin"
    assert cur["structure"]["margin_basis"] == "operating_margin"
    assert cur["structure"]["margin_drivers"][0]["id"] == "operating_margin"


def test_repair_refreshes_missing_print_material_driver_then_demotes(db_engine, monkeypatch):
    structure = _structure()
    structure["segments"] = [{
        "id": "compute",
        "label": "Compute",
        "weight": 1.0,
        "drivers": [{"id": "edge_computing_growth", "label": "Edge computing growth", "unit": "pct", "kind": "growth"}],
        "growth_expr": "edge_computing_growth",
    }]
    calls: list[dict] = []

    def fake_refresh(symbol, region="us", *, driver_ids=None, conn=None, require_current_period=False, **_kwargs):  # noqa: ANN001
        calls.append({
            "symbol": symbol,
            "region": region,
            "driver_ids": sorted(driver_ids or []),
            "require_current_period": require_current_period,
        })
        return {"ok": False, "strategy": "targeted", "company_segments": 0}

    monkeypatch.setattr("app.engines.drivers.observations.targeted_refresh_driver_kpis", fake_refresh)
    read = {
        "drivers": {
            "edge_computing_growth": {
                "label": "Edge computing growth",
                "reported": {"value": None, "period_end": None, "n_observations": 0},
            }
        },
        "audit": {"gate": {"status": "blocked", "blockers": [{
            "code": "issuer_driver_missing_print_material",
            "driver_id": "edge_computing_growth",
            "root_cause": "driver_missing_dated_print",
        }]}},
    }

    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", structure, status="active", identity={"ok": True}, authored_by="test")
        out = R.repair_read("UBER", "us", read, conn)
        cur = latest_structure(conn, "UBER", "us")

    assert calls == [{
        "symbol": "UBER",
        "region": "us",
        "driver_ids": ["edge_computing_growth"],
        "require_current_period": False,
    }]
    assert out["ok"] is True and out["changed"] is True and out["unfixed"] == []
    assert [a["kind"] for a in out["actions"]] == ["targeted_refresh_driver_kpis", "collapse_stale_segment_to_growth"]
    assert cur["structure"]["segments"][0]["growth_expr"] == "compute_growth"
    assert cur["structure"]["segments"][0]["drivers"][0]["id"] == "compute_growth"


def test_repair_creates_driver_specific_watch_for_usefulness_gap(db_engine):
    from app.engines.drivers import watches as W

    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", _structure("adjusted_ebitda_margin"), status="active", identity={"ok": True}, authored_by="test")
        out = R.repair_read("UBER", "us", _degraded_warning("usefulness_missing_watch"), conn)
        row = conn.execute(text("""
            SELECT driver_id, label, conditions_json, created_by
            FROM driver_watches
            WHERE symbol = 'UBER' AND region = 'us'
        """)).fetchone()
        conn.execute(text("""
            INSERT INTO driver_kpi_observations
              (symbol, region, driver_id, period_end, value, unit, source, source_ref)
            VALUES
              ('UBER', 'us', 'total_growth', '2026-06-30', 0.16, 'pct', 'company_segments', 'test')
        """))
        evaluated = W.evaluate(conn, {
            "id": 1,
            "symbol": "UBER",
            "driver_id": row[0],
            "label": row[1],
            "conditions": json.loads(row[2]) if isinstance(row[2], str) else row[2],
        })

    assert out["ok"] is True and out["changed"] is True
    assert out["actions"][0]["kind"] == "ensure_driver_watch"
    assert row[0] == "total_growth"
    assert row[1] == "Next Revenue growth print"
    conds = json.loads(row[2]) if isinstance(row[2], str) else row[2]
    assert conds[0]["kind"] == "driver_print"
    assert row[3] == "usefulness_repair"
    assert evaluated["conditions"][0]["last_print"]["period"] == "2026-06-30"


def test_repair_refreshes_case_cache_for_usefulness_gap_without_llm(db_engine, monkeypatch):
    from app.engines.drivers import case as C

    def fake_generate(pack, model=None):  # noqa: ANN001
        raise AssertionError("case repair should not spend model credits")

    monkeypatch.setattr(C, "generate", fake_generate)
    with db_engine.connect() as conn:
        store_structure(conn, "UBER", "us", _structure("adjusted_ebitda_margin"), status="active", identity={"ok": True}, authored_by="test")
        out = R.repair_read("UBER", "us", _degraded_warning("usefulness_missing_case"), conn)
        stored = conn.execute(text("SELECT payload FROM driver_cases WHERE symbol = 'UBER' AND region = 'us'")).scalar()

    payload = json.loads(stored) if isinstance(stored, str) else stored
    assert out["ok"] is True and out["changed"] is True
    assert out["actions"][0]["kind"] == "refresh_driver_case"
    assert out["actions"][0]["after"]["ok"] is True
    assert out["actions"][0]["after"]["deterministic"] is True
    assert payload["model"] == "deterministic_case_bridge"
    assert payload["bear_drivers"] == ["total_growth"]


def test_case_credit_diagnosis_still_names_anthropic():
    out = R._llm_provider_diagnosis({
        "ok": False,
        "reason": "llm_unavailable",
        "error": "Error code: 400 - Your credit balance is too low to access the Anthropic API.",
    })

    assert out["provider"] == "Anthropic"
    assert out["repair_status"] == "anthropic_credits_required"


def test_repair_quarantines_invalid_provider_observation_rows(db_engine):
    driver_id = "server_products_and_cloud_services_growth"
    st = _structure("adjusted_ebitda_margin")
    st["segments"][0]["drivers"][0].update({
        "id": driver_id,
        "label": "Server products and cloud services revenue growth",
        "stated_as": "server products and cloud services revenue growth",
        "history_source": "press_release",
    })
    st["segments"][0]["growth_expr"] = driver_id
    read = _degraded_warning("provider_contradiction", driver_id)
    with db_engine.connect() as conn:
        store_structure(conn, "MSFT", "us", st, status="active", identity={"ok": True}, authored_by="test")
        conn.execute(text("""
            INSERT INTO driver_kpi_observations
              (symbol, region, driver_id, period_end, value, unit, source, source_ref, quote)
            VALUES
              ('MSFT', 'us', :driver_id, '2026-06-30', 0.18, 'pct', 'press_release', 'bad',
               'Revenue increased $50.1 billion or 18% driven by growth in Microsoft Cloud.'),
              ('MSFT', 'us', :driver_id, '2026-06-30', 0.31, 'pct', 'filing', 'good',
               'Server products and cloud services revenue increased $31.0 billion or 31% driven by Azure and other cloud services.')
        """), {"driver_id": driver_id})
        out = R.repair_read("MSFT", "us", read, conn)
        rows = conn.execute(text("""
            SELECT source_ref
            FROM driver_kpi_observations
            WHERE symbol = 'MSFT' AND region = 'us' AND driver_id = :driver_id
            ORDER BY source_ref
        """), {"driver_id": driver_id}).fetchall()

    assert out["ok"] is True and out["changed"] is True
    action = next(a for a in out["actions"] if a["kind"] == "quarantine_invalid_provider_observations")
    assert action["after"]["deleted"] == 1
    assert [r[0] for r in rows] == ["good"]


def test_medium_provider_conflict_triggers_quarantine_repair(db_engine):
    driver_id = "linkedin_revenue_growth"
    st = _structure("adjusted_ebitda_margin")
    st["segments"][0]["drivers"][0].update({
        "id": driver_id,
        "label": "LinkedIn revenue growth",
        "stated_as": "LinkedIn revenue growth",
        "history_source": "filing",
    })
    st["segments"][0]["growth_expr"] = driver_id
    read = _degraded_warning("provider_contradiction", driver_id)
    read["audit"] = {
        "gate": {"status": "pass", "warnings": [], "blockers": []},
        "flags": [{
            "code": "provider_conflict",
            "severity": "medium",
            "driver_id": driver_id,
            "text": "providers disagree",
        }],
    }
    with db_engine.connect() as conn:
        store_structure(conn, "MSFT", "us", st, status="active", identity={"ok": True}, authored_by="test")
        conn.execute(text("""
            INSERT INTO driver_kpi_observations
              (symbol, region, driver_id, period_end, value, unit, source, source_ref, quote)
            VALUES
              ('MSFT', 'us', :driver_id, '2026-06-30', 0.11, 'pct', 'filing', 'good',
               'LinkedIn revenue increased 11%.'),
              ('MSFT', 'us', :driver_id, '2026-06-30', 0.14, 'pct', 'press_release', 'bad',
               'Revenue in Productivity and Business Processes was $37.8 billion and increased 14%.')
        """), {"driver_id": driver_id})
        out = R.repair_read("MSFT", "us", read, conn)
        rows = conn.execute(text("""
            SELECT source_ref
            FROM driver_kpi_observations
            WHERE symbol = 'MSFT' AND region = 'us' AND driver_id = :driver_id
            ORDER BY source_ref
        """), {"driver_id": driver_id}).fetchall()

    assert C._needs_integrity_repair(read["audit"]) is True
    assert out["ok"] is True and out["changed"] is True
    action = next(a for a in out["actions"] if a["kind"] == "quarantine_invalid_provider_observations")
    assert action["after"]["deleted"] == 1
    assert [r[0] for r in rows] == ["good"]


def test_invalid_displayed_observation_triggers_quarantine_repair(db_engine):
    driver_id = "mac_growth"
    st = _structure("adjusted_ebitda_margin")
    st["segments"][0]["drivers"][0].update({
        "id": driver_id,
        "label": "Mac revenue growth",
        "stated_as": "Mac revenue",
        "history_source": "company_segments",
    })
    st["segments"][0]["growth_expr"] = driver_id
    read = {
        "audit": {"gate": {"status": "blocked", "blockers": [{
            "code": "invalid_displayed_observation",
            "driver_id": driver_id,
            "text": "bad displayed row",
        }]}}
    }
    with db_engine.connect() as conn:
        store_structure(conn, "AAPL", "us", st, status="active", identity={"ok": True}, authored_by="test")
        conn.execute(text("""
            INSERT INTO driver_kpi_observations
              (symbol, region, driver_id, period_end, value, unit, source, source_ref, quote)
            VALUES
              ('AAPL', 'us', :driver_id, '2026-03-28', 0.17, 'pct', 'transcript', 'bad',
               'John Ternus: Thanks, Tim, and thanks to everyone on the call. Stepping into the role of CEO is an honor.'),
              ('AAPL', 'us', :driver_id, '2025-06-28', 0.071, 'pct', 'company_segments', 'good',
               'segment revenue 7,391,000,000 vs 6,900,000,000 in the year earlier quarter')
        """), {"driver_id": driver_id})
        out = R.repair_read("AAPL", "us", read, conn)
        rows = conn.execute(text("""
            SELECT source_ref
            FROM driver_kpi_observations
            WHERE symbol = 'AAPL' AND region = 'us' AND driver_id = :driver_id
            ORDER BY source_ref
        """), {"driver_id": driver_id}).fetchall()

    assert out["ok"] is True and out["changed"] is True
    action = next(a for a in out["actions"] if a["kind"] == "quarantine_invalid_provider_observations")
    assert action["after"]["deleted"] == 1
    assert [r[0] for r in rows] == ["good"]


def test_provider_quarantine_keeps_computed_company_segment_growth():
    driver = {
        "id": "mobility_growth",
        "label": "Mobility revenue growth",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
    }
    quote = "segment revenue 29,670,000,000 vs 25,087,000,000 in the prior fiscal year"

    assert R._bad_observation_reason(driver, 0.18268426, "pct", "company_segments", quote) is None


def test_provider_quarantine_keeps_computed_xbrl_ratio():
    driver = {
        "id": "opex_ratio",
        "label": "GAAP operating expenses to revenue",
        "unit": "ratio",
        "kind": "cost",
        "history_source": "xbrl",
    }
    quote = "GrossProfit-ProfitLossFromOperatingActivities = 123000000 / Revenue 1000000000"

    assert R._bad_observation_reason(driver, 0.123, "ratio", "xbrl", quote) is None


def test_provider_quarantine_keeps_computed_fmp_statement_rows():
    margin_driver = {
        "id": "gross_margin",
        "label": "Gross margin",
        "unit": "ratio",
        "kind": "rate",
        "history_source": "xbrl",
    }
    growth_driver = {
        "id": "total_growth",
        "label": "Revenue growth",
        "unit": "pct",
        "kind": "growth",
        "history_source": "xbrl",
    }

    assert R._bad_observation_reason(
        margin_driver,
        0.70,
        "ratio",
        "fmp_statement",
        "Financial Modeling Prep income statement TWD: gross profit margin; gross profit 84 / revenue 120",
    ) is None
    assert R._bad_observation_reason(
        growth_driver,
        0.20,
        "pct",
        "fmp_statement",
        "Financial Modeling Prep income statement TWD: revenue growth; revenue 120 vs 100 a year earlier",
    ) is None


def test_provider_quarantine_keeps_deterministic_source_computations():
    growth_driver = {
        "id": "other_bets_growth",
        "label": "Other Bets revenue growth",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
    }
    margin_driver = {
        "id": "north_america_operating_margin",
        "label": "North America segment operating income margin",
        "unit": "ratio",
        "kind": "rate",
        "history_source": "press_release",
    }

    assert R._bad_observation_reason(
        growth_driver,
        0.024,
        "pct",
        "press_release",
        "derived: Other Bets revenue 382 vs 373 a year earlier. Other Bets | 373 | | | 382 | | |",
    ) is None
    assert R._bad_observation_reason(
        growth_driver,
        0.04657534,
        "pct",
        "press_release",
        "Other Bets | 373 | | | 382 | | | | | | | | | | | | a year earlier: Other Bets | 365 | | | $ | 373 | | | | | |",
    ) is None
    assert R._bad_observation_reason(
        margin_driver,
        0.0783,
        "ratio",
        "press_release",
        "derived: North America operating income 9,100,000,000 / North America sales 116,200,000,000.",
    ) is None


def test_provider_quarantine_rejects_ambiguous_derived_multi_period_growth():
    driver = {
        "id": "iphone_growth",
        "label": "iPhone revenue growth",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
    }
    quote = (
        "derived: iPhone revenue 160,561 vs 196,515 a year earlier. "
        "iPhone $ | 54,252 | | | $ | 44,582 | | | $ | 196,515 | | | $ | 160,561"
    )

    assert R._bad_observation_reason(
        driver,
        -0.18295804,
        "pct",
        "press_release",
        quote,
    ) == "ambiguous_multi_period_derived_growth"


def test_provider_quarantine_rejects_guidance_and_impossible_computed_ratio():
    driver = {
        "id": "non_gaap_operating_margin",
        "label": "Non-GAAP operating margin",
        "unit": "ratio",
        "kind": "rate",
        "history_source": "xbrl",
    }

    assert R._bad_observation_reason(
        driver,
        7897334.5,
        "ratio",
        "press_release",
        "derived: Non-GAAP operating income 16,000,000,000 / Non-GAAP sales 2,026. Fourth quarter fiscal year 2026 Non-GAAP operating income guidance of approximately 66 percent of projected revenue.",
    ) == "guidance_not_reported_print"
    assert R._bad_observation_reason(
        driver,
        1.0,
        "ratio",
        "transcript",
        "derived: Non-GAAP operating income 77 / Non-GAAP sales 77. Consolidated revenue was $16 billion and non-GAAP operating income was $11 billion.",
    ) == "computed_ratio_out_of_bounds"


def test_provider_quarantine_keeps_driver_specific_release_table_row():
    driver = {
        "id": "third_party_seller_services_growth",
        "label": "Third-party seller services revenue growth",
        "unit": "pct",
        "kind": "growth",
        "history_source": "press_release",
    }
    quote = "Third-party seller services (3) | $45,103 | $38,251 | 18 | %"

    assert R._bad_observation_reason(driver, 0.18, "pct", "press_release", quote) is None


def test_provider_quarantine_accepts_net_sales_driver_sourced_as_revenue():
    driver = {
        "id": "third_party_seller_services_growth",
        "label": "Third-Party Seller Services net sales growth",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
        "segment": "third_party_seller_services",
    }
    segment_quote = "Third-Party Seller Services revenue 46,780,000,000 vs 40,348,000,000 a year earlier"
    table_quote = "Third-party seller services (3) | $ | 41,578 | | $ | 46,780 | | 16 | %"

    assert R._bad_observation_reason(driver, 0.1594131, "pct", "company_segments", segment_quote) is None
    assert R._bad_observation_reason(driver, 0.16, "pct", "press_release", table_quote) is None


def test_provider_quarantine_accepts_yoy_suffix_segment_aliases():
    semi = {
        "id": "semiconductor_solutions_growth",
        "label": "Semiconductor solutions revenue growth YoY",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
        "segment": "semiconductor_solutions",
    }
    infra = {
        "id": "infrastructure_software_growth",
        "label": "Infrastructure software revenue growth YoY",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
        "segment": "infrastructure_software",
    }

    assert R._bad_observation_reason(
        semi,
        1.2735108,
        "pct",
        "company_segments",
        "Semiconductor Solutions revenue 20,839,000,000 vs 9,166,000,000 a year earlier",
    ) is None
    assert R._bad_observation_reason(
        infra,
        0.28971413,
        "pct",
        "company_segments",
        "Infrastructure Software revenue 8,752,000,000 vs 6,786,000,000 a year earlier",
    ) is None
    assert R._bad_observation_reason(
        infra,
        0.29,
        "pct",
        "press_release",
        "Infrastructure software | | 8,752 | | | 30 | | | | | | | | 6,786 | | | 43 | | | +29 | %",
    ) is None
    assert R._bad_observation_reason(
        semi,
        0.70,
        "pct",
        "press_release",
        "(Dollars in millions) | | Q3 26 | | | | Q3 25 | | Change Semiconductor solutions | | $ | 20,839 | | | 70 | % | | | | | | | $ | 9,166 | | | 57 | % | | +127 | %",
    ) == "reported_number_not_growth_change"
    assert R._bad_observation_reason(
        semi,
        1.27,
        "pct",
        "press_release",
        "(Dollars in millions) | | Q3 26 | | | | Q3 25 | | Change Semiconductor solutions | | $ | 20,839 | | | 70 | % | | | | | | | $ | 9,166 | | | 57 | % | | +127 | %",
    ) is None


def test_provider_quarantine_accepts_company_segment_source_lineage_without_exact_label_alias():
    driver = {
        "id": "aws_net_sales_growth",
        "label": "AWS net sales",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
        "segment": "amazon_web_services",
    }
    quote = "Amazon Web Services revenue 42,232,000,000 vs 30,873,000,000 a year earlier"

    assert R._bad_observation_reason(driver, 0.36792666, "pct", "company_segments", quote) is None


def test_provider_quarantine_rejects_full_segment_print_for_rest_of_segment_residual():
    driver = {
        "id": "intelligent_cloud_growth",
        "label": "Intelligent Cloud revenue growth (rest of segment)",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
        "segment": "intelligent_cloud",
    }
    quote = "segment revenue 137,791,000,000 vs 106,265,000,000 in the prior fiscal year"

    assert R._bad_observation_reason(driver, 0.29667342, "pct", "company_segments", quote) == "quote_not_specific_to_driver"


def test_provider_quarantine_rejects_table_alias_without_reported_number():
    driver = {
        "id": "third_party_seller_services_growth",
        "label": "Third-Party Seller Services net sales growth",
        "unit": "pct",
        "kind": "growth",
        "history_source": "press_release",
        "segment": "third_party_seller_services",
    }
    quote = "Third-party seller services (3) | $ | 41,578 | | $ | 46,780 | | 16 | %"

    assert R._bad_observation_reason(driver, 0.25, "pct", "press_release", quote) == "reported_number_not_in_quote"


def test_provider_quarantine_keeps_deterministic_derived_identity_row():
    driver = {
        "id": "mobility_revenue_margin_change",
        "label": "Mobility Revenue Margin",
        "unit": "pct",
        "kind": "mix",
        "history_source": "derived",
    }
    quote = "identity:mobility:2026-06-30"

    assert R._bad_observation_reason(driver, -0.166667, "pct", "derived", quote) is None


def test_provider_quarantine_rejects_wrong_topic_transcript_row():
    driver = {
        "id": "ipad_growth",
        "label": "iPad revenue growth",
        "stated_as": "iPad revenue",
        "unit": "pct",
        "kind": "growth",
        "history_source": "company_segments",
    }
    quote = "John Ternus: Thanks, Tim, and thanks to everyone on the call. Stepping into the role of CEO is an honor."

    assert R._bad_observation_reason(driver, 0.17, "pct", "transcript", quote) == "quote_not_specific_to_driver"


def test_provider_quarantine_rejects_total_revenue_number_before_driver_label():
    driver = {
        "id": "more_personal_computing_growth",
        "label": "More Personal Computing revenue growth",
        "unit": "pct",
        "kind": "growth",
    }
    quote = (
        "Revenue increased $50.1 billion or 18% driven by growth in Microsoft Cloud. "
        "More Personal Computing revenue decreased $2.9 billion or 3%."
    )

    assert R._bad_observation_reason(driver, 0.18, "pct", "filing", quote) == "reported_number_not_local_to_driver"


def test_provider_quarantine_accepts_single_token_stated_as_match():
    driver = {
        "id": "linkedin_revenue_growth",
        "label": "LinkedIn revenue growth",
        "stated_as": "LinkedIn revenue growth",
        "unit": "pct",
        "kind": "growth",
    }
    quote = "LinkedIn revenue increased 11%."

    assert R._bad_observation_reason(driver, 0.11, "pct", "filing", quote) is None


def test_provider_quarantine_rejects_margin_quote_as_revenue_growth():
    driver = {
        "id": "infrastructure_software_growth",
        "label": "Infrastructure software revenue growth",
        "unit": "pct",
        "kind": "growth",
    }
    quote = "Infrastructure Software gross margin was 69% of revenue for the fiscal quarter."

    assert R._bad_observation_reason(driver, 0.69, "pct", "filing", quote) == "quote_states_margin_not_revenue_growth"
