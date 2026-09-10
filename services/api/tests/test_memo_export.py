"""Memo export — the dated 'Sources & evidence' citation trail.

Covers the three fidelity tiers (evidence_ledger_v2 → legacy citations → none)
plus HTML escaping, so the landing-page "export the memo with its citations
intact" claim is actually backed by the export.
"""
from app.engines import memo_export


def _verdict(**extra) -> dict:
    v = {
        "ok": True,
        "symbol": "TESTCO",
        "view": "POSITIVE",
        "conviction_score": 72,
        "scenarios": {"base": {"price": 100, "probability": 0.5}},
        "reasoning": {"bull_cases": [{"title": "Growth", "body": "Strong runway."}]},
        "base_assumptions": {},
    }
    v.update(extra)
    return v


def _patch(monkeypatch, verdict):
    # Patch the canonical reader so build_memo gets a canned verdict (no DB / no
    # copilot_tools import needed for the source-trail logic under test).
    monkeypatch.setattr(memo_export, "_verdict", lambda sym, uid=None: verdict)


def test_v2_sources_render_with_dates_and_links(monkeypatch):
    _patch(monkeypatch, _verdict(
        evidence_ledger_v2=[
            {"id": 1, "source_name": "10-K risk factors", "source_type": "item_1a",
             "provenance_class": "self_reported", "as_of": "2025-09-28",
             "excerpt": "Customer concentration in top-4 buyers.",
             "source_url": "https://www.sec.gov/Archives/edgar/data/1/000.htm"},
            {"id": 2, "source_name": "Sell-side price target", "source_type": "price_target",
             "provenance_class": "independent", "as_of": "2026-05-01",
             "datapoint": {"label": "Mean target", "value": 120, "unit": "USD"},
             "source_url": None},
        ],
        evidence_provenance={"independence_ratio": 0.5, "independent_blocks": 1, "total_blocks": 2},
    ))
    memo = memo_export.build_memo("TESTCO")
    assert memo and memo.get("sources") and memo["sources"]["basis"] == "v2"

    md = memo_export.memo_to_markdown(memo)
    assert "## Sources & evidence" in md
    assert "2025-09-28" in md                       # dated
    assert "https://www.sec.gov" in md              # deep-linked
    assert "Evidence base:" in md                   # independence stamp
    assert "Mean target: 120 USD" in md             # datapoint rendered

    html = memo_export.memo_to_html(memo)
    assert "Sources &amp; evidence" in html
    assert 'href="https://www.sec.gov' in html


def test_citations_fallback_parses_dates(monkeypatch):
    _patch(monkeypatch, _verdict(
        evidence_ledger_v2=None,
        citations=[
            {"id": 1, "kind": "filing", "label": "10-K Item 1A",
             "source_line": "10-K Item 1A · Accession 0000320193-26-x · filed 2025-09-28",
             "source_url": "https://www.sec.gov/x.htm"},
        ],
    ))
    memo = memo_export.build_memo("TESTCO")
    assert memo["sources"]["basis"] == "citations"
    md = memo_export.memo_to_markdown(memo)
    assert "## Sources & evidence" in md
    assert "2025-09-28" in md                       # date parsed out of source_line


def test_no_evidence_omits_section_keeps_footer(monkeypatch):
    _patch(monkeypatch, _verdict(evidence_ledger_v2=None, citations=None, evidence_provenance=None))
    memo = memo_export.build_memo("TESTCO")
    assert memo.get("sources") is None
    md = memo_export.memo_to_markdown(memo)
    assert "## Sources & evidence" not in md        # gracefully omitted
    assert "Source: Dawo Lead Analyst" in md        # static footer remains


def test_comparison_to_markdown():
    md = memo_export.comparison_to_markdown({
        "symbol": "NVDA", "answer": "Your model implies more upside.",
        "analyst_expected": 150.0, "new_expected": 175.0,
        "diffs": [{"key": "revenue_growth_cagr", "label": "Revenue growth",
                   "analyst_value": 0.20, "your_value": 0.28, "is_pct": True, "direction": "higher"}],
    })
    assert "# NVDA — Model Comparison" in md
    assert "Repriced fair value" in md and "$150" in md and "$175" in md
    assert "Revenue growth" in md and "28.0%" in md and "↑ higher" in md


def test_research_plan_to_markdown():
    md = memo_export.research_plan_to_markdown({
        "objective": "quality growth", "amount_usd": 50000, "cash_buffer_pct": 5,
        "overall_rationale": "Diversify into quality compounders.",
        "allocation": [{"symbol": "MSFT", "pct_of_plan": 22.0, "dollars": 11000,
                        "view": "POSITIVE", "conviction_score": 78, "positioning_rationale": "Durable moat."}],
        "phasing": [{"tranche": 1, "symbols": ["MSFT"], "day_offset": 0, "note": "core"}],
        "portfolio_fit": {"fills_gaps": ["MSFT"], "concentration_warnings": []},
        "candidates": [{"symbol": "MSFT", "view": "POSITIVE", "conviction_score": 78, "upside_pct": 0.18}],
    })
    assert "# Research Plan — quality growth" in md
    assert "Allocation" in md and "MSFT" in md and "22.0%" in md and "$11,000" in md
    assert "Phased entry" in md and "Tranche 1" in md
    assert "Research, not personalized advice" in md


