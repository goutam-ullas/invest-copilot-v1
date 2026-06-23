# app/engines/model_xlsx.py
"""Render a FullModel dict (from model_export.build_full_model) into a
Damodaran-style multi-sheet Excel workbook.

Tier 1 = values (every cell a literal number straight from the engine, so the
workbook matches Dawo exactly). Tier 2 (`formulas=True`) will write live Excel
formulas keyed off the Inputs sheet; until then it falls back to values.

Sheets: Cover · Inputs · DCF Projection · WACC build-up · Terminal Value ·
Blend / Reconciliation · Scenarios · Sensitivity.

Never raises — returns None on failure (e.g. openpyxl missing).
"""
from __future__ import annotations

import io
import logging

log = logging.getLogger(__name__)

_PCT = "0.0%"
_MONEY = "$#,##0"
_MONEY2 = "$#,##0.00"
_MULT = '0.0"×"'
_FACT = "0.0000"

_SCEN_LABEL = {"bear": "Bear", "base": "Base", "bull": "Bull"}


def model_to_xlsx(full_model: dict, formulas: bool = False) -> bytes | None:
    if not isinstance(full_model, dict) or not full_model.get("symbol"):
        return None
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, PatternFill
    except Exception as e:  # pragma: no cover
        log.warning("model_xlsx: openpyxl unavailable: %s", e)
        return None

    try:
        m = full_model
        sym = m["symbol"]
        bold = Font(bold=True)
        head = Font(bold=True, color="FFFFFF")
        head_fill = PatternFill("solid", fgColor="1A8FD4")
        title = Font(bold=True, size=14)
        muted = Font(color="667085", italic=True)

        wb = Workbook()

        def hrow(ws, r: int, cols: list[str], start_col: int = 1):
            for i, c in enumerate(cols):
                cell = ws.cell(row=r, column=start_col + i, value=c)
                cell.font = head
                cell.fill = head_fill
                cell.alignment = Alignment(horizontal="center")

        def put(ws, r: int, c: int, v, fmt: str | None = None, font=None):
            cell = ws.cell(row=r, column=c, value=v)
            if fmt:
                cell.number_format = fmt
            if font:
                cell.font = font
            return cell

        # ── Cover ─────────────────────────────────────────────────────────
        cov = wb.active
        cov.title = "Cover"
        cov.column_dimensions["A"].width = 26
        cov.column_dimensions["B"].width = 70
        put(cov, 1, 1, f"{sym} — Dawo valuation model", font=title)
        rows = [
            ("View", m.get("view")),
            ("Conviction", m.get("conviction")),
            ("Generated", m.get("generated_at")),
            ("Current price", m.get("current_price")),
            ("Headline target", (m.get("blend") or {}).get("headline_target")),
            ("Thesis", m.get("thesis_one_liner")),
        ]
        r = 3
        for label, val in rows:
            put(cov, r, 1, label, font=bold)
            fmt = _MONEY2 if label in ("Current price", "Headline target") else None
            put(cov, r, 2, val, fmt=fmt)
            r += 1
        r += 1
        put(cov, r, 1, "How to use", font=bold)
        put(cov, r, 2, "Edit the Inputs sheet to change assumptions. In the values "
            "export the cells are fixed; the live-formula export recomputes in Excel.")
        r += 2
        put(cov, r, 1, "Research, not advice", font=bold)
        put(cov, r, 2, m.get("disclaimer"), font=muted)
        r += 2
        # Sources appendix
        srcs = m.get("sources") or {}
        buckets = srcs.get("buckets") if isinstance(srcs, dict) else None
        if buckets:
            put(cov, r, 1, "Sources", font=bold); r += 1
            for b in buckets:
                put(cov, r, 1, (b.get("title") or "").strip()); r += 1
                for it in (b.get("items") or [])[:12]:
                    txt = it if isinstance(it, str) else (it.get("label") or it.get("title") or str(it))
                    put(cov, r, 2, str(txt)[:120]); r += 1

        scenarios = m.get("scenarios") or {}
        order = [s for s in ("base", "bull", "bear") if s in scenarios]

        # ── Inputs ────────────────────────────────────────────────────────
        inp = wb.create_sheet("Inputs")
        for col, w in (("A", 30), ("B", 14), ("C", 14), ("D", 14)):
            inp.column_dimensions[col].width = w
        hrow(inp, 1, ["Driver", "Bear", "Base", "Bull"])
        drv_rows = [
            ("Revenue growth (CAGR)", "revenue_growth_cagr", _PCT),
            ("Operating margin (Y5)", "margin_y5", _PCT),
            ("Discount rate (WACC)", "wacc_override", _PCT),
            ("Terminal growth", "terminal_growth", _PCT),
            ("Exit multiple (EV/EBITDA)", "exit_multiple", _MULT),
        ]
        for i, (label, key, fmt) in enumerate(drv_rows):
            rr = 2 + i
            put(inp, rr, 1, label, font=bold)
            for j, sc in enumerate(("bear", "base", "bull")):
                d = (scenarios.get(sc) or {}).get("drivers") or {}
                put(inp, rr, 2 + j, d.get(key), fmt=fmt)

        # Full-numeric DCF inputs (full-model editability). These are the same
        # across scenarios (base_model-derived), so only the Base column is
        # written — the round-trip re-import (parse_inputs_sheet) reads Base.
        bm_in = m.get("base_model") or {}
        extra_rows = [
            ("Tax rate", "tax_rate", _PCT),
            ("Capex (% of revenue)", "capex_pct", _PCT),
            ("ΔNWC (% of revenue)", "nwc_pct", _PCT),
            ("Net debt", "net_debt", _MONEY),
            ("Diluted shares", "diluted_shares", _MONEY),
        ]
        for i, (label, key, fmt) in enumerate(extra_rows):
            rr = 2 + len(drv_rows) + i
            put(inp, rr, 1, label, font=bold)
            put(inp, rr, 3, bm_in.get(key), fmt=fmt)  # Base column (C)

        # ── DCF Projection (per scenario, year-by-year) ───────────────────
        proj = wb.create_sheet("DCF Projection")
        for col, w in (("A", 6), ("B", 11), ("C", 14), ("D", 11), ("E", 14),
                       ("F", 14), ("G", 14), ("H", 11), ("I", 12), ("J", 14)):
            proj.column_dimensions[col].width = w
        pr = 1
        put(proj, pr, 1, "Transparent base-case DCF. Dawo's published bear/base/"
            "bull scenario prices (which blend the DCF with sell-side, peer, and "
            "forward-P/E) are on the Scenarios sheet.", font=muted); pr += 2
        # Only the BASE case gets a year-by-year table — it reconciles to ~the
        # headline. Rendering a raw DCF of bear/bull would mislead (those are
        # pure-DCF archetypes, much wider than the published blended scenarios).
        for sc in (["base"] if "base" in scenarios else []):
            s = scenarios[sc]
            pjt = s.get("projection") or {}
            years = pjt.get("years") or []
            put(proj, pr, 1, f"{_SCEN_LABEL.get(sc, sc)} scenario", font=title); pr += 1
            hrow(proj, pr, ["Year", "Growth", "Revenue", "Margin", "EBITDA",
                            "Reinvest", "FCF", "WACC", "Disc.", "PV(FCF)"]); pr += 1
            for y in years:
                put(proj, pr, 1, y.get("year"))
                put(proj, pr, 2, y.get("growth"), fmt=_PCT)
                put(proj, pr, 3, y.get("revenue"), fmt=_MONEY)
                put(proj, pr, 4, y.get("margin"), fmt=_PCT)
                put(proj, pr, 5, y.get("ebitda"), fmt=_MONEY)
                put(proj, pr, 6, y.get("reinvestment"), fmt=_MONEY)
                put(proj, pr, 7, y.get("fcf"), fmt=_MONEY)
                put(proj, pr, 8, y.get("wacc"), fmt=_PCT)
                put(proj, pr, 9, y.get("discount_factor"), fmt=_FACT)
                put(proj, pr, 10, y.get("pv_fcf"), fmt=_MONEY)
                pr += 1
            br = pjt.get("bridge") or {}
            put(proj, pr, 1, "PV of FCFs", font=bold); put(proj, pr, 3, br.get("pv_fcfs"), fmt=_MONEY); pr += 1
            put(proj, pr, 1, "PV of terminal value", font=bold); put(proj, pr, 3, br.get("pv_terminal"), fmt=_MONEY); pr += 1
            put(proj, pr, 1, "Enterprise value", font=bold); put(proj, pr, 3, br.get("intrinsic_ev"), fmt=_MONEY); pr += 1
            put(proj, pr, 1, "(−) Net debt", font=bold); put(proj, pr, 3, br.get("net_debt"), fmt=_MONEY); pr += 1
            put(proj, pr, 1, "Equity value", font=bold); put(proj, pr, 3, br.get("intrinsic_equity"), fmt=_MONEY); pr += 1
            put(proj, pr, 1, "(÷) Diluted shares", font=bold); put(proj, pr, 3, br.get("diluted_shares"), fmt=_MONEY); pr += 1
            put(proj, pr, 1, "Implied price / share", font=bold); put(proj, pr, 3, br.get("implied_price"), fmt=_MONEY2); pr += 2

        # ── WACC build-up ─────────────────────────────────────────────────
        ws = wb.create_sheet("WACC build-up")
        ws.column_dimensions["A"].width = 30
        ws.column_dimensions["B"].width = 14
        wb_ = m.get("wacc_buildup") or {}
        put(ws, 1, 1, "WACC build-up (base scenario)", font=title)
        wrows = [
            ("Risk-free rate", "risk_free", _PCT),
            ("Beta", "beta", "0.00"),
            ("Equity risk premium", "erp", _PCT),
            ("Size premium", "size_premium", _PCT),
            ("= Cost of equity", "cost_of_equity", _PCT),
            ("Cost of debt (pre-tax)", "cost_of_debt", _PCT),
            ("Effective tax rate", "effective_tax_rate", _PCT),
            ("Equity weight", "equity_weight", _PCT),
            ("Debt weight", "debt_weight", _PCT),
            ("= After-tax WACC", "wacc", _PCT),
        ]
        for i, (label, key, fmt) in enumerate(wrows):
            put(ws, 3 + i, 1, label, font=(bold if label.startswith("=") else None))
            put(ws, 3 + i, 2, wb_.get(key), fmt=fmt)
        put(ws, 3 + len(wrows) + 1, 1, f"Method: {wb_.get('wacc_method') or 'n/a'}", font=muted)

        # ── Terminal Value (per scenario) ─────────────────────────────────
        tv = wb.create_sheet("Terminal Value")
        for col, w in (("A", 30), ("B", 14), ("C", 14), ("D", 14)):
            tv.column_dimensions[col].width = w
        hrow(tv, 1, ["", "Bear", "Base", "Bull"])
        tv_rows = [
            ("Terminal WACC", "wacc_terminal", _PCT),
            ("Terminal growth", "terminal_growth", _PCT),
            ("Terminal margin", "terminal_margin", _PCT),
            ("Year-N FCF", "yearN_fcf", _MONEY),
            ("Gordon TV", "tv_gordon", _MONEY),
            ("Exit-multiple TV", "tv_exit_multiple", _MONEY),
            ("Exit multiple", "exit_multiple", _MULT),
            ("Blended terminal value", "terminal_value", _MONEY),
            ("PV of terminal value", "pv_terminal", _MONEY),
        ]
        for i, (label, key, fmt) in enumerate(tv_rows):
            put(tv, 2 + i, 1, label, font=bold)
            for j, sc in enumerate(("bear", "base", "bull")):
                t = ((scenarios.get(sc) or {}).get("projection") or {}).get("terminal") or {}
                put(tv, 2 + i, 2 + j, t.get(key), fmt=fmt)

        # ── Blend / Reconciliation ────────────────────────────────────────
        bl = wb.create_sheet("Blend & Reconciliation")
        bl.column_dimensions["A"].width = 34
        bl.column_dimensions["B"].width = 16
        blend = m.get("blend") or {}
        put(bl, 1, 1, "From DCF to Dawo's headline", font=title)
        put(bl, 3, 1, "1. Base-case DCF (transparent model)", font=bold)
        put(bl, 3, 2, blend.get("dcf_base_price"), fmt=_MONEY2)
        put(bl, 4, 1, "2. Dawo published base scenario (blended)", font=bold)
        put(bl, 4, 2, blend.get("published_base_price"), fmt=_MONEY2)
        put(bl, 5, 1, "3. Probability-weighted published scenarios", font=bold)
        put(bl, 5, 2, blend.get("probability_weighted_published"), fmt=_MONEY2)
        put(bl, 6, 1, "= Dawo headline target", font=bold)
        put(bl, 6, 2, blend.get("headline_target"), fmt=_MONEY2)
        put(bl, 7, 1, "Upside vs current", font=bold)
        up = blend.get("upside_pct")
        put(bl, 7, 2, (up / 100.0) if isinstance(up, (int, float)) else None, fmt=_PCT)
        put(bl, 9, 1, blend.get("note"), font=muted)
        # published scenario price × probability table (ties to the headline)
        hrow(bl, 12, ["Scenario", "Published price", "Probability"])
        rr = 13
        for sc in ("bear", "base", "bull"):
            s = scenarios.get(sc)
            if not s:
                continue
            put(bl, rr, 1, _SCEN_LABEL.get(sc, sc))
            put(bl, rr, 2, s.get("published_price"), fmt=_MONEY2)
            put(bl, rr, 3, s.get("probability"), fmt=_PCT)
            rr += 1

        # ── Scenarios summary ─────────────────────────────────────────────
        scn = wb.create_sheet("Scenarios")
        for col, w in (("A", 16), ("B", 16), ("C", 14), ("D", 16)):
            scn.column_dimensions[col].width = w
        hrow(scn, 1, ["Scenario", "Published price", "Probability", "DCF-only (illustrative)"])
        rr = 2
        for sc in ("bear", "base", "bull"):
            s = scenarios.get(sc)
            if not s:
                continue
            put(scn, rr, 1, _SCEN_LABEL.get(sc, sc), font=bold)
            put(scn, rr, 2, s.get("published_price"), fmt=_MONEY2)
            put(scn, rr, 3, s.get("probability"), fmt=_PCT)
            put(scn, rr, 4, s.get("dcf_implied"), fmt=_MONEY2)
            rr += 1
        put(scn, rr + 1, 1, "Published prices are Dawo's blended scenarios (DCF + "
            "sell-side + peer + forward-P/E) and probability-weight to the headline. "
            "DCF-only is the pure discounted-cash-flow value.", font=muted)

        # ── Sensitivity ───────────────────────────────────────────────────
        sens = m.get("sensitivity") or {}
        sg = sens.get("grid") or []
        if sg:
            sw = wb.create_sheet("Sensitivity")
            sw.column_dimensions["A"].width = 16
            put(sw, 1, 1, "Implied price: WACC (rows) × terminal growth (cols)", font=title)
            tgs = sens.get("terminal_growth_values") or []
            waccs = sens.get("wacc_values") or []
            hrow(sw, 3, [""] + [f"{t*100:.1f}%" for t in tgs])
            for i, w in enumerate(waccs):
                put(sw, 4 + i, 1, w, fmt=_PCT, font=bold)
                rowv = sg[i] if i < len(sg) else []
                for j, val in enumerate(rowv):
                    put(sw, 4 + i, 2 + j, val, fmt=_MONEY2)

        # ── Live DCF (editable formulas) — Tier 2 ─────────────────────────
        # Self-contained: ALL formulas reference cells on THIS sheet only, so
        # there is no cross-sheet fragility. Edit the highlighted cells and the
        # implied price recomputes in Excel. This is the transparent (simplified)
        # DCF — flat WACC, end-year discounting, FCF = EBITDA·(1−tax) − capex −
        # ΔNWC — so the value will be within a few percent of Dawo's headline.
        bm = m.get("base_model") or {}
        years_m = bm.get("years") or []
        if formulas and years_m and bm.get("rev0") is not None:
            edit_fill = PatternFill("solid", fgColor="FFF7CC")

            def ein(r, c, v, fmt=None):
                cell = put(ld, r, c, v, fmt=fmt)
                cell.fill = edit_fill
                return cell

            ld = wb.create_sheet("Live DCF (editable)")
            ld.column_dimensions["A"].width = 26
            for col in "BCDEFGH":
                ld.column_dimensions[col].width = 14
            put(ld, 1, 1, "Live DCF — edit the highlighted cells; the implied "
                "price recomputes in Excel.", font=title)
            put(ld, 2, 1, "Transparent simplified model (flat WACC, end-year "
                "discounting). Dawo's headline applies extra refinements, so this "
                "lands within a few % — it's for pressure-testing, not the exact "
                "published number.", font=muted)
            # Inputs block (B3..B11)
            ein(3, 2, bm.get("rev0"), _MONEY);  put(ld, 3, 1, "Revenue (latest FY)", font=bold)
            ein(4, 2, bm.get("wacc"), _PCT);    put(ld, 4, 1, "Discount rate (WACC)", font=bold)
            ein(5, 2, bm.get("terminal_growth"), _PCT); put(ld, 5, 1, "Terminal growth", font=bold)
            ein(6, 2, bm.get("exit_multiple"), _MULT);  put(ld, 6, 1, "Exit multiple (EV/EBITDA)", font=bold)
            ein(7, 2, bm.get("tax_rate"), _PCT);  put(ld, 7, 1, "Effective tax rate", font=bold)
            ein(8, 2, bm.get("capex_pct"), _PCT); put(ld, 8, 1, "Capex % of revenue", font=bold)
            ein(9, 2, bm.get("nwc_pct"), _PCT);   put(ld, 9, 1, "ΔNWC % of revenue", font=bold)
            ein(10, 2, bm.get("net_debt"), _MONEY); put(ld, 10, 1, "Net debt", font=bold)
            ein(11, 2, bm.get("diluted_shares"), _MONEY); put(ld, 11, 1, "Diluted shares", font=bold)
            # Projection table
            HDR = 14
            hrow(ld, HDR, ["Year", "Growth", "Margin", "Revenue", "EBITDA",
                           "FCF", "Disc.", "PV(FCF)"])
            first = HDR + 1
            for idx, y in enumerate(years_m):
                r = first + idx
                put(ld, r, 1, y.get("year"))
                ein(r, 2, y.get("growth"), _PCT)
                ein(r, 3, y.get("margin"), _PCT)
                rev = f"=$B$3*(1+B{r})" if idx == 0 else f"=D{r-1}*(1+B{r})"
                put(ld, r, 4, rev, fmt=_MONEY)
                put(ld, r, 5, f"=D{r}*C{r}", fmt=_MONEY)
                put(ld, r, 6, f"=E{r}*(1-$B$7)-D{r}*$B$8-D{r}*$B$9", fmt=_MONEY)
                put(ld, r, 7, f"=1/(1+$B$4)^A{r}", fmt=_FACT)
                put(ld, r, 8, f"=F{r}*G{r}", fmt=_MONEY)
            last = first + len(years_m) - 1
            wg = bm.get("tv_weight_gordon") or 0.5
            we = bm.get("tv_weight_exit") or 0.5
            sr = last + 2
            put(ld, sr, 1, "PV of FCFs", font=bold);     put(ld, sr, 2, f"=SUM(H{first}:H{last})", fmt=_MONEY)
            put(ld, sr+1, 1, f"Terminal value (Gordon×{wg:g} + Exit×{we:g})", font=bold)
            put(ld, sr+1, 2, f"=(F{last}*(1+$B$5)/($B$4-$B$5))*{wg}+(E{last}*$B$6)*{we}", fmt=_MONEY)
            put(ld, sr+2, 1, "PV of terminal value", font=bold); put(ld, sr+2, 2, f"=B{sr+1}/(1+$B$4)^A{last}", fmt=_MONEY)
            put(ld, sr+3, 1, "Enterprise value", font=bold);     put(ld, sr+3, 2, f"=B{sr}+B{sr+2}", fmt=_MONEY)
            put(ld, sr+4, 1, "(−) Net debt", font=bold);         put(ld, sr+4, 2, "=$B$10", fmt=_MONEY)
            put(ld, sr+5, 1, "Equity value", font=bold);         put(ld, sr+5, 2, f"=B{sr+3}-B{sr+4}", fmt=_MONEY)
            put(ld, sr+6, 1, "Implied price / share", font=title); put(ld, sr+6, 2, f"=B{sr+5}/$B$11", fmt=_MONEY2)

        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    except Exception as e:
        log.warning("model_xlsx render failed: %s", e)
        return None
