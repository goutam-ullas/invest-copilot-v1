"""Tests for sec_section_parser.extract_item_1a.

Covers the three real-world filing shapes and the common failure modes:
table-of-contents false positive, missing Item 1B marker, absurdly short
sections.
"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


def _body(n_chars: int = 6000) -> str:
    """Generate a realistic Item 1A body of approx n chars."""
    para = (
        "Our business is subject to a number of material risks that could "
        "adversely affect our operations, financial condition, or prospects. "
        "These risks include but are not limited to competitive pressures "
        "from established incumbents and new entrants, evolving regulatory "
        "requirements in the jurisdictions where we operate, supply chain "
        "disruptions, and rapid technological change that may render our "
        "current offerings obsolete. "
    )
    out = []
    total = 0
    while total < n_chars:
        out.append(para)
        total += len(para)
    return "\n".join(out)


def test_extract_item_1a_from_modern_html():
    """Modern EDGAR filings use <p><b>Item 1A.&nbsp;Risk Factors</b></p>."""
    from app.engines.sec_section_parser import extract_item_1a

    html = f"""
    <html><body>
      <p><b>Item 1. Business</b></p>
      <p>We are a company that does things.</p>
      <p><b>Item 1A. Risk Factors</b></p>
      <p>{_body(6000)}</p>
      <p><b>Item 1B. Unresolved Staff Comments</b></p>
      <p>None.</p>
      <p><b>Item 2. Properties</b></p>
      <p>We lease office space.</p>
    </body></html>
    """
    result = extract_item_1a(html)
    assert result is not None
    assert "material risks" in result
    assert "We lease office space" not in result  # stopped at Item 2
    assert 2000 < len(result) < 120_000


def test_extract_item_1a_skips_table_of_contents_match():
    """TOC lists Item 1A with no body text before the next Item — should
    be skipped in favor of the later body match."""
    from app.engines.sec_section_parser import extract_item_1a

    html = f"""
    <html><body>
      <p><b>TABLE OF CONTENTS</b></p>
      <p>Item 1A. Risk Factors ................... 8</p>
      <p>Item 2. Properties ..................... 42</p>
      <p><b>Item 1A. Risk Factors</b></p>
      <p>{_body(5000)}</p>
      <p><b>Item 2. Properties</b></p>
      <p>Our headquarters is in San Francisco.</p>
    </body></html>
    """
    result = extract_item_1a(html)
    assert result is not None
    # Full body, not the short TOC stub
    assert len(result) > 2000


def test_extract_item_1a_legacy_plain_text():
    """Older filings are plain-text with ALL CAPS headers on their own
    lines."""
    from app.engines.sec_section_parser import extract_item_1a

    body = _body(4000)
    text = (
        "ITEM 1. BUSINESS\n"
        "We make widgets.\n"
        "\n"
        "ITEM 1A. RISK FACTORS\n"
        f"{body}\n"
        "\n"
        "ITEM 2. PROPERTIES\n"
        "We own a factory.\n"
    )
    result = extract_item_1a(text)
    assert result is not None
    assert "widgets" not in result
    assert "We own a factory" not in result


def test_extract_item_1a_missing_returns_none():
    """10-Q filings have no Item 1A — should cleanly return None."""
    from app.engines.sec_section_parser import extract_item_1a

    html = """
    <html><body>
      <p><b>Item 1. Financial Statements</b></p>
      <p>Consolidated balance sheet...</p>
      <p><b>Item 2. Management's Discussion</b></p>
      <p>Results of operations...</p>
    </body></html>
    """
    assert extract_item_1a(html) is None


def test_extract_item_1a_tiny_section_returns_none():
    """Filings that incorporate Item 1A by reference have a short stub.
    Below the 2000-char minimum → None rather than a garbage stub."""
    from app.engines.sec_section_parser import extract_item_1a

    html = """
    <html><body>
      <p><b>Item 1A. Risk Factors</b></p>
      <p>See the discussion of risk factors in our prior Annual Report.</p>
      <p><b>Item 1B. Unresolved Staff Comments</b></p>
      <p>None.</p>
    </body></html>
    """
    # The stub is well under 2000 chars — should be rejected.
    result = extract_item_1a(html)
    assert result is None


def test_extract_item_1a_empty_input():
    """Defensive — empty or trivially small input returns None."""
    from app.engines.sec_section_parser import extract_item_1a

    assert extract_item_1a("") is None
    assert extract_item_1a("short") is None
    assert extract_item_1a("<html></html>") is None


def test_extract_item_1a_handles_pipe_separator():
    """Phase Q (2026-05) #2 regression — AIG's 2025 10-K renders the
    section heading as 'ITEM 1A | Risk Factors' (literal pipe between
    the item number and the section name). The pre-Q separator class
    `[\\-–—:\\s ]+` didn't include `|`, so the regex fell through to
    TOC-only matches that got filtered by the min-chars floor."""
    from app.engines.sec_section_parser import extract_item_1a

    html = f"""
    <html><body>
      <p><b>ITEM 1A | Risk Factors</b></p>
      <p>{_body(5000)}</p>
      <p><b>Item 1B | Unresolved Staff Comments</b></p>
      <p>None.</p>
    </body></html>
    """
    result = extract_item_1a(html)
    assert result is not None, "Item 1A with pipe separator must extract"
    assert len(result) > 2000


def test_extract_item_1a_handles_space_between_digit_and_letter():
    """Phase Q (2026-05) regression — TEM's 2026-02-24 10-K renders as
    'Item 1 A. Risk Fact ors' (hard space between '1' and 'A', and a
    word-internal space inside 'Factors'). The pre-Q regex `1A\\.?`
    matched only the literal 2-char `1A` and missed this; the digit-
    letter pair now tolerates one optional space via `1\\s?A`."""
    from app.engines.sec_section_parser import extract_item_1a

    html = f"""
    <html><body>
      <p><b>Item 1 A. Risk Fact ors</b></p>
      <p>{_body(5000)}</p>
      <p><b>Item 1B. Unresolved Staff Comments</b></p>
      <p>None.</p>
    </body></html>
    """
    result = extract_item_1a(html)
    assert result is not None, "Item 1A with digit-letter space must extract"
    assert len(result) > 2000, "extracted body should be the full section"
    # Sanity: existing canonical spacing still works.
    assert extract_item_1a(
        f"<html><body><p><b>Item 1A. Risk Factors</b></p><p>{_body(5000)}</p>"
        f"<p><b>Item 1B</b></p></body></html>"
    ) is not None


def test_extract_sections_returns_dict():
    """Top-level API returns a dict keyed by section name."""
    from app.engines.sec_section_parser import extract_sections

    html = f"""
    <html><body>
      <p><b>Item 1A. Risk Factors</b></p>
      <p>{_body(5000)}</p>
      <p><b>Item 2. Properties</b></p>
      <p>Offices.</p>
    </body></html>
    """
    sections = extract_sections(html)
    assert "item_1a" in sections
    assert len(sections["item_1a"]) > 2000


# ---------------------------------------------------------------------------
# Item 7 MD&A extraction
# ---------------------------------------------------------------------------

def _mda_body(n_chars: int = 8000) -> str:
    """Generate a realistic MD&A paragraph of approx n chars."""
    para = (
        "During the year we continued to invest in our AI platform and "
        "expand into adjacent enterprise verticals. Revenue growth was "
        "driven by strong uptake in our data-center segment, which grew "
        "42% year-over-year. We expect the addressable market to expand "
        "meaningfully over the next three to five years as enterprises "
        "migrate workloads to hybrid-cloud architectures. "
    )
    out, total = [], 0
    while total < n_chars:
        out.append(para)
        total += len(para)
    return "\n".join(out)


def test_extract_item_7_from_modern_html():
    """Item 7 should extract and stop at Item 7A or Item 8."""
    from app.engines.sec_section_parser import extract_item_7

    html = f"""
    <html><body>
      <p><b>Item 1A. Risk Factors</b></p>
      <p>We face many risks.</p>
      <p><b>Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations</b></p>
      <p>{_mda_body(6000)}</p>
      <p><b>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</b></p>
      <p>Our market risk is primarily interest-rate risk.</p>
      <p><b>Item 8. Financial Statements</b></p>
      <p>Consolidated balance sheet...</p>
    </body></html>
    """
    result = extract_item_7(html)
    assert result is not None
    assert "AI platform" in result
    # Should stop at Item 7A — not include market-risk disclosures
    assert "interest-rate risk" not in result
    assert "Consolidated balance sheet" not in result
    assert 3000 < len(result) < 120_000


def test_extract_item_7_stops_at_item_8_when_7a_absent():
    """Not every filing has Item 7A — parser must still terminate at Item 8."""
    from app.engines.sec_section_parser import extract_item_7

    html = f"""
    <html><body>
      <p><b>Item 7. Management's Discussion and Analysis</b></p>
      <p>{_mda_body(5000)}</p>
      <p><b>Item 8. Financial Statements</b></p>
      <p>We present consolidated statements of operations.</p>
    </body></html>
    """
    result = extract_item_7(html)
    assert result is not None
    assert "consolidated statements" not in result


def test_extract_item_7_skips_table_of_contents_match():
    """TOC entry for Item 7 is short — body match should be selected."""
    from app.engines.sec_section_parser import extract_item_7

    html = f"""
    <html><body>
      <p><b>TABLE OF CONTENTS</b></p>
      <p>Item 7. Management's Discussion and Analysis .......... 35</p>
      <p>Item 8. Financial Statements .......................... 82</p>
      <p><b>Item 7. Management's Discussion and Analysis</b></p>
      <p>{_mda_body(5000)}</p>
      <p><b>Item 8. Financial Statements</b></p>
      <p>...</p>
    </body></html>
    """
    result = extract_item_7(html)
    assert result is not None
    assert len(result) > 3000


def test_extract_item_7_missing_returns_none():
    """10-Q filings and smaller-reporter 10-Ks don't have Item 7."""
    from app.engines.sec_section_parser import extract_item_7

    html = """
    <html><body>
      <p><b>Item 1. Financial Statements</b></p>
      <p>Our condensed balance sheet...</p>
      <p><b>Item 2. Management's Discussion</b></p>
      <p>Results of operations...</p>
    </body></html>
    """
    assert extract_item_7(html) is None


