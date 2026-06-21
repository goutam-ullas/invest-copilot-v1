"""Tests for the full-model spreadsheet export.

Tier-1 foundation: the additive `return_projection` hook on `_project_scenario`
MUST be byte-identical to the pre-change behaviour when the flag is off (the
load-bearing rule — `_project_scenario` has positional call sites that must not
break). These tests need no DB: they call the pure projection function with a
synthetic `historical` dict.
"""
from __future__ import annotations

import copy
import io

from app.engines.forward_model import _project_scenario


def _synthetic_historical() -> dict:
    return {
        "rev_cagr_5y": 0.12,
        "rev_std_dev": 0.05,
        "ebitda_margin_avg": 0.28,
        "ebitda_margin_latest": 0.30,
        "ebitda_margin_trend": 0.005,
        "capex_pct_rev_avg": 0.05,
        "nwc_delta_approx": 0.02,
        "effective_tax_rate": 0.21,
        "share_growth_annual": 0.01,
        "latest_revenue": 50_000.0,
        "shares_outstanding": 1_000.0,
        "total_debt": 8_000.0,
        "cash": 3_000.0,
        "sector": "Technology",
        "hist_roic": 0.18,
        "da_pct_rev": 0.04,
    }


def test_return_projection_is_byte_identical_when_off():
    """Flag-off result has no `_projection` key and equals the flag-on result
    minus that key — proving the additive contract + that the 3 positional
    callers are unaffected."""
    hist = _synthetic_historical()
    for scenario in ("bear", "base", "bull"):
        off = _project_scenario(copy.deepcopy(hist), scenario, None, wacc=0.09)
        on = _project_scenario(copy.deepcopy(hist), scenario, None, wacc=0.09,
                               return_projection=True)
        assert "_projection" not in off
        assert "_projection" in on
        # Every other key identical (the additive guarantee).
        on_without = {k: v for k, v in on.items() if k != "_projection"}
        assert on_without == off, f"{scenario}: return_projection changed the core result"


def test_projection_shape_and_reconciliation():
    """The `_projection` block has the year-by-year table + terminal + bridge,
    and the bridge reconciles: pv_fcfs + pv_terminal - net_debt == intrinsic_equity."""
    hist = _synthetic_historical()
    r = _project_scenario(copy.deepcopy(hist), "base", None, wacc=0.09,
                          return_projection=True)
    proj = r["_projection"]
    years = proj["years"]
    assert len(years) == r["projection_years"]
    assert years[0]["year"] == 1
    # Each row carries the cells the spreadsheet needs.
    for row in years:
        for key in ("year", "growth", "revenue", "margin", "ebitda",
                    "reinvestment", "fcf", "wacc", "discount_factor", "pv_fcf"):
            assert key in row
    # Terminal decomposition present + weights sum to 1.
    term = proj["terminal"]
    assert abs(term["tv_weight_gordon"] + term["tv_weight_exit"] - 1.0) < 1e-9
    assert term["terminal_value"] == r["terminal_value"]
    # Equity bridge reconciles to the headline intrinsic value (rounding-tolerant).
    bridge = proj["bridge"]
    recomputed = bridge["pv_fcfs"] + bridge["pv_terminal"] - bridge["net_debt"]
    assert abs(recomputed - bridge["intrinsic_equity"]) <= 2.0
    assert bridge["intrinsic_equity"] == r["intrinsic_value"]
    # The summary `present_value_fcfs` equals the bridge pv_fcfs.
    assert bridge["pv_fcfs"] == r["present_value_fcfs"]


