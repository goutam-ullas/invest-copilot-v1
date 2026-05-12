"""Tests for docloader_modules.parsing.extract_text_from_html.

Phase Q (2026-05) — guards the `max_strings` cap from regressing back
to a value too small to handle modern iXBRL filings. AIG's 2025 10-K
has 12,368 stripped_strings of which only 576 pass the prose filter,
and ALL 576 sit past raw-string position 4000 (after the XBRL context
/ TOC / page-header prefix). The pre-Q cap of 4000 returned empty for
those filings.
"""
from __future__ import annotations


def _strip_nuls(s):
    return s.replace("\x00", "") if s else s


def test_extract_text_from_html_handles_prose_past_4000th_string():
    """A doc with 5000 noise tags BEFORE a prose body should still
    yield the prose. Pre-Phase-Q this test would fail."""
    from app.engines.docloader_modules.parsing import extract_text_from_html

    noise_tags = "".join(f"<span>n{i}</span>" for i in range(5000))
    long_prose = (
        "We operate one of the world's largest insurance organizations, "
        "providing property casualty insurance, life insurance, retirement "
        "products and general insurance products. Our financial strength and "
        "broad product portfolio enable us to provide compelling solutions to "
        "individuals, corporations and other institutions. "
    ) * 20  # ~6000 chars of repeated prose
    html = f"<html><body>{noise_tags}<div>{long_prose}</div></body></html>"

    out = extract_text_from_html(
        html,
        parser="lxml",
        max_content_chars=45000,
        strip_nuls=_strip_nuls,
    )
    assert len(out) > 900, (
        f"prose past 4000th string must extract; got {len(out)} chars"
    )
    assert "insurance" in out.lower()


def test_extract_text_from_html_respects_max_content_chars():
    """The output cap (max_content_chars) must be respected even with
    the higher max_strings cap. Prevents runaway output."""
    from app.engines.docloader_modules.parsing import extract_text_from_html

    long_prose = (
        "This is a long paragraph of repeated test prose that exceeds "
        "any reasonable per-paragraph length and helps us verify the "
        "max_content_chars output cap is enforced correctly downstream. "
    ) * 200  # ~36000 chars
    html = f"<html><body><div>{long_prose}</div></body></html>"

    out = extract_text_from_html(
        html,
        parser="lxml",
        max_content_chars=1000,
        strip_nuls=_strip_nuls,
    )
    assert len(out) <= 1000


def test_extract_text_from_html_filters_xbrl_namespaces():
    """XBRL URIs like http://fasb.org/us-gaap/... should NOT appear in
    extracted prose. The `looks_like_prose` filter rejects them."""
    from app.engines.docloader_modules.parsing import extract_text_from_html

    html = """
    <html><body>
      <span>http://fasb.org/us-gaap/2025#SellingGeneralAndAdministrativeExpense</span>
      <span>http://fasb.org/us-gaap/2025#OperatingIncomeLoss</span>
      <div>We provide insurance products to consumers and businesses across
      multiple geographies. Our underwriting discipline and balance sheet
      strength enable us to take on more risk than our peers can absorb,
      producing durable competitive advantages.</div>
    </body></html>
    """
    out = extract_text_from_html(
        html,
        parser="lxml",
        max_content_chars=45000,
        strip_nuls=_strip_nuls,
    )
    assert "fasb.org" not in out
    assert "insurance products" in out


def test_extract_text_from_html_empty_input():
    """Empty / trivial inputs return empty string, not None."""
    from app.engines.docloader_modules.parsing import extract_text_from_html

    out = extract_text_from_html(
        "",
        parser="lxml",
        max_content_chars=1000,
        strip_nuls=_strip_nuls,
    )
    assert out == ""