# ---------------------------------------------------------------------------
# Item 1 Business extraction
# ---------------------------------------------------------------------------

def test_extract_item_1_stops_at_item_1a():
    """Item 1 Business body is bounded by Item 1A Risk Factors."""
    from app.engines.sec_section_parser import extract_item_1

    html = f"""
    <html><body>
      <p><b>Item 1. Business</b></p>
      <p>{_mda_body(5000)}</p>
      <p><b>Item 1A. Risk Factors</b></p>
      <p>We face material risks.</p>
    </body></html>
    """
    result = extract_item_1(html)
    assert result is not None
    assert "AI platform" in result
    assert "material risks" not in result


def test_extract_item_1_missing_returns_none():
    """Filings that use a non-standard Item 1 heading return None."""
    from app.engines.sec_section_parser import extract_item_1

    html = """
    <html><body>
      <p>Annual Report on Form 10-K</p>
      <p>We make widgets.</p>
    </body></html>
    """
    assert extract_item_1(html) is None


def test_extract_sections_returns_all_three():
    """Top-level helper returns every section it finds."""
    from app.engines.sec_section_parser import extract_sections

    html = f"""
    <html><body>
      <p><b>Item 1. Business</b></p>
      <p>{_body(3000)}</p>
      <p><b>Item 1A. Risk Factors</b></p>
      <p>{_body(5000)}</p>
      <p><b>Item 2. Properties</b></p>
      <p>We lease offices.</p>
      <p><b>Item 7. Management's Discussion and Analysis</b></p>
      <p>{_mda_body(5000)}</p>
      <p><b>Item 7A. Market Risk</b></p>
      <p>Interest-rate risk.</p>
    </body></html>
    """
    sections = extract_sections(html)
    assert set(sections.keys()) == {"item_1", "item_1a", "item_7"}
    assert len(sections["item_1"]) > 2000
    assert len(sections["item_1a"]) > 2000
    assert len(sections["item_7"]) > 3000