def _synthetic_full_model() -> dict:
    """A FullModel dict built from a real engine projection (no DB) — exercises
    the workbook renderer end-to-end."""
    hist = _synthetic_historical()
    scenarios = {}
    for sc in ("bear", "base", "bull"):
        r = _project_scenario(copy.deepcopy(hist), sc, None, wacc=0.09, return_projection=True)
        scenarios[sc] = {
            "probability": {"bear": 0.25, "base": 0.5, "bull": 0.25}[sc],
            "wacc": 0.09,
            "drivers": {"revenue_growth_cagr": 0.12, "margin_y5": 0.30,
                        "wacc_override": 0.09, "terminal_growth": 0.025, "exit_multiple": 16},
            "projection": r["_projection"],
            "dcf_implied": r["implied_price"],
            "published_price": r["implied_price"],
            "effective_tax_rate": r["effective_tax_rate"],
        }
    _b = scenarios["base"]; _bp = _b["projection"]
    _by = _bp["years"]; _bt = _bp["terminal"]; _bb = _bp["bridge"]
    base_model = {
        "rev0": _by[0]["revenue"] / (1 + _by[0]["growth"]),
        "n_years": len(_by),
        "tax_rate": _b["effective_tax_rate"], "capex_pct": 0.05, "nwc_pct": 0.02,
        "net_debt": _bb["net_debt"], "diluted_shares": _bb["diluted_shares"],
        "wacc": 0.09, "terminal_growth": 0.025, "exit_multiple": 16,
        "tv_weight_gordon": _bt["tv_weight_gordon"], "tv_weight_exit": _bt["tv_weight_exit"],
        "years": [{"year": y["year"], "growth": y["growth"], "margin": y["margin"]} for y in _by],
    }
    return {
        "symbol": "TEST", "view": "POSITIVE", "conviction": 72,
        "thesis_one_liner": "synthetic", "generated_at": "2026-06-21",
        "currency": "USD", "current_price": 100.0, "base_model": base_model,
        "wacc_buildup": {"risk_free": 0.042, "beta": 1.1, "erp": 0.05,
                         "size_premium": 0.0, "cost_of_equity": 0.097,
                         "cost_of_debt": 0.05, "effective_tax_rate": 0.21,
                         "equity_weight": 0.85, "debt_weight": 0.15,
                         "wacc_method": "after_tax", "wacc": 0.09},
        "scenarios": scenarios,
        "blend": {"dcf_base_price": scenarios["base"]["dcf_implied"],
                  "published_base_price": scenarios["base"]["published_price"],
                  "probability_weighted_published": 110.0, "headline_target": 120.0,
                  "upside_pct": 20.0, "note": "blend note"},
        "sensitivity": {"wacc_values": [0.07, 0.08, 0.09, 0.10, 0.11],
                        "terminal_growth_values": [0.015, 0.02, 0.025, 0.03, 0.035],
                        "grid": [[150, 140, 130, 120, 110]] * 5},
        "sources": {"buckets": [{"title": "Filings", "items": ["10-K 2025"]}]},
        "disclaimer": "Research, not advice.",
    }


def test_model_to_xlsx_produces_a_valid_workbook():
    """The renderer yields openable bytes with the expected sheets and the
    base-case implied price written on the Scenarios sheet."""
    try:
        from openpyxl import load_workbook
    except Exception:
        import pytest
        pytest.skip("openpyxl not installed")
    from app.engines.model_xlsx import model_to_xlsx

    fm = _synthetic_full_model()
    xb = model_to_xlsx(fm, formulas=False)
    assert xb and isinstance(xb, bytes) and len(xb) > 1000

    wb = load_workbook(io.BytesIO(xb))
    for sheet in ("Cover", "Inputs", "DCF Projection", "WACC build-up",
                  "Terminal Value", "Blend & Reconciliation", "Scenarios", "Sensitivity"):
        assert sheet in wb.sheetnames, f"missing sheet {sheet}"
    # year-by-year present: column A of the DCF Projection sheet contains the
    # year index 1 somewhere (under the note + header).
    proj_ws = wb["DCF Projection"]
    col_a = [proj_ws.cell(row=r, column=1).value for r in range(1, 40)]
    assert 1 in col_a, "year-1 row missing from DCF Projection"
    # published base price reconciles between FullModel and the Scenarios sheet
    base_price = fm["scenarios"]["base"]["published_price"]
    scn = wb["Scenarios"]
    found = [scn.cell(row=r, column=2).value for r in range(2, 6)]
    assert base_price in found


