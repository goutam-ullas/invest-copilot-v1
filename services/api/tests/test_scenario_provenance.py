from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines import scenario_provenance as sp
from app.engines.evidence_provenance import (
    SELF_REPORTED, INDEPENDENT, MARKET_DERIVED, DERIVED,
)


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    run_migrations(engine=eng)
    return eng


# ── classify_citation ──────────────────────────────────────────────────────

@pytest.mark.parametrize("token,expected", [
    ("filing_risk_factors.regulatory[0].severity='HIGH'", SELF_REPORTED),
    ("filing_opportunities.market_expansion[1]", SELF_REPORTED),
    ("fundamentals.revenue_ttm", SELF_REPORTED),
    ("recent_quarter.eps_actual", SELF_REPORTED),
    ("guidance_trajectory: durable_raise", SELF_REPORTED),
    ("sell_side.target_mean=210", INDEPENDENT),
    ("consensus.rev_est_mean", INDEPENDENT),
    ("peer_crossread: AMD margin trend", INDEPENDENT),
    ("regulatory.fda_recall_count=0", INDEPENDENT),
    ("news: antitrust settlement", INDEPENDENT),
    ("technicals.rsi_14", MARKET_DERIVED),
    ("insider.cluster_buy_flag", MARKET_DERIVED),
    ("comps.ev_ebitda_peer_median", MARKET_DERIVED),
    ("options.implied_vol_skew", MARKET_DERIVED),
    ("reverse_dcf.implied_growth_5y=0.38", DERIVED),
    ("scorecard.valuation_dim", DERIVED),
    # Natural-language citation phrasings the LA actually emits:
    ("10-K Item 1A SDN displacement HIGH severity", SELF_REPORTED),
    ("filing_risk_factor #2: tariff escalation HIGH severity", SELF_REPORTED),
    ("briefing opportunity #1: Services AI/data infrastructure", SELF_REPORTED),
    ("adversarial: Walmart AI + DTC erosion 150bps GM", DERIVED),
    ("bull_champion: ecommerce 20%+ growth, intl runway", DERIVED),
    ("calibrator bull growth 10.8% implies super-cycle", DERIVED),
])
def test_classify_known_tokens(token, expected):
    prov, label, _ = sp.classify_citation(token)
    assert prov == expected, f"{token} -> {prov} (label={label})"
    assert label


def test_classify_unknown_is_unclassified_not_guessed():
    prov, label, sec = sp.classify_citation("something_we_dont_recognize_xyz")
    assert prov == sp.UNCLASSIFIED
    assert sec is None


def test_classify_marks_sec_table_for_filings_only():
    _, _, sec = sp.classify_citation("filing_risk_factors.regulatory[0]")
    assert sec == "filing_risk_factors"
    _, _, sec2 = sp.classify_citation("sell_side.target_mean")
    assert sec2 is None


# ── resolve_citation: verifiable EDGAR link from a real accession ───────────

def test_resolve_filing_citation_builds_edgar_url(db_engine, monkeypatch):
    monkeypatch.setattr(sp, "get_engine", lambda: db_engine, raising=False)
    # 18-digit accession; first 10 digits are the CIK (SEC convention).
    accession = "000032019325000123"  # CIK 320193 (Apple), canonical -> 0000320193-25-000123
    with db_engine.connect() as conn:
        conn.execute(text(
            "INSERT INTO filing_risk_factors (symbol, as_of, accession_no, summary) "
            "VALUES (:s, :a, :acc, :sm)"
        ), {"s": "AAPL", "a": "2025-02-01T00:00:00Z", "acc": accession, "sm": "x"})
        conn.commit()
        out = sp.resolve_citation("AAPL", "filing_risk_factors.regulatory[0]='HIGH'", conn)
    assert out["provenance"] == SELF_REPORTED
    assert out["source_url"] and "sec.gov/Archives/edgar/data/320193/" in out["source_url"]
    assert "Accession" in out["source_line"]


def test_resolve_independent_citation_has_label_no_sec_url(db_engine):
    with db_engine.connect() as conn:
        out = sp.resolve_citation("AAPL", "sell_side.target_mean=210", conn)
    assert out["provenance"] == INDEPENDENT
    assert out["source_url"] is None
    assert out["source_line"]


def test_resolve_filing_without_accession_falls_back_to_listing(db_engine):
    # No filing row stored → still link to the company EDGAR listing, label kept.
    with db_engine.connect() as conn:
        out = sp.resolve_citation("MSFT", "filing_opportunities.market_expansion[0]", conn)
    assert out["provenance"] == SELF_REPORTED
    assert out["source_url"] and "browse-edgar" in out["source_url"]


# ── compute_scenario_independence ───────────────────────────────────────────