# ── Phase-3 fixes: CHD whitespace artifact + GE bare header fallback ──

def test_extract_item_1a_handles_split_item_word():
    """CHD 2025 10-K rendered the header as 'I TEM 1A. RISK FACTORS' —
    the HTML-to-text extractor split 'ITEM' into 'I TEM' across spans."""
    from app.engines.sec_section_parser import extract_item_1a

    html = f"""
    <html><body>
      <p>I TEM 1. BUSINESS</p>
      <p>{_body(2500)}</p>
      <p>I TEM 1A. RISK FACTORS</p>
      <p>{_body(5000)}</p>
      <p>IT EM 2. PROPERTIES</p>
      <p>End.</p>
    </body></html>
    """
    result = extract_item_1a(html)
    assert result is not None
    assert len(result) > 2000


def test_extract_item_1a_falls_back_to_bare_risk_factors_header():
    """GE 2025 10-K omits 'Item 1A.' prefix entirely and uses a
    standalone 'RISK FACTORS. The following ...' heading after a
    page-break separator."""
    from app.engines.sec_section_parser import extract_item_1a

    html = f"""
    <html><body>
      <p>2025 FORM 10-K 23</p>
      <p>RISK FACTORS. The following discussion of the material factors
      that may affect us is presented in three groups.</p>
      <p>{_body(5000)}</p>
      <p>Item 2. Properties</p>
      <p>End.</p>
    </body></html>
    """
    result = extract_item_1a(html)
    assert result is not None
    assert len(result) > 2000