def test_portfolio_memo_to_markdown():
    md = memo_export.portfolio_memo_to_markdown({
        "overall_status": "attention_needed",
        "summary": {
            "total_value": 125000, "position_count": 8,
            "top_holdings": [{"symbol": "NVDA", "weight_pct": 28.0, "mkt_value": 35000}],
            "sector_concentration": [{"sector": "Technology", "weight_pct": 64.0}],
        },
        "attention_items": [{"severity": "high", "title": "Tech overweight", "detail": "64% in one sector"}],
        "actions": [{"title": "Trim NVDA toward 15%", "detail": "frees ~$16k"}],
    })
    assert "# Portfolio Review" in md
    assert "Total value $125,000" in md and "8 positions" in md
    assert "Top holdings" in md and "NVDA" in md and "28.0%" in md and "$35,000" in md
    assert "Sector mix" in md and "Technology" in md
    assert "[HIGH]" in md and "Tech overweight" in md
    assert "Scenarios, with the figures" in md and "Trim NVDA" in md   # the title is the fixture's; the heading is the engine's
    assert "Research, not personalized advice" in md


def test_memo_to_xlsx_roundtrip(monkeypatch):
    import io
    from openpyxl import load_workbook
    _patch(monkeypatch, _verdict(
        base_assumptions={"revenue_growth_cagr": 0.12, "margin_y5": 0.22,
                          "wacc_override": 0.09, "terminal_growth": 0.025, "exit_multiple": 18},
        scenarios={"base": {"price": 100, "probability": 0.5}, "bull": {"price": 140, "probability": 0.3}},
    ))
    memo = memo_export.build_memo("TESTCO")
    xb = memo_export.memo_to_xlsx(memo)
    assert isinstance(xb, (bytes, bytearray)) and len(xb) > 200
    wb = load_workbook(io.BytesIO(xb))
    assert "Assumptions" in wb.sheetnames and "Valuation" in wb.sheetnames
    # The base scenario price is written as a REAL number (not a "$100" string).
    vnums = [c.value for r in wb["Valuation"].iter_rows() for c in r if isinstance(c.value, (int, float))]
    assert any(abs(v - 100) < 1e-6 for v in vnums)
    assert "Assumption" in [c.value for r in wb["Assumptions"].iter_rows() for c in r]


def test_html_escapes_and_omits_missing_link(monkeypatch):
    _patch(monkeypatch, _verdict(
        evidence_ledger_v2=[
            {"id": 1, "source_name": "News article", "source_type": "news",
             "provenance_class": "independent", "as_of": "2026-01-01",
             "excerpt": "<script>alert('x')</script> headline", "source_url": None},
        ],
    ))
    memo = memo_export.build_memo("TESTCO")
    html = memo_export.memo_to_html(memo)
    assert "<script>alert" not in html              # hostile excerpt escaped
    assert "&lt;script&gt;" in html
    assert "Open source" not in html                # no url → no anchor


def test_consultation_memo_is_the_read_not_a_verdict(monkeypatch):
    from app.engines import memo_export as M
    read = {"ok": True, "symbol": "ACME",
            "structure": {"version": 12, "status": "active", "reviewed_by": "claude-review (protocol run 2026-09-06)", "archetype": "general_segments"},
            "price": {"spot": 230.36, "at_trend": 343.87, "needs_common_growth_delta": {"value": -0.061}, "extreme": None},
            "drivers": {"dc": {"label": "Data Center revenue", "unit": "pct", "reported": {"value": 1.17, "period_end": "2026-07-26", "n_observations": 8},
                               "trend": {"path": [0.40, 0.40]}, "price_implied": {"value": 0.243},
                               "evidence_implied": {"lean": "higher", "for": 14, "against": 9, "n": 23}},
                        "gm": {"label": "GAAP gross margin", "unit": "ratio", "reported": {"value": 0.75, "period_end": "2026-07-26", "n_observations": 7},
                               "trend": {"path": [0.75], "unpriceable": True}, "price_implied": {"value": None}, "evidence_implied": {"lean": "lower", "for": 1, "against": 4, "n": 5}}},
            "sensitivities": [{"driver_id": "dc", "span_pct": 0.5}, {"driver_id": "gm", "span_pct": 0.1}],
            "fragile": [{"driver_id": "dc", "label": "Data Center revenue", "trend": 0.40, "price_implied": 0.243, "reported": 1.17}],
            "coverage": {"drivers": {"dc": {"sources": ["press_release", "xbrl"]}, "gm": {"sources": ["xbrl"]}}},
            "capture": {"stance_action": "hold", "reason": "the ramp holds", "revisit_condition": "data center growth < 24.0% at next print",
                        "repriced_value": 234.98, "created_at": "2026-09-07T10:00:00", "user_driver_values": {"dc": 0.25}}}
    monkeypatch.setattr(M, "_consultation", lambda s, r, u: read)
    memo = M.build_consultation_memo("ACME")
    md = M.consultation_memo_to_markdown(memo)
    html = M.consultation_memo_to_html(memo, auto_print=True)
    assert md.startswith("# ACME — The read")
    assert "every priced growth driver has to run -6.1% a year" in md
    assert "| Data Center revenue | +117.0% (8) | +40.0% | +24.3% | leans higher (14 for, 9 against) |" in md
    assert "| GAAP gross margin | 75.0% (7) | 75.0% | can't reach it alone | leans lower (1 for, 4 against) |" in md
    assert "**HOLD** on 2026-09-07, your values reprice to $234.98." in md and "> the ramp holds" in md
    assert "reviewed by claude-review" in md and "press release, xbrl" in md
    assert "Research, not advice" in md
    for word in ("Verdict", "verdict", "Conviction", "conviction", "target", "POSITIVE"):
        assert word not in md and word not in html
    assert "window.print()" in html and "<table>" in html


def test_consultation_memo_returns_none_without_a_read(monkeypatch):
    from app.engines import memo_export as M
    monkeypatch.setattr(M, "_consultation", lambda s, r, u: None)
    assert M.build_consultation_memo("ACME") is None