def test_independence_ratio_math():
    resolved = [
        {"provenance": SELF_REPORTED},
        {"provenance": INDEPENDENT},
        {"provenance": MARKET_DERIVED},
        {"provenance": DERIVED},
    ]
    ind = sp.compute_scenario_independence(resolved)
    # independent+market = 2 of 4 classified
    assert ind["independence_ratio"] == 0.5
    assert ind["has_independent"] is True
    assert ind["classified"] == 4


def test_unclassified_excluded_from_ratio():
    resolved = [
        {"provenance": INDEPENDENT},
        {"provenance": sp.UNCLASSIFIED},
    ]
    ind = sp.compute_scenario_independence(resolved)
    assert ind["classified"] == 1
    assert ind["independence_ratio"] == 1.0


def test_all_company_authored_flags_zero_independence():
    resolved = [
        {"provenance": SELF_REPORTED},
        {"provenance": SELF_REPORTED},
    ]
    ind = sp.compute_scenario_independence(resolved)
    assert ind["independence_ratio"] == 0.0
    assert ind["has_independent"] is False


def test_empty_is_safe():
    ind = sp.compute_scenario_independence([])
    assert ind["independence_ratio"] == 0.0
    assert ind["has_independent"] is False


# ── has_independent_citation (validator signal) ─────────────────────────────

def test_has_independent_true_when_mixed():
    assert sp.has_independent_citation([
        "filing_risk_factors.regulatory[0]", "sell_side.target_mean",
    ]) is True


def test_has_independent_false_when_only_company_authored():
    assert sp.has_independent_citation([
        "filing_risk_factors.regulatory[0]", "fundamentals.revenue",
        "reverse_dcf.implied_growth",  # derived doesn't count as independent
    ]) is False


# ── attach_scenario_provenance: pulls from assumption + multiple blocks ─────

# ── build_unified_ledger: the page-panel fix (AAPL "3 sources" undercount) ──

def _resolved(label, prov, url=None):
    return {"provenance_label": label, "provenance": prov, "source_line": label, "source_url": url}


def test_unified_ledger_unions_scenarios_and_dedups():
    # AAPL-shaped: 3 scenarios cite overlapping + distinct sources; the stale
    # briefing ledger had only 3. Union should exceed 3 and dedup overlaps.
    checklist = {
        "per_scenario_assumptions": {
            "bear": {"evidence_resolved": [
                _resolved("10-K Item 1A risk factors", SELF_REPORTED, "https://www.sec.gov/x"),
                _resolved("Sell-side analyst PT / ratings", INDEPENDENT),
            ]},
            "base": {"evidence_resolved": [
                _resolved("Sell-side analyst PT / ratings", INDEPENDENT),  # dup
                _resolved("Comparable companies (peer-relative)", MARKET_DERIVED),
                _resolved("Recent news (independent media)", INDEPENDENT),
            ]},
            "bull": {"evidence_resolved": [
                _resolved("10-K Item 7 (MD&A) opportunities", SELF_REPORTED, "https://www.sec.gov/y"),
                _resolved("Reverse DCF (model-derived)", DERIVED),
            ]},
        },
        "evidence_provenance": {"blocks": [
            {"block": "Forensic quality (on company XBRL)", "provenance": SELF_REPORTED},
            {"block": "Consensus estimates (sell-side)", "provenance": INDEPENDENT},
        ]},
    }
    led = sp.build_unified_ledger(checklist)
    labels = {b["block"] for b in led["blocks"]}
    # 6 distinct scenario sources (one dup removed) + 2 briefing blocks = 8
    assert led["total_blocks"] == 8, labels
    assert "Sell-side analyst PT / ratings" in labels  # deduped to one
    # independence = independent + market_derived over total
    assert led["independent_blocks"] == 4  # 3 independent + 1 market_derived
    assert led["independence_ratio"] == round(4 / 8, 3)


def test_unified_ledger_attaches_credibility_tier():
    checklist = {"per_scenario_assumptions": {"base": {"evidence_resolved": [
        _resolved("10-K Item 1A risk factors", SELF_REPORTED, "https://www.sec.gov/x"),
        _resolved("Sell-side analyst PT / ratings", INDEPENDENT),
    ]}}}
    led = sp.build_unified_ledger(checklist)
    by = {b["block"]: b for b in led["blocks"]}
    assert by["10-K Item 1A risk factors"]["source_tier"] == "primary_public"
    assert by["Sell-side analyst PT / ratings"]["source_tier"] == "thin_paid"


def test_unified_ledger_none_when_empty():
    assert sp.build_unified_ledger({}) is None
    assert sp.build_unified_ledger(None) is None


# ── Phase 2: structured / fact-checked evidence references ──────────────────

from app.engines import evidence_provenance as ep