def test_extract_item_1a_bare_header_ignores_inline_references():
    """The bare-header fallback must not match inline references like
    'see RISK FACTORS in Item 1A' — it requires 'RISK FACTORS' followed
    by 'The following', which inline references never have."""
    from app.engines.sec_section_parser import extract_item_1a

    html = f"""
    <html><body>
      <p>For more information about RISK FACTORS see our other filings.</p>
      <p>This filing has no actual section header.</p>
    </body></html>
    """
    assert extract_item_1a(html) is None


def test_extract_item_7_falls_back_to_bare_md_a_header():
    """GE-style filings use a standalone 'MANAGEMENT'S DISCUSSION AND
    ANALYSIS' header without the 'Item 7.' prefix."""
    from app.engines.sec_section_parser import extract_item_7

    html = f"""
    <html><body>
      <p>2025 FORM 10-K 7</p>
      <p>MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION</p>
      <p>{_mda_body(5000)}</p>
      <p>Item 8. Financial Statements</p>
      <p>End.</p>
    </body></html>
    """
    result = extract_item_7(html)
    assert result is not None
    assert len(result) > 3000


# ── 20-F (foreign private issuer) extractors ──

def test_extract_item_3d_risk_factors_20f_finds_bare_header():
    """TSM-style 20-F: 'Risk Factors' standalone heading followed by
    'We wish to caution' paragraph."""
    from app.engines.sec_section_parser import extract_item_3d_risk_factors_20f

    html = f"""
    <html><body>
      <p>Item 3. Key Information</p>
      <p>Some preamble.</p>
      <p>Risk Factors</p>
      <p>We wish to caution readers that the following important factors {_body(5000)}</p>
      <p>Item 4. Information on the Company</p>
      <p>End.</p>
    </body></html>
    """
    result = extract_item_3d_risk_factors_20f(html)
    assert result is not None
    assert len(result) > 2000


def test_extract_item_5_mda_20f_extracts_operating_review():
    """20-F Item 5: 'OPERATING AND FINANCIAL REVIEW AND PROSPECTS'."""
    from app.engines.sec_section_parser import extract_item_5_mda_20f

    html = f"""
    <html><body>
      <p>ITEM 4A. UNRESOLVED STAFF COMMENTS</p>
      <p>None.</p>
      <p>ITEM 5. OPERATING AND FINANCIAL REVIEWS AND PROSPECTS</p>
      <p>The following discussion {_mda_body(5000)}</p>
      <p>ITEM 6. DIRECTORS, SENIOR MANAGEMENT</p>
      <p>End.</p>
    </body></html>
    """
    result = extract_item_5_mda_20f(html)
    assert result is not None
    assert len(result) > 3000