def test_inputs_roundtrip_parse():
    """Export → edit the Inputs sheet Base column → parse_inputs_sheet reads the
    edit back into canonical keys (the round-trip 'file back')."""
    try:
        from openpyxl import load_workbook
    except Exception:
        import pytest
        pytest.skip("openpyxl not installed")
    from app.engines.model_xlsx import model_to_xlsx
    from app.engines.model_export import parse_inputs_sheet

    xb = model_to_xlsx(_synthetic_full_model(), formulas=False)
    wb = load_workbook(io.BytesIO(xb))
    ws = wb["Inputs"]
    # Row 2 = "Revenue growth (CAGR)", Base column = C(3). Edit it.
    assert str(ws.cell(row=2, column=1).value).startswith("Revenue growth")
    ws.cell(row=2, column=3).value = 0.18
    ws.cell(row=4, column=3).value = 0.085  # WACC row
    edited = io.BytesIO()
    wb.save(edited)

    drivers = parse_inputs_sheet(edited.getvalue())
    assert drivers.get("revenue_growth_cagr") == 0.18
    assert drivers.get("wacc_override") == 0.085
    # untouched rows still parsed
    assert "margin_y5" in drivers


def _mirror_simplified_dcf(bm: dict) -> float:
    """Python mirror of the EXACT formulas written on the Live DCF sheet — so the
    test verifies the math the Excel formulas encode (openpyxl can't evaluate)."""
    rev = bm["rev0"]; wacc = bm["wacc"]; tg = bm["terminal_growth"]; xm = bm["exit_multiple"]
    tax = bm["tax_rate"]; capex = bm["capex_pct"]; nwc = bm["nwc_pct"]
    wg = bm["tv_weight_gordon"]; we = bm["tv_weight_exit"]
    pv = 0.0; ebitda_n = fcf_n = 0.0; t_n = 0
    for y in bm["years"]:
        g, mg, t = y["growth"], y["margin"], y["year"]
        rev = rev * (1 + g)
        ebitda = rev * mg
        fcf = ebitda * (1 - tax) - rev * capex - rev * nwc
        pv += fcf / (1 + wacc) ** t
        ebitda_n, fcf_n, t_n = ebitda, fcf, t
    tv = (fcf_n * (1 + tg) / (wacc - tg)) * wg + (ebitda_n * xm) * we
    ev = pv + tv / (1 + wacc) ** t_n
    return (ev - bm["net_debt"]) / bm["diluted_shares"]


def test_live_formula_sheet_structure_and_math():
    """formulas=True adds an editable Live DCF sheet whose formulas are present
    and whose encoded math (via the Python mirror) is a sane, positive value in
    the ballpark of the engine's base case."""
    try:
        from openpyxl import load_workbook
    except Exception:
        import pytest
        pytest.skip("openpyxl not installed")
    from app.engines.model_xlsx import model_to_xlsx

    fm = _synthetic_full_model()
    bm = fm["base_model"]
    xb = model_to_xlsx(fm, formulas=True)
    wb = load_workbook(io.BytesIO(xb))
    assert "Live DCF (editable)" in wb.sheetnames
    ld = wb["Live DCF (editable)"]
    # Inputs + first revenue formula reference cells on THIS sheet.
    assert str(ld["D15"].value).startswith("=$B$3*(1+B15)")
    # The implied price is a formula (not a literal).
    col_b = [ld.cell(row=r, column=2).value for r in range(15, 60)]
    assert any(isinstance(v, str) and v.startswith("=B") and v.endswith("/$B$11") for v in col_b), \
        "implied-price formula missing"
    # The math the formulas encode is sane + in the ballpark of the engine base.
    price = _mirror_simplified_dcf(bm)
    engine_base = fm["scenarios"]["base"]["dcf_implied"]
    assert price > 0 and price == price  # positive + finite
    assert 0.4 * engine_base <= price <= 2.5 * engine_base, \
        f"simplified DCF {price} not in ballpark of engine {engine_base}"