_BRIEF = (
    "### SELL-SIDE RATINGS\nx\n### 10-K ITEM 1A RISK FACTORS\ny\n"
    "### TECHNICAL SIGNALS\nz\n### RECENT NEWS\nw"
)


def test_build_briefing_ledger_assigns_ids_and_classes():
    led = ep.build_briefing_ledger(_BRIEF)
    ids = [i["evidence_id"] for i in led]
    assert ids == ["E001", "E002", "E003", "E004"]
    by_id = {i["evidence_id"]: i for i in led}
    assert by_id["E001"]["provenance"] == INDEPENDENT
    assert by_id["E002"]["provenance"] == SELF_REPORTED
    assert by_id["E003"]["provenance"] == MARKET_DERIVED
    assert by_id["E002"]["source_tier"] == "primary_public"  # SEC
    assert by_id["E001"]["source_tier"] == "thin_paid"        # finnhub


def test_render_evidence_ledger_block_lists_ids():
    block = ep.render_evidence_ledger_block(ep.build_briefing_ledger(_BRIEF))
    assert "### EVIDENCE LEDGER" in block
    assert "[E001]" in block and "[E004]" in block


def test_normalize_citation_dual_read():
    assert sp.normalize_citation("sell_side.x") == (None, "sell_side.x")
    assert sp.normalize_citation({"evidence_id": "e007", "claim": "buy"}) == ("E007", "buy")
    # Evidence-id strings — bare AND the prefixed form the model emits.
    assert sp.normalize_citation("E016") == ("E016", "E016")
    assert sp.normalize_citation("E001: sell-side BUY consensus") == ("E001", "sell-side BUY consensus")
    assert sp.normalize_citation("E12 - peer median 26x") == ("E12", "peer median 26x")
    assert sp.normalize_citation("EBITDA margin") == (None, "EBITDA margin")  # not an id


def test_prefixed_id_strings_resolve_and_factcheck():
    led = ep.build_briefing_ledger(_BRIEF)  # E001..E004
    cite = "E001: consensus FY31 rev implies 22% CAGR"  # the real observed form
    # validate: valid id passes, unknown id rejected
    assert sp.validate_evidence_citations([cite], led) == []
    assert sp.validate_evidence_citations(["E099: bogus"], led)
    # has_independent via prefixed id resolves against the ledger
    assert sp.has_independent_citation([cite], led) is True            # E001 = sell-side
    assert sp.has_independent_citation(["E002: 10-K risk"], led) is False  # E002 = 10-K
    # resolve authoritatively from the ledger (id + tier), claim preserved
    out = sp.resolve_citation("AAPL", cite, None, led)
    assert out["evidence_id"] == "E001"
    assert out["provenance"] == INDEPENDENT
    assert out["source_tier"] == "thin_paid"
    assert "22% CAGR" in out["citation"]


def test_validate_evidence_citations_resolves_and_rejects():
    led = ep.build_briefing_ledger(_BRIEF)
    assert sp.validate_evidence_citations([{"evidence_id": "E001"}], led) == []
    # legacy free-text strings pass through (dual-read)
    assert sp.validate_evidence_citations(["sell_side.target_mean"], led) == []
    errs = sp.validate_evidence_citations([{"evidence_id": "E999"}], led)
    assert errs and "E999" in errs[0] and "E001" in errs[0]  # echoes available ids


def test_has_independent_citation_with_ledger_objects():
    led = ep.build_briefing_ledger(_BRIEF)
    assert sp.has_independent_citation([{"evidence_id": "E001"}], led) is True   # sell-side
    assert sp.has_independent_citation([{"evidence_id": "E002"}], led) is False  # 10-K only


def test_resolve_citation_ledger_is_authoritative():
    led = ep.build_briefing_ledger(_BRIEF)
    out = sp.resolve_citation("AAPL", {"evidence_id": "E001", "claim": "buy"}, None, led)
    assert out["evidence_id"] == "E001"
    assert out["provenance"] == INDEPENDENT
    assert out["source_line"] == "Sell-side analyst PT / ratings"
    assert out["source_tier"] == "thin_paid"


def test_attach_pulls_from_forward_pe_and_peer_blocks(db_engine):
    with db_engine.connect() as conn:
        sc = {
            "evidence_citations": ["filing_risk_factors.regulatory[0]"],
            "forward_pe": {"evidence_citations": ["sell_side.target_mean"]},
            "peer_multiples": {"evidence_citations": ["comps.ev_ebitda_peer_median"]},
        }
        out = sp.attach_scenario_provenance("AAPL", sc, conn)
    assert len(out["evidence_resolved"]) == 3
    assert out["independence"]["has_independent"] is True
    assert out["independence"]["counts"][SELF_REPORTED] == 1