def test_extract_item_4_business_20f_extracts_information_on_company():
    """20-F Item 4: 'INFORMATION ON THE COMPANY'."""
    from app.engines.sec_section_parser import extract_item_4_business_20f

    html = f"""
    <html><body>
      <p>ITEM 3. KEY INFORMATION</p>
      <p>Risk Factors</p>
      <p>We may face issues. {_body(5000)}</p>
      <p>ITEM 4. INFORMATION ON THE COMPANY</p>
      <p>Our History and Structure {_body(5000)}</p>
      <p>ITEM 4A. UNRESOLVED STAFF COMMENTS</p>
      <p>End.</p>
    </body></html>
    """
    result = extract_item_4_business_20f(html)
    assert result is not None
    assert len(result) > 2000


def test_extract_item_3d_20f_returns_none_when_absent():
    """20-F bare-Risk-Factors fallback should not match arbitrary text."""
    from app.engines.sec_section_parser import extract_item_3d_risk_factors_20f

    html = "<html><body><p>This is just a 10-K with normal Item 1A. Risk Factors content but the body does not start with the right phrase.</p></body></html>"
    assert extract_item_3d_risk_factors_20f(html) is None


# ── Round-2: Brookfield, DOX, RACE, ONON, PHYS patterns ──

def test_extract_item_3d_20f_handles_3d_digit_letter_prefix():
    """BEPC/BIPC use '3.D RISK FACTORS' (digit-letter combo)."""
    from app.engines.sec_section_parser import extract_item_3d_risk_factors_20f

    html = f"""
    <html><body>
      <p>3.D RISK FACTORS</p>
      <p>Summary of Risk Factors</p>
      <p>The following summarizes some, but not all, of the risks. {_body(5000)}</p>
      <p>ITEM 4. INFORMATION ON THE COMPANY</p>
    </body></html>
    """
    result = extract_item_3d_risk_factors_20f(html)
    assert result is not None
    assert len(result) > 2000


def test_extract_item_3d_20f_handles_inline_item3_key_information():
    """DOX uses 'ITEM 3. KEY INFORMATION Risk Factors' on a single line."""
    from app.engines.sec_section_parser import extract_item_3d_risk_factors_20f

    html = f"""
    <html><body>
      <p>ITEM 3. KEY INFORMATION Risk Factors</p>
      <p>Risks Related to Our Business and Industry</p>
      <p>We are exposed to general global economic and market conditions {_body(5000)}</p>
      <p>Item 4. Information on the Company</p>
    </body></html>
    """
    result = extract_item_3d_risk_factors_20f(html)
    assert result is not None
    assert len(result) > 2000


def test_extract_item_3d_20f_handles_in_addition_starter():
    """ONON uses 'D. Risk Factors' followed by 'In addition to the other information'."""
    from app.engines.sec_section_parser import extract_item_3d_risk_factors_20f

    html = f"""
    <html><body>
      <p>C. Reasons for Offer and Use of Proceeds</p>
      <p>Not applicable.</p>
      <p>D. Risk Factors</p>
      <p>In addition to the other information contained in this Annual Report,
      the following risk factors should be carefully considered. {_body(5000)}</p>
      <p>Item 4. Information on the Company</p>
    </body></html>
    """
    result = extract_item_3d_risk_factors_20f(html)
    assert result is not None
    assert len(result) > 2000


def test_extract_item_3d_20f_handles_the_risks_starter():
    """PHYS uses 'D. Risk Factors' followed by 'The risks and uncertainties described below'."""
    from app.engines.sec_section_parser import extract_item_3d_risk_factors_20f

    html = f"""
    <html><body>
      <p>C. Reasons for Offer and Use of Proceeds</p>
      <p>Not applicable.</p>
      <p>D. Risk Factors</p>
      <p>The risks and uncertainties described below are not the only ones
      we face. {_body(5000)}</p>
      <p>ITEM 4 - INFORMATION ON THE COMPANY</p>
    </body></html>
    """
    result = extract_item_3d_risk_factors_20f(html)
    assert result is not None
    assert len(result) > 2000


def test_extract_item_5_20f_falls_back_to_bare_mda_header():
    """RACE 2025 20-F drops 'Item 5.' prefix and uses standalone
    'MANAGEMENT'S DISCUSSION AND ANALYSIS' heading."""
    from app.engines.sec_section_parser import extract_item_5_mda_20f

    html = f"""
    <html><body>
      <p>Item 4A. Unresolved Staff Comments</p>
      <p>None.</p>
      <p>MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS OF THE GROUP</p>
      <p>The following discussion of our financial condition and results of operations {_mda_body(5000)}</p>
      <p>Item 6. Directors</p>
    </body></html>
    """
    result = extract_item_5_mda_20f(html)
    assert result is not None
    assert len(result) > 3000


