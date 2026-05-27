from __future__ import annotations

"""WS0 — evidence provenance ledger tests."""

from app.engines import evidence_provenance as ep


# ── Text-header detection (builder-agnostic) ────────────────────────────────

def test_text_ledger_classifies_and_ratios():
    text = """## QUANT BRIEFING: AAPL
### INTERNAL MODEL VALUATION (NOT analyst consensus)
  stuff
### FUNDAMENTALS
  stuff
### CONSENSUS ESTIMATES
  stuff
### SELL-SIDE ANALYST CONSENSUS
  stuff
### TECHNICAL SIGNALS
  stuff
### FILING SENTIMENT
  stuff
### INSIDER ACTIVITY
  stuff
### RECENT NEWS
  stuff
"""
    led = ep.compute_ledger_from_text(text)
    counts = led["counts"]
    # consensus + sell-side + news = 3 independent
    assert counts[ep.INDEPENDENT] == 3
    # technicals + insider = 2 market-derived
    assert counts[ep.MARKET_DERIVED] == 2
    # fundamentals + filing sentiment = 2 self-reported
    assert counts[ep.SELF_REPORTED] == 2
    # internal model valuation = 1 derived
    assert counts[ep.DERIVED] == 1
    assert led["total_blocks"] == 8
    assert led["independent_blocks"] == 5
    assert led["independence_ratio"] == round(5 / 8, 3)


def test_text_ledger_handles_batch_header_variants():
    # batch runner uses "SELL-SIDE RATINGS" / "TECHNICALS" / "PEER COMPS"
    text = "### SELL-SIDE RATINGS\n### TECHNICALS\n### PEER COMPS\n### FORENSIC QUALITY\n"
    led = ep.compute_ledger_from_text(text)
    assert led["counts"][ep.INDEPENDENT] == 1     # sell-side
    assert led["counts"][ep.MARKET_DERIVED] == 2  # technicals + peer comps
    assert led["counts"][ep.SELF_REPORTED] == 1   # forensic


def test_text_ledger_dedupes_same_block():
    # two phrasings of sell-side should count once
    text = "### SELL-SIDE RATINGS\n### SELL-SIDE ANALYST CONSENSUS\n"
    led = ep.compute_ledger_from_text(text)
    assert led["counts"][ep.INDEPENDENT] == 1
    assert led["total_blocks"] == 1


def test_text_ledger_ignores_its_own_header():
    text = "### CONSENSUS ESTIMATES\n### EVIDENCE PROVENANCE LEDGER\n  Independence ratio: 100%\n"
    led = ep.compute_ledger_from_text(text)
    assert led["total_blocks"] == 1  # only consensus, not the ledger header


def test_text_ledger_empty():
    led = ep.compute_ledger_from_text("")
    assert led["total_blocks"] == 0
    assert led["independence_ratio"] == 0.0


# ── Field-based detection (production QuantBriefing path) ────────────────────

class _FakeBriefing:
    """Duck-typed QuantBriefing for compute_ledger."""
    def __init__(self, **kw):
        for k in (
            "valuation_methods", "dispersion", "forensic", "fundamentals",
            "consensus", "sell_side", "technicals", "filing_sentiment",
            "insider", "forward_model", "comps", "quant_baseline",
        ):
            setattr(self, k, kw.get(k))


def test_field_ledger_counts():
    b = _FakeBriefing(
        valuation_methods=[{"m": 1}],     # derived
        fundamentals={"x": 1},            # self-reported
        forensic={"piotroski_f": 8},      # self-reported
        consensus={"ntm_eps_est": 1},     # independent
        sell_side={"target_mean": 200},   # independent
        technicals={"rsi_14": 50},        # market
        insider={"net_buy_90d_usd": 1},   # market
    )
    led = ep.compute_ledger(b, dynamic_present={"news": True, "top_down": True})
    # independent: consensus, sell_side, news, top_down = 4
    assert led["counts"][ep.INDEPENDENT] == 4
    # market: technicals, insider = 2
    assert led["counts"][ep.MARKET_DERIVED] == 2
    # self-reported: fundamentals, forensic = 2
    assert led["counts"][ep.SELF_REPORTED] == 2
    # derived: valuation_methods = 1
    assert led["counts"][ep.DERIVED] == 1
    assert led["total_blocks"] == 9
    assert led["independent_blocks"] == 6


def test_field_ledger_empty_block_not_counted():
    b = _FakeBriefing(consensus={}, fundamentals=None, technicals={"rsi_14": 1})
    led = ep.compute_ledger(b)
    # empty dict / None not present; only technicals counts
    assert led["total_blocks"] == 1
    assert led["counts"][ep.MARKET_DERIVED] == 1


def test_field_ledger_surfaces_institutional_short_and_regulatory_news():
    """Regression: to_llm_context sets these dynamic presence flags, but they
    were absent from _DYNAMIC_PROVENANCE, so the persisted/displayed ledger
    silently dropped the 13F + short-interest + news-regulatory blocks (the
    institutional/market-structure data-gap work). They must now count."""
    b = _FakeBriefing(fundamentals={"x": 1})  # one self-reported anchor
    led = ep.compute_ledger(
        b,
        dynamic_present={
            "institutional": True,
            "short_interest": True,
            "regulatory_news": True,
        },
    )
    labels = {blk["block"] for blk in led["blocks"]}
    assert "13F institutional flow" in labels
    assert "Short interest" in labels
    assert "Regulatory & policy (news-derived)" in labels
    # 13F + short interest are market-derived; news-regulatory is independent.
    assert led["counts"][ep.MARKET_DERIVED] == 2
    assert led["counts"][ep.INDEPENDENT] == 1


# ── Render ──────────────────────────────────────────────────────────────────

def test_render_block_includes_ratio_and_self_reported_list():
    led = ep.compute_ledger_from_text(
        "### FUNDAMENTALS\n### CONSENSUS ESTIMATES\n### TECHNICAL SIGNALS\n"
    )
    rendered = ep.render_ledger_block(led)
    assert "EVIDENCE PROVENANCE LEDGER" in rendered
    assert "Independence ratio" in rendered
    # fundamentals is self-reported and should be named
    assert "Fundamentals" in rendered


def test_render_block_empty_is_blank():
    assert ep.render_ledger_block({"total_blocks": 0}) == ""
