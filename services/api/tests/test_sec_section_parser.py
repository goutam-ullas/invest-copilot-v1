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
