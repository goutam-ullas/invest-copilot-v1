# tests/test_spac_crawl.py
"""Guards for the SPAC trust-arb spec — the last untested Phase-4 mechanism.

`trust_per_share` is the redemption floor and the entire reason this strategy differs from the merger
arb the scout refuted. If it is wrong, the strategy measures a downside that does not exist — which is
strictly worse than measuring nothing, because a fictional floor looks like safety.
"""
from __future__ import annotations

import pytest

from app.evals import spac_crawl as sc

pytestmark = pytest.mark.unit


class _Conn:
    """Minimal stand-in: the writer must REFUSE bad rows before touching a database."""
    def __init__(self):
        self.executed = []

        class _E:
            class dialect:
                name = "sqlite"
        self.engine = _E()

    def execute(self, *a, **k):
        self.executed.append(a)


def test_writer_refuses_an_implausible_trust_value():
    """A trust floor outside $8–12 is the model reading the wrong number — a total, a warrant strike,
    a share count. Refuse the row: a WRONG floor is worse than a missing one."""
    for bad in (None, 0.0, 1.5, 250_000_000.0, 10_000.0, "<UNKNOWN>", "null"):
        c = _Conn()
        status = sc._write(c, {"accession": "a"}, {"is_spac_ipo": True, "trust_per_share": bad})
        assert status == "no_trust_value", f"accepted implausible trust {bad!r}"
        assert not c.executed, f"wrote a row despite an implausible trust {bad!r}"


def test_writer_accepts_the_real_observed_range():
    """10.00 / 10.10 / 10.15 are the values the validation run actually returned from real filings."""
    for good in (10.0, 10.10, 10.15, 10.20, "10.00"):
        c = _Conn()
        status = sc._write(c, {"accession": "a"}, {"is_spac_ipo": True, "trust_per_share": good,
                                                   "ticker": "xyz"})
        assert status == "written", f"rejected a valid trust value {good!r}"
        assert c.executed


def test_writer_refuses_a_non_spac_before_looking_at_anything_else():
    """`is_spac_ipo` is a STRING 'false' from the model — truthy in Python if not coerced."""
    for flag in (False, "false", "False", "no", 0):
        c = _Conn()
        assert sc._write(c, {"accession": "a"},
                         {"is_spac_ipo": flag, "trust_per_share": 10.0}) == "not_spac"
        assert not c.executed


def test_name_prefilter_separates_spacs_from_ordinary_prospectuses():
    """424B4 is the form for EVERY prospectus. Without this filter two-thirds of the spend classifies
    secondary offerings — measured on 2021: 1,360 filings, 450 matches, 910 model calls avoided.

    The negatives are real companies whose 424B4s appeared in the first validation run."""
    for name in ("Growth Capital Acquisition Corp.", "Venus Acquisition Corp",
                 "Haymaker Acquisition Corp. III", "SCP & CO Healthcare Acquisition Co",
                 "Some Blank Check Company Ltd"):
        assert sc._name_looks_like_spac({"company": name}), f"missed a SPAC: {name}"
    for name in ("Option Care Health, Inc.", "Energy Transfer LP", "DUCK CREEK TECHNOLOGIES, INC.",
                 "BLONDER TONGUE LABORATORIES INC", "GT Biopharma, Inc.", ""):
        assert not sc._name_looks_like_spac({"company": name}), f"false positive: {name}"


def test_spec_disables_the_price_prefilter():
    """A SPAC has NO price history before its IPO. The merger crawl's pre-filter — does this target
    have survivorship-free prices? — would reject 100% of SPACs, and the crawl would return nothing
    while looking like it ran correctly."""
    s = sc.spec()
    assert s.require_price_history is False, "the price pre-filter would reject every SPAC"
    assert s.name_prefilter is not None, "no cheap filter -> paying to classify every prospectus"
    assert s.forms == {"424B4"}
    assert s.dedupe_window_days == 0, "every 424B4 is its own IPO; collapsing would merge distinct SPACs"


def test_keywords_reach_the_TICKER_not_just_the_trust_value():
    """Both fields are load-bearing, and only one of them was being extracted.

    The ticker is what joins this table to prices — without it the strategy cannot be measured at
    all, so a crawl that captures a perfect trust value and no symbol is worthless. Measured: with
    trust-account phrases alone the extractor returned a ticker for 1 filing in 30, because the
    symbol sits at char ~7,600–14,600 in real prospectuses (GCACU, VENAU, TCACU) — far past the
    3,500-char cover slice — and the word 'symbol' never entered the assembled window. After adding
    'under the symbol' as the FIRST keyword: 8/8.

    Guarded on the keyword list rather than on a live filing so it cannot regress silently offline.
    """
    assert "under the symbol" in sc.KEYWORDS, (
        "the extraction window cannot reach the ticker; the price join will be empty")
    assert sc.KEYWORDS[0] == "under the symbol", (
        "the symbol keyword must come FIRST — the window fills in keyword order and the trust "
        "phrases alone consume the budget")
    assert any("trust account" in k for k in sc.KEYWORDS), "the trust value is still load-bearing"
