"""
curated_sample.py — Phase CC2 fixed 10-symbol panel + 3-ETF mini-panel
for accuracy_rigor evals.

Why a fixed sample:

  Accuracy & rigor evals (numeric consistency, scenario coherence, debate
  quality, narrative grounding, etc.) iterate on prompts and code. Re-running
  them on the production universe (~150-200 symbols × ~$2.50/symbol on Opus)
  costs ~$450/run, which makes weekly iteration expensive. A 10-symbol panel
  costs ~$25/run — three orders of magnitude cheaper, suitable for daily
  iteration during prompt-engineering loops.

How the panel was chosen:

  Each symbol stresses a different pipeline path. Together they cover:
    - mega-cap mature (AAPL, MSFT, JNJ, COST, KO, JPM)
    - high-growth + optionality-heavy (NVDA, TSLA)
    - sector-edge financial XBRL (JPM)
    - commodity / cyclical (XOM)
    - segment-DCF heavy (MSFT, UBER)
    - calibrator stress (TSLA m_start ≈ 0.5%, JNJ pharma)
    - LOE / spinoff complexity (JNJ)
    - recently profitable + segment-relevant (UBER)

  ETF mini-panel exercises the rule-based + LLM-verdict ETF paths:
    - VOO (broad equity index — LLM verdict path)
    - AGG (bond — rule-based path)
    - GLD (commodity — rule-based path)

Sample rotation (Phase CC6 risk mitigation):

  Review the panel composition quarterly. Rotate one symbol per cycle to
  surface new edge cases (junior IPOs, illiquid names, international ADRs)
  as the engine matures into those.
"""

from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class SampleSymbol:
    symbol: str
    rationale: str
    sector: str | None = None


# ── 10-symbol equity panel ──────────────────────────────────────────────────

EQUITY_PANEL: list[SampleSymbol] = [
    SampleSymbol("AAPL", "Mega-cap, mature, multi-segment — baseline.", "Information Technology"),
    SampleSymbol("NVDA", "High-growth, optionality-heavy, AI exposure — extreme upside cases.", "Information Technology"),
    SampleSymbol("MSFT", "Mature but transformation (cloud + AI) — segment DCF stress.", "Information Technology"),
    SampleSymbol("TSLA", "Optionality-pricing + Phase 7.6 multi-method (Cybercab, FSD).", "Consumer Discretionary"),
    SampleSymbol("JNJ", "Mature pharma, LOE + spinoff complexity — calibrator stress (margins).", "Health Care"),
    SampleSymbol("JPM", "Financial — covered universe edge case (financial-specific XBRL concepts).", "Financials"),
    SampleSymbol("XOM", "Commodity-driven — calibrator stress (cyclical margins).", "Energy"),
    SampleSymbol("COST", "Conservative quality compounder — narrow scenario spread baseline.", "Consumer Staples"),
    SampleSymbol("KO", "Dividend-payer, low-growth — cash-return-focused valuation.", "Consumer Staples"),
    SampleSymbol("UBER", "Recently profitable, segment-DCF-relevant (Mobility/Delivery/Freight).", "Industrials"),
]


# ── 3-ETF mini-panel ────────────────────────────────────────────────────────

ETF_PANEL: list[SampleSymbol] = [
    SampleSymbol("VOO", "Broad equity index — exercises ETF LLM-verdict path.", "ETF"),
    SampleSymbol("AGG", "Bond aggregate — exercises ETF rule-based path (bond/cash/alt).", "ETF"),
    SampleSymbol("GLD", "Gold commodity — exercises ETF rule-based path.", "ETF"),
]


# ── API ─────────────────────────────────────────────────────────────────────

def equity_symbols() -> list[str]:
    """The 10 equity tickers in the curated panel."""
    return [s.symbol for s in EQUITY_PANEL]


def etf_symbols() -> list[str]:
    """The 3 ETF tickers in the curated mini-panel."""
    return [s.symbol for s in ETF_PANEL]


def all_symbols() -> list[str]:
    """All 13 tickers (equity panel + ETF mini-panel)."""
    return equity_symbols() + etf_symbols()


def panel_metadata() -> dict[str, list[dict]]:
    """Full panel metadata for surfacing in UIs / reports."""
    return {
        "equity": [
            {"symbol": s.symbol, "rationale": s.rationale, "sector": s.sector}
            for s in EQUITY_PANEL
        ],
        "etf": [
            {"symbol": s.symbol, "rationale": s.rationale, "sector": s.sector}
            for s in ETF_PANEL
        ],
    }


if __name__ == "__main__":
    # `python -m app.evals.curated_sample` prints the panel for sanity.
    import json
    print(json.dumps(panel_metadata(), indent=2))