# ── A9 (2026-05-20) — 10-Q Part I Item 2 MD&A ───────────────────────


def test_extract_item_2_mda_10q_from_modern_html():
    """AAPL/MSFT-style 10-Q: Part I Item 2 MD&A bounded by Item 3
    (Quantitative & Qualitative Disclosures)."""
    from app.engines.sec_section_parser import extract_item_2_mda_10q

    html = f"""
    <html><body>
      <p><b>PART I — FINANCIAL INFORMATION</b></p>
      <p><b>Item 1. Financial Statements</b></p>
      <p>Condensed consolidated balance sheets...</p>
      <p><b>Item 2. Management's Discussion and Analysis of Financial Condition and Results of Operations</b></p>
      <p>{_mda_body(5000)}</p>
      <p><b>Item 3. Quantitative and Qualitative Disclosures About Market Risk</b></p>
      <p>There have been no material changes.</p>
      <p><b>Item 4. Controls and Procedures</b></p>
      <p>Evaluation of disclosure controls...</p>
    </body></html>
    """
    result = extract_item_2_mda_10q(html)
    assert result is not None
    assert len(result) > 3000
    # Stops at Item 3 boundary
    assert "There have been no material changes" not in result
    assert "Evaluation of disclosure controls" not in result


def test_extract_item_2_10q_falls_back_to_bare_mda_header():
    """10-Q variants that drop the 'Item 2.' prefix and use a
    standalone 'MANAGEMENT'S DISCUSSION AND ANALYSIS' heading."""
    from app.engines.sec_section_parser import extract_item_2_mda_10q

    html = f"""
    <html><body>
      <p>Part I Item 1 Financial Statements</p>
      <p>Tables...</p>
      <p>MANAGEMENT'S DISCUSSION AND ANALYSIS</p>
      <p>{_mda_body(4000)}</p>
      <p>Item 3. Quantitative and Qualitative Disclosures</p>
      <p>None.</p>
    </body></html>
    """
    result = extract_item_2_mda_10q(html)
    assert result is not None
    assert len(result) > 2000


def test_extract_item_2_10q_stops_at_part_ii_boundary():
    """When Item 3 and Item 4 are absent (e.g. when the 10-Q jumps
    straight to Part II), extraction must stop at Part II."""
    from app.engines.sec_section_parser import extract_item_2_mda_10q

    html = f"""
    <html><body>
      <p>Item 2. Management's Discussion and Analysis</p>
      <p>{_mda_body(4000)}</p>
      <p>PART II — OTHER INFORMATION</p>
      <p>Item 1. Legal Proceedings</p>
      <p>We are party to various legal proceedings.</p>
    </body></html>
    """
    result = extract_item_2_mda_10q(html)
    assert result is not None
    assert "various legal proceedings" not in result
    assert "Legal Proceedings" not in result


def test_extract_item_2_10q_missing_returns_none():
    """10-Q without an MD&A section (rare) should return None."""
    from app.engines.sec_section_parser import extract_item_2_mda_10q

    html = """
    <html><body>
      <p>Item 1. Financial Statements</p>
      <p>Tables...</p>
      <p>Item 3. Quantitative and Qualitative Disclosures</p>
      <p>None.</p>
    </body></html>
    """
    assert extract_item_2_mda_10q(html) is None


def test_extract_item_2_10q_tiny_section_returns_none():
    """Section shorter than the 2k char floor (e.g. TOC stub) should
    be skipped as a false positive."""
    from app.engines.sec_section_parser import extract_item_2_mda_10q

    html = """
    <html><body>
      <p>Item 2. Management's Discussion and Analysis</p>
      <p>Brief note here.</p>
      <p>Item 3. Quantitative and Qualitative Disclosures</p>
      <p>None.</p>
    </body></html>
    """
    assert extract_item_2_mda_10q(html) is None


def test_extract_item_2_10q_empty_input():
    from app.engines.sec_section_parser import extract_item_2_mda_10q
    assert extract_item_2_mda_10q("") is None
    assert extract_item_2_mda_10q("short") is None
