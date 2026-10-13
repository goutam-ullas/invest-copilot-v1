from __future__ import annotations

from copy import deepcopy
import json
import logging
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

DEMO_MODE_ENABLED = os.getenv("DEMO_MODE_ENABLED", "0").lower() in ("1", "true", "yes")

# ---------------------------------------------------------------------------
# Template definitions
# ---------------------------------------------------------------------------

TEMPLATES: dict[str, list[dict]] = {
    "tech_heavy": [
        {"symbol": "AAPL",  "qty": 50, "avg_cost": 178.25},
        {"symbol": "MSFT",  "qty": 30, "avg_cost": 380.50},
        # Post-split cost basis. The old $850 figure was a pre-2024-split
        # number; at today's post-split shares it showed a fake loss in the
        # demo portfolio.
        {"symbol": "NVDA",  "qty": 25, "avg_cost": 85.00},
        {"symbol": "GOOGL", "qty": 20, "avg_cost": 155.75},
        {"symbol": "META",  "qty": 35, "avg_cost": 475.00},
        {"symbol": "AMZN",  "qty": 15, "avg_cost": 185.50},
        {"symbol": "TSM",   "qty": 40, "avg_cost": 165.00},
        {"symbol": "AVGO",  "qty": 10, "avg_cost": 175.00},
        # 2026-09-13: a ninth name outside the AI-semis cluster, so the demo
        # shows a driver read on a marketplace business (trips, bookings, take
        # rate) beside the chip names.
        {"symbol": "UBER",  "qty": 60, "avg_cost": 68.00},
    ],
    "diversified_bluechip": [
        {"symbol": "AAPL",  "qty": 25, "avg_cost": 178.25},
        {"symbol": "JPM",   "qty": 30, "avg_cost": 195.00},
        {"symbol": "JNJ",   "qty": 40, "avg_cost": 155.50},
        {"symbol": "PG",    "qty": 35, "avg_cost": 165.00},
        {"symbol": "XOM",   "qty": 50, "avg_cost": 105.75},
        {"symbol": "NEE",   "qty": 45, "avg_cost": 72.50},
        {"symbol": "UNH",   "qty": 12, "avg_cost": 520.00},
        {"symbol": "CAT",   "qty": 20, "avg_cost": 310.00},
        {"symbol": "V",     "qty": 18, "avg_cost": 275.50},
        {"symbol": "HD",    "qty": 15, "avg_cost": 355.00},
    ],
    "sketchy_picks": [
        {"symbol": "GME",   "qty": 200, "avg_cost": 25.50},
        {"symbol": "AMC",   "qty": 500, "avg_cost": 8.75},
        {"symbol": "RIVN",  "qty": 150, "avg_cost": 15.00},
        {"symbol": "LCID",  "qty": 400, "avg_cost": 3.50},
        {"symbol": "PLTR",  "qty": 300, "avg_cost": 22.00},
        {"symbol": "SOFI",  "qty": 250, "avg_cost": 9.50},
        {"symbol": "MARA",  "qty": 180, "avg_cost": 18.00},
        {"symbol": "SMCI",  "qty": 50, "avg_cost": 45.00},
    ],
    "etf_stock_mix": [
        {"symbol": "VOO",   "qty": 50, "avg_cost": 480.00},
        {"symbol": "QQQ",   "qty": 30, "avg_cost": 450.00},
        {"symbol": "VTI",   "qty": 40, "avg_cost": 260.00},
        {"symbol": "AAPL",  "qty": 20, "avg_cost": 178.25},
        {"symbol": "MSFT",  "qty": 15, "avg_cost": 380.50},
        {"symbol": "COST",  "qty": 10, "avg_cost": 750.00},
        {"symbol": "LLY",   "qty": 8,  "avg_cost": 780.00},
        {"symbol": "BRK-B", "qty": 12, "avg_cost": 410.00},
        {"symbol": "SCHD",  "qty": 60, "avg_cost": 78.50},
        {"symbol": "GLD",   "qty": 25, "avg_cost": 215.00},
    ],
}

# ---------------------------------------------------------------------------
# Demo thesis data (pre-written, realistic)
# ---------------------------------------------------------------------------

_DEMO_THESES: dict[str, dict] = {
    "AAPL": {
        "view": "POSITIVE", "conviction": 72,
        "thesis_json": {
            "summary": "Best-in-class ecosystem with durable margins and massive buyback programme.",
            "bull": "Services revenue accelerating; India expansion adds next growth vector.",
            "bear": "Hardware cycle maturity; China regulatory risk; AI features unproven.",
            "catalysts": ["iPhone 17 AI launch", "Services 30% of revenue", "India manufacturing scale"],
        },
    },
    "MSFT": {
        "view": "POSITIVE", "conviction": 78,
        "thesis_json": {
            "summary": "Cloud + AI leader with enterprise lock-in and high incremental margins.",
            "bull": "Azure AI revenue ramping; Copilot monetisation expanding TAM.",
            "bear": "Capex surge compresses near-term FCF; antitrust overhang.",
            "catalysts": ["Azure growth re-acceleration", "Copilot enterprise attach rate", "Gaming synergies"],
        },
    },
    "GOOGL": {
        "view": "POSITIVE", "conviction": 65,
        "thesis_json": {
            "summary": "Search moat intact; Cloud narrowing losses; Waymo optionality underpriced.",
            "bull": "AI Overviews boost query monetisation; Cloud turns profitable.",
            "bear": "DOJ antitrust remedy risk; TikTok eroding youth attention share.",
            "catalysts": ["Cloud profitability inflection", "Gemini enterprise adoption", "Waymo expansion"],
        },
    },
    "AMZN": {
        "view": "POSITIVE", "conviction": 70,
        "thesis_json": {
            "summary": "AWS + advertising flywheel with improving retail margins.",
            "bull": "AWS custom silicon widens margin advantage; ad revenue scales.",
            "bear": "Retail margin compression from logistics capex; union pressure.",
            "catalysts": ["AWS re-acceleration", "Prime ad tier scaling", "Retail margin expansion"],
        },
    },
    "NVDA": {
        "view": "NEUTRAL", "conviction": 58,
        "thesis_json": {
            "summary": "Dominant AI compute franchise but valuation prices perfection.",
            "bull": "Blackwell ramp exceeds supply; inference TAM opens new leg.",
            "bear": "Customer concentration (hyperscalers); AMD/custom silicon competition.",
            "catalysts": ["Blackwell revenue ramp", "Inference workload growth", "Sovereign AI deals"],
        },
    },
    "META": {
        "view": "POSITIVE", "conviction": 68,
        "thesis_json": {
            "summary": "Ad targeting rebuilt post-ATT; Reels closing TikTok gap.",
            "bull": "AI ad-targeting recovery drives ARPU; Llama moat in open-source AI.",
            "bear": "Reality Labs losses; regulatory risk in EU; teen engagement declining.",
            "catalysts": ["Reels monetisation parity", "AI ad efficiency gains", "WhatsApp commerce"],
        },
    },
    "TSLA": {
        "view": "NEGATIVE", "conviction": 55,
        "thesis_json": {
            "summary": "Auto margins under pressure; autonomy and energy optionality keep floor.",
            "bull": "FSD v13 step-change; energy storage inflection; robotaxi optionality.",
            "bear": "BEV competition intensifying globally; margin compression; governance risk.",
            "catalysts": ["FSD regulatory approval", "Model 2 launch", "Energy storage revenue"],
        },
    },
    "JPM": {
        "view": "POSITIVE", "conviction": 74,
        "thesis_json": {
            "summary": "Best-in-class bank with fortress balance sheet and diversified revenue.",
            "bull": "NII benefits from higher-for-longer rates; investment bank share gains.",
            "bear": "Credit cycle turning; CRE exposure; regulatory capital surcharges.",
            "catalysts": ["NII guidance beat", "Buyback acceleration", "First Republic integration"],
        },
    },
}

# ---------------------------------------------------------------------------
# Demo advisor insights
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Demo screen results — realistic fundamental data for health cards
# (Valuation, Quality, Income, Risk Profile all depend on screen_results)
# ---------------------------------------------------------------------------

_DEMO_SCREEN_DATA: dict[str, dict] = {
    # ROE + ebitda_margin as percentage points (34.0 = 34%), div_yield as fraction, vol_1y as fraction
    # score_* fields: 0-100 scale for factor radar chart (value, growth, quality, momentum, risk)
    # country field: HQ country for geography chart

    # ── Tech-Heavy Growth ──
    "AAPL":  {"sector": "Technology", "industry": "Consumer Electronics",      "country": "United States", "market_cap": 3400e9, "price": 228.0, "pe_fwd": 31.2, "ps_fwd": 8.9,  "ev_ebitda": 25.4, "roe": 147.0, "ebitda_margin": 34.0, "div_yield": 0.005,  "vol_1y": 0.22, "beta": 1.18, "drawdown_1y": -0.14, "rev_cagr_3y": 0.08, "mom_12m": 0.18, "score_value": 42, "score_growth": 55, "score_quality": 88, "score_momentum": 62, "score_risk": 70},
    "MSFT":  {"sector": "Technology", "industry": "Software - Infrastructure", "country": "United States", "market_cap": 3200e9, "price": 430.0, "pe_fwd": 33.5, "ps_fwd": 13.2, "ev_ebitda": 26.1, "roe": 38.0, "ebitda_margin": 52.0, "div_yield": 0.007,  "vol_1y": 0.21, "beta": 0.92, "drawdown_1y": -0.12, "rev_cagr_3y": 0.14, "mom_12m": 0.12, "score_value": 38, "score_growth": 72, "score_quality": 91, "score_momentum": 55, "score_risk": 75},
    "GOOGL": {"sector": "Communication Services", "industry": "Internet Content & Info",   "country": "United States", "market_cap": 2100e9, "price": 172.0, "pe_fwd": 22.8, "ps_fwd": 6.5,  "ev_ebitda": 17.9, "roe": 31.0, "ebitda_margin": 38.0, "div_yield": 0.004,  "vol_1y": 0.25, "beta": 1.08, "drawdown_1y": -0.18, "rev_cagr_3y": 0.12, "mom_12m": 0.22, "score_value": 65, "score_growth": 68, "score_quality": 78, "score_momentum": 68, "score_risk": 65},
    "AMZN":  {"sector": "Consumer Cyclical", "industry": "Internet Retail",           "country": "United States", "market_cap": 2200e9, "price": 192.0, "pe_fwd": 35.1, "ps_fwd": 3.4,  "ev_ebitda": 19.8, "roe": 22.0, "ebitda_margin": 28.0, "div_yield": 0.0,    "vol_1y": 0.27, "beta": 1.15, "drawdown_1y": -0.19, "rev_cagr_3y": 0.11, "mom_12m": 0.15, "score_value": 35, "score_growth": 65, "score_quality": 72, "score_momentum": 58, "score_risk": 60},
    "NVDA":  {"sector": "Technology", "industry": "Semiconductors",            "country": "United States", "market_cap": 2800e9, "price": 118.0, "pe_fwd": 38.5, "ps_fwd": 28.1, "ev_ebitda": 35.2, "roe": 115.0, "ebitda_margin": 65.0, "div_yield": 0.0003, "vol_1y": 0.48, "beta": 1.72, "drawdown_1y": -0.28, "rev_cagr_3y": 0.82, "mom_12m": 0.45, "score_value": 22, "score_growth": 95, "score_quality": 85, "score_momentum": 88, "score_risk": 30},
    "META":  {"sector": "Communication Services", "industry": "Internet Content & Info",   "country": "United States", "market_cap": 1500e9, "price": 590.0, "pe_fwd": 24.6, "ps_fwd": 9.1,  "ev_ebitda": 17.5, "roe": 35.0, "ebitda_margin": 42.0, "div_yield": 0.003,  "vol_1y": 0.30, "beta": 1.22, "drawdown_1y": -0.22, "rev_cagr_3y": 0.15, "mom_12m": 0.35, "score_value": 58, "score_growth": 70, "score_quality": 80, "score_momentum": 75, "score_risk": 55},
    "TSM":   {"sector": "Technology", "industry": "Semiconductors",            "country": "Taiwan",        "market_cap": 900e9,  "price": 178.0, "pe_fwd": 22.5, "ps_fwd": 10.8, "ev_ebitda": 14.2, "roe": 28.0, "ebitda_margin": 55.0, "div_yield": 0.014,  "vol_1y": 0.28, "beta": 1.15, "drawdown_1y": -0.20, "rev_cagr_3y": 0.18, "mom_12m": 0.25, "score_value": 60, "score_growth": 78, "score_quality": 90, "score_momentum": 70, "score_risk": 55},
    "AVGO":  {"sector": "Technology", "industry": "Semiconductors",            "country": "United States", "market_cap": 850e9,  "price": 185.0, "pe_fwd": 28.5, "ps_fwd": 16.2, "ev_ebitda": 22.8, "roe": 45.0, "ebitda_margin": 48.0, "div_yield": 0.012,  "vol_1y": 0.32, "beta": 1.25, "drawdown_1y": -0.18, "rev_cagr_3y": 0.20, "mom_12m": 0.30, "score_value": 45, "score_growth": 72, "score_quality": 82, "score_momentum": 72, "score_risk": 58},

    # ── Diversified Blue-Chip ──
    "JPM":   {"sector": "Financial Services", "industry": "Banks - Diversified",  "country": "United States", "market_cap": 680e9,  "price": 235.0, "pe_fwd": 12.8, "ps_fwd": 3.8,  "ev_ebitda": None,  "roe": 17.0, "ebitda_margin": None,  "div_yield": 0.022,  "vol_1y": 0.20, "beta": 1.05, "drawdown_1y": -0.10, "rev_cagr_3y": 0.09, "mom_12m": 0.28, "score_value": 78, "score_growth": 40, "score_quality": 70, "score_momentum": 72, "score_risk": 75},
    "JNJ":   {"sector": "Healthcare",         "industry": "Drug Manufacturers",   "country": "United States", "market_cap": 380e9,  "price": 155.0, "pe_fwd": 14.8, "ps_fwd": 4.2,  "ev_ebitda": 13.5, "roe": 22.0, "ebitda_margin": 35.0, "div_yield": 0.031,  "vol_1y": 0.15, "beta": 0.55, "drawdown_1y": -0.08, "rev_cagr_3y": 0.03, "mom_12m": -0.05, "score_value": 72, "score_growth": 25, "score_quality": 75, "score_momentum": 30, "score_risk": 85},
    "PG":    {"sector": "Consumer Defensive", "industry": "Household Products",   "country": "United States", "market_cap": 390e9,  "price": 168.0, "pe_fwd": 24.5, "ps_fwd": 4.6,  "ev_ebitda": 19.2, "roe": 30.0, "ebitda_margin": 25.0, "div_yield": 0.024,  "vol_1y": 0.14, "beta": 0.45, "drawdown_1y": -0.06, "rev_cagr_3y": 0.04, "mom_12m": 0.02, "score_value": 55, "score_growth": 28, "score_quality": 82, "score_momentum": 35, "score_risk": 88},
    "XOM":   {"sector": "Energy",             "industry": "Oil & Gas Integrated", "country": "United States", "market_cap": 480e9,  "price": 110.0, "pe_fwd": 13.2, "ps_fwd": 1.4,  "ev_ebitda": 6.8,  "roe": 19.0, "ebitda_margin": 22.0, "div_yield": 0.033,  "vol_1y": 0.22, "beta": 0.85, "drawdown_1y": -0.15, "rev_cagr_3y": 0.05, "mom_12m": 0.08, "score_value": 82, "score_growth": 20, "score_quality": 65, "score_momentum": 45, "score_risk": 70},
    "NEE":   {"sector": "Utilities",          "industry": "Utilities - Regulated","country": "United States", "market_cap": 155e9,  "price": 75.0,  "pe_fwd": 21.5, "ps_fwd": 5.8,  "ev_ebitda": 16.5, "roe": 12.0, "ebitda_margin": 45.0, "div_yield": 0.027,  "vol_1y": 0.18, "beta": 0.65, "drawdown_1y": -0.12, "rev_cagr_3y": 0.10, "mom_12m": 0.15, "score_value": 48, "score_growth": 55, "score_quality": 68, "score_momentum": 52, "score_risk": 78},
    "UNH":   {"sector": "Healthcare",         "industry": "Healthcare Plans",     "country": "United States", "market_cap": 460e9,  "price": 525.0, "pe_fwd": 17.8, "ps_fwd": 1.2,  "ev_ebitda": 14.2, "roe": 25.0, "ebitda_margin": 9.0,  "div_yield": 0.015,  "vol_1y": 0.20, "beta": 0.75, "drawdown_1y": -0.14, "rev_cagr_3y": 0.12, "mom_12m": 0.10, "score_value": 68, "score_growth": 58, "score_quality": 78, "score_momentum": 48, "score_risk": 72},
    "CAT":   {"sector": "Industrials",        "industry": "Farm & Construction",  "country": "United States", "market_cap": 175e9,  "price": 315.0, "pe_fwd": 16.5, "ps_fwd": 2.6,  "ev_ebitda": 12.8, "roe": 52.0, "ebitda_margin": 22.0, "div_yield": 0.017,  "vol_1y": 0.24, "beta": 1.10, "drawdown_1y": -0.16, "rev_cagr_3y": 0.08, "mom_12m": 0.18, "score_value": 62, "score_growth": 42, "score_quality": 72, "score_momentum": 60, "score_risk": 65},
    "V":     {"sector": "Financial Services", "industry": "Credit Services",      "country": "United States", "market_cap": 580e9,  "price": 280.0, "pe_fwd": 26.5, "ps_fwd": 16.8, "ev_ebitda": 22.5, "roe": 48.0, "ebitda_margin": 68.0, "div_yield": 0.008,  "vol_1y": 0.17, "beta": 0.95, "drawdown_1y": -0.10, "rev_cagr_3y": 0.11, "mom_12m": 0.12, "score_value": 45, "score_growth": 55, "score_quality": 92, "score_momentum": 50, "score_risk": 80},
    "HD":    {"sector": "Consumer Cyclical",  "industry": "Home Improvement",     "country": "United States", "market_cap": 360e9,  "price": 360.0, "pe_fwd": 22.8, "ps_fwd": 2.3,  "ev_ebitda": 17.5, "roe": None, "ebitda_margin": 16.0, "div_yield": 0.025,  "vol_1y": 0.20, "beta": 1.02, "drawdown_1y": -0.14, "rev_cagr_3y": 0.04, "mom_12m": 0.05, "score_value": 52, "score_growth": 30, "score_quality": 65, "score_momentum": 38, "score_risk": 72},

    # ── Sketchy Picks ──
    "GME":   {"sector": "Consumer Cyclical",  "industry": "Specialty Retail",     "country": "United States", "market_cap": 12e9,   "price": 28.0,  "pe_fwd": None, "ps_fwd": 2.1,  "ev_ebitda": None,  "roe": -5.0, "ebitda_margin": -2.0, "div_yield": 0.0,    "vol_1y": 0.65, "beta": 1.85, "drawdown_1y": -0.45, "rev_cagr_3y": -0.08, "mom_12m": 0.55, "score_value": 15, "score_growth": 10, "score_quality": 12, "score_momentum": 78, "score_risk": 10},
    "AMC":   {"sector": "Communication Services","industry": "Entertainment",     "country": "United States", "market_cap": 5e9,    "price": 9.0,   "pe_fwd": None, "ps_fwd": 1.1,  "ev_ebitda": None,  "roe": -80.0,"ebitda_margin": 8.0,  "div_yield": 0.0,    "vol_1y": 0.72, "beta": 2.10, "drawdown_1y": -0.55, "rev_cagr_3y": 0.15, "mom_12m": -0.20, "score_value": 8,  "score_growth": 15, "score_quality": 8,  "score_momentum": 25, "score_risk": 5},
    "RIVN":  {"sector": "Consumer Cyclical",  "industry": "Auto Manufacturers",   "country": "United States", "market_cap": 15e9,   "price": 16.0,  "pe_fwd": None, "ps_fwd": 3.2,  "ev_ebitda": None,  "roe": -55.0,"ebitda_margin": -45.0,"div_yield": 0.0,    "vol_1y": 0.60, "beta": 1.95, "drawdown_1y": -0.50, "rev_cagr_3y": 1.20, "mom_12m": -0.15, "score_value": 5,  "score_growth": 45, "score_quality": 5,  "score_momentum": 22, "score_risk": 8},
    "LCID":  {"sector": "Consumer Cyclical",  "industry": "Auto Manufacturers",   "country": "United States", "market_cap": 8e9,    "price": 3.80,  "pe_fwd": None, "ps_fwd": 10.5, "ev_ebitda": None,  "roe": -60.0,"ebitda_margin": -100.0,"div_yield": 0.0,   "vol_1y": 0.58, "beta": 1.80, "drawdown_1y": -0.48, "rev_cagr_3y": 2.50, "mom_12m": -0.30, "score_value": 3,  "score_growth": 35, "score_quality": 3,  "score_momentum": 15, "score_risk": 5},
    "PLTR":  {"sector": "Technology",         "industry": "Software - Infrastructure","country": "United States","market_cap": 55e9, "price": 24.0,  "pe_fwd": 65.0, "ps_fwd": 22.5, "ev_ebitda": 55.0, "roe": 8.0,  "ebitda_margin": 22.0, "div_yield": 0.0,    "vol_1y": 0.52, "beta": 1.65, "drawdown_1y": -0.35, "rev_cagr_3y": 0.22, "mom_12m": 0.85, "score_value": 12, "score_growth": 68, "score_quality": 35, "score_momentum": 90, "score_risk": 15},
    "SOFI":  {"sector": "Financial Services", "industry": "Credit Services",      "country": "United States", "market_cap": 10e9,   "price": 10.0,  "pe_fwd": 45.0, "ps_fwd": 4.5,  "ev_ebitda": None,  "roe": 4.0,  "ebitda_margin": 12.0, "div_yield": 0.0,    "vol_1y": 0.55, "beta": 1.70, "drawdown_1y": -0.40, "rev_cagr_3y": 0.35, "mom_12m": 0.40, "score_value": 18, "score_growth": 62, "score_quality": 22, "score_momentum": 75, "score_risk": 12},
    "MARA":  {"sector": "Financial Services", "industry": "Capital Markets",      "country": "United States", "market_cap": 6e9,    "price": 19.0,  "pe_fwd": None, "ps_fwd": 8.5,  "ev_ebitda": None,  "roe": 5.0,  "ebitda_margin": 30.0, "div_yield": 0.0,    "vol_1y": 0.85, "beta": 2.80, "drawdown_1y": -0.60, "rev_cagr_3y": 0.45, "mom_12m": 0.65, "score_value": 8,  "score_growth": 55, "score_quality": 15, "score_momentum": 82, "score_risk": 5},
    "SMCI":  {"sector": "Technology",         "industry": "Computer Hardware",     "country": "United States", "market_cap": 25e9,   "price": 48.0,  "pe_fwd": 12.5, "ps_fwd": 1.5,  "ev_ebitda": 10.2, "roe": 25.0, "ebitda_margin": 10.0, "div_yield": 0.0,    "vol_1y": 0.90, "beta": 2.20, "drawdown_1y": -0.65, "rev_cagr_3y": 0.80, "mom_12m": -0.40, "score_value": 55, "score_growth": 85, "score_quality": 28, "score_momentum": 18, "score_risk": 8},

    # ── ETF + Stock Mix ──
    "VOO":   {"sector": "Broad Market",  "industry": "Equity ETF",  "country": "United States", "market_cap": None, "price": 490.0, "pe_fwd": 21.5, "ps_fwd": 2.8, "ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.013, "vol_1y": 0.16, "beta": 1.00, "drawdown_1y": -0.10, "rev_cagr_3y": None, "mom_12m": 0.22, "expense_ratio": 0.03, "asset_class": "equity", "score_value": 50, "score_growth": 50, "score_quality": 50, "score_momentum": 55, "score_risk": 65},
    "QQQ":   {"sector": "Technology",   "industry": "Equity ETF",  "country": "United States", "market_cap": None, "price": 460.0, "pe_fwd": 28.5, "ps_fwd": 5.8, "ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.006, "vol_1y": 0.20, "beta": 1.15, "drawdown_1y": -0.14, "rev_cagr_3y": None, "mom_12m": 0.28, "expense_ratio": 0.20, "asset_class": "equity", "score_value": 35, "score_growth": 72, "score_quality": 60, "score_momentum": 68, "score_risk": 55},
    "VTI":   {"sector": "Broad Market",  "industry": "Equity ETF",  "country": "United States", "market_cap": None, "price": 265.0, "pe_fwd": 21.0, "ps_fwd": 2.6, "ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.013, "vol_1y": 0.16, "beta": 1.00, "drawdown_1y": -0.10, "rev_cagr_3y": None, "mom_12m": 0.20, "expense_ratio": 0.03, "asset_class": "equity", "score_value": 50, "score_growth": 50, "score_quality": 50, "score_momentum": 52, "score_risk": 65},
    "COST":  {"sector": "Consumer Defensive", "industry": "Discount Stores",      "country": "United States", "market_cap": 370e9,  "price": 760.0, "pe_fwd": 48.5, "ps_fwd": 1.5,  "ev_ebitda": 32.5, "roe": 28.0, "ebitda_margin": 4.0,  "div_yield": 0.006,  "vol_1y": 0.18, "beta": 0.78, "drawdown_1y": -0.12, "rev_cagr_3y": 0.10, "mom_12m": 0.15, "score_value": 22, "score_growth": 55, "score_quality": 85, "score_momentum": 55, "score_risk": 75},
    "LLY":   {"sector": "Healthcare",         "industry": "Drug Manufacturers",   "country": "United States", "market_cap": 750e9,  "price": 790.0, "pe_fwd": 55.0, "ps_fwd": 18.5, "ev_ebitda": 42.0, "roe": 65.0, "ebitda_margin": 38.0, "div_yield": 0.007,  "vol_1y": 0.28, "beta": 0.85, "drawdown_1y": -0.18, "rev_cagr_3y": 0.15, "mom_12m": 0.45, "score_value": 15, "score_growth": 85, "score_quality": 78, "score_momentum": 82, "score_risk": 55},
    "BRK-B": {"sector": "Financial Services", "industry": "Insurance - Diversified","country": "United States","market_cap": 880e9, "price": 415.0, "pe_fwd": 22.0, "ps_fwd": 2.5,  "ev_ebitda": 12.0, "roe": 15.0, "ebitda_margin": 25.0, "div_yield": 0.0,    "vol_1y": 0.15, "beta": 0.55, "drawdown_1y": -0.08, "rev_cagr_3y": 0.08, "mom_12m": 0.25, "score_value": 68, "score_growth": 35, "score_quality": 72, "score_momentum": 65, "score_risk": 82},
    "SCHD":  {"sector": "Dividend Value","industry": "Equity ETF",  "country": "United States", "market_cap": None, "price": 80.0,  "pe_fwd": 15.5, "ps_fwd": 1.8, "ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.035, "vol_1y": 0.14, "beta": 0.82, "drawdown_1y": -0.08, "rev_cagr_3y": None, "mom_12m": 0.10, "expense_ratio": 0.06, "asset_class": "equity", "score_value": 72, "score_growth": 30, "score_quality": 68, "score_momentum": 40, "score_risk": 78},
    "GLD":   {"sector": "ETF",    "industry": "Commodity ETF","country": "United States", "market_cap": None, "price": 220.0, "pe_fwd": None, "ps_fwd": None,"ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.0,    "vol_1y": 0.12, "beta": 0.05, "drawdown_1y": -0.05, "rev_cagr_3y": None, "mom_12m": 0.18, "expense_ratio": 0.40, "asset_class": "alternative", "score_value": None, "score_growth": None, "score_quality": None, "score_momentum": 55, "score_risk": 90},

    # ── Legacy (kept for backward compat with old demo sessions) ──
    "TSLA":  {"sector": "Consumer Cyclical", "industry": "Auto Manufacturers",  "country": "United States", "market_cap": 800e9,  "price": 252.0, "pe_fwd": 95.0, "ps_fwd": 8.2,  "ev_ebitda": 55.3, "roe": 20.0, "ebitda_margin": 17.0, "div_yield": 0.0,    "vol_1y": 0.55, "beta": 2.05, "drawdown_1y": -0.35, "rev_cagr_3y": 0.25, "mom_12m": 0.42, "score_value": 10, "score_growth": 60, "score_quality": 35, "score_momentum": 82, "score_risk": 20},
}

# ---------------------------------------------------------------------------
# Demo advisor insights
# ---------------------------------------------------------------------------

_DEMO_INSIGHTS: list[dict] = [
    {
        "type": "portfolio_pulse",
        "headline": "Welcome to Dawo! This is a sample portfolio.",
        "detail": (
            "You're exploring Dawo with a tech-heavy demo portfolio. "
            "Browse your holdings, ask the Analyst questions, and see how AI-powered "
            "portfolio intelligence works. Sign up to import your real portfolio."
        ),
        "urgency": "normal",
    },
    {
        "type": "concentration_warning",
        "headline": "AI infrastructure is the dominant portfolio bet",
        "detail": (
            "The sample book holds nine names, but the real exposure is narrower: "
            "semis, hyperscaler capex, cloud software, digital advertising, and one "
            "marketplace name. A reset in AI spending would hit several rows at once."
        ),
        "urgency": "high",
    },
    {
        "type": "forensic_flag",
        "headline": "Quality checks are concentrated in the same theme",
        "detail": (
            "The demo does not hold TSLA. The quality question is whether the AI "
            "leaders' cash conversion and margin bridges still support the priced "
            "growth bars, especially around NVDA, AVGO, MSFT, and TSM."
        ),
        "urgency": "high",
    },
    {
        "type": "thesis_updated",
        "headline": "NVDA thesis updated — Neutral at 58% conviction",
        "detail": (
            "NVIDIA's Blackwell ramp is progressing but valuation prices in "
            "near-perfection. Current P/E of 55x leaves little margin of safety. "
            "Watching inference workload growth as the next catalyst."
        ),
        "urgency": "normal",
    },
]

_DEMO_CONVICTIONS: list[dict] = [
    {
        "symbol": "META", "stance_action": "hold", "conviction": 68,
        "reason": "Hold as long as AI-driven ad efficiency keeps revenue growth and margins near the priced bar; watch capex and Reality Labs drag.",
        "revisit_condition": "Revisit when ad growth or capex commentary lands materially away from the price-needed bar.",
    },
    {
        "symbol": "MSFT", "stance_action": "hold", "conviction": 72,
        "reason": "Hold because Azure, Microsoft 365 commercial cloud, and Copilot monetization are the drivers that can justify the premium if margins hold.",
        "revisit_condition": "Revisit at the next Azure and Microsoft 365 commercial cloud prints against the price-needed bars.",
    },
    {
        "symbol": "AAPL", "stance_action": "hold", "conviction": 60,
        "reason": "Hold while services mix and buybacks offset slower hardware growth; the iPhone revenue bar is the watch item, not the whole thesis.",
        "revisit_condition": "Revisit when the next iPhone and services prints show whether growth is clearing the price-needed bar.",
    },
    {
        "symbol": "TSM", "stance_action": "hold", "conviction": 64,
        "reason": "Hold because leading-edge foundry demand remains tied to AI compute scarcity, but the ADR read needs local filings and capacity prints mapped cleanly.",
        "revisit_condition": "Revisit when leading-edge revenue, utilization, or gross margin prints update the bar.",
    },
    {
        "symbol": "UBER", "stance_action": "hold", "conviction": 58,
        "reason": "Hold while trips, gross bookings, and take-rate evidence support the operating leverage story; the debate is growth durability versus margin expansion.",
        "revisit_condition": "Revisit when trips or gross bookings print against the priced growth bar.",
    },
    {
        "symbol": "GOOGL", "stance_action": "hold", "conviction": 65,
        "reason": "Hold because search, YouTube, and Cloud cash generation can fund AI investment; watch whether AI overviews support or dilute monetization.",
        "revisit_condition": "Revisit at the next Search, YouTube, and Cloud growth prints.",
    },
    {
        "symbol": "AMZN", "stance_action": "hold", "conviction": 63,
        "reason": "Hold while AWS growth, retail margin expansion, and advertising keep the model above the market-implied path.",
        "revisit_condition": "Revisit when AWS growth and North America operating margin print.",
    },
    {
        "symbol": "NVDA", "stance_action": "hold", "conviction": 58,
        "reason": "Hold only if data-center revenue and gross margin stay close to the price-needed bar; this is the sample book's cleanest debate.",
        "revisit_condition": "Revisit at the next data-center revenue and gross-margin prints against the price-needed bars.",
    },
    {
        "symbol": "AVGO", "stance_action": "hold", "conviction": 61,
        "reason": "Hold while custom silicon demand and VMware margin expansion support the priced path; customer concentration is the key contrary evidence.",
        "revisit_condition": "Revisit when custom AI semiconductor revenue or VMware margin commentary updates.",
    },
]


# ---------------------------------------------------------------------------
# Demo analyst research data — pre-populated so deep research works instantly
# ---------------------------------------------------------------------------
_DEMO_RESEARCH: dict[str, dict] = {
    "AAPL": {
        "view": "BUY", "conviction": 72, "sector": "Technology",
        "thesis": "Apple's Services revenue growth and installed base expansion support a quality compounder thesis. iPhone upgrade cycles remain steady while the $100B+ Services segment offers 70%+ margins. Valuation is fair relative to earnings stability and capital return program.",
        "why_now": "Services revenue inflection with Apple Intelligence driving ecosystem stickiness and potential new revenue streams.",
        "risks": "Consumer spending slowdown, China regulatory risk, and hardware commoditization could pressure margins.",
        "probability_bull": 0.62, "primary_risk": "iPhone unit decline in China eroding Services flywheel",
        "target_range": {"target_low": 175, "target_base": 210, "target_high": 245},
        "signals": {"balance_sheet": "Strong", "revenue_trend": "Growing", "profitability_fcf": "Healthy", "guidance": "Raised"},
        "checklist": {
            "bull_cases": [
                {"title": "Services margin expansion", "body": "Services mix shift to 30%+ of revenue at 70% gross margin structurally lifts blended profitability."},
                {"title": "Apple Intelligence monetization", "body": "On-device AI features drive upgrade cycles and potential subscription revenue from premium AI capabilities."},
                {"title": "Capital return fortress", "body": "$100B+ annual buybacks and dividends provide downside support with 4-5% annual share count reduction."},
            ],
            "bear_cases": [
                {"title": "China market share loss", "body": "Huawei and local competitors gaining share in China could reduce iPhone volumes 15-20% in the region."},
                {"title": "Regulatory antitrust pressure", "body": "EU DMA and US antitrust actions could force App Store fee reductions, impacting $20B+ in high-margin revenue."},
            ],
            "scenarios": {
                "bear": {"price": 175, "return_pct": -8.5, "weight": 0.20, "trigger": "If China iPhone sales decline >15% YoY for two consecutive quarters"},
                "base": {"price": 210, "return_pct": 10.0, "weight": 0.55, "trigger": "Current trajectory with Services growing 12-15% and steady iPhone replacement cycles"},
                "bull": {"price": 245, "return_pct": 28.0, "weight": 0.25, "trigger": "If Apple Intelligence drives accelerated upgrade cycle and new subscription tier"},
            },
            "scenario_triggers": {"bear": "China downturn + regulatory fees", "base": "Steady Services growth", "bull": "AI-driven upgrade super cycle"},
            "adversarial_debate_used": True,
        },
    },
    "MSFT": {
        "view": "BUY", "conviction": 78, "sector": "Technology",
        "thesis": "Microsoft's Azure cloud + Copilot AI integration creates the strongest enterprise AI monetization path. Azure is growing 30%+ with AI services as the incremental driver. Office 365 Copilot adds $30/user/month pricing power across 400M+ seats.",
        "why_now": "Azure AI capacity buildout inflecting to revenue with enterprise Copilot adoption accelerating beyond early adopters.",
        "risks": "Cloud spending rationalization, Copilot adoption slower than expected, competition from AWS and Google Cloud.",
        "probability_bull": 0.65, "primary_risk": "Enterprise AI spend rationalizing before Copilot ROI is proven",
        "target_range": {"target_low": 380, "target_base": 440, "target_high": 510},
        "signals": {"balance_sheet": "Strong", "revenue_trend": "Growing", "profitability_fcf": "Healthy", "guidance": "Raised"},
        "checklist": {
            "bull_cases": [
                {"title": "Azure AI revenue acceleration", "body": "Azure AI services contributing 8+ pts of growth, with enterprise Copilot deals driving seat expansion and pricing power."},
                {"title": "Copilot monetization flywheel", "body": "Office 365 Copilot at $30/user/month across 400M seats represents a $144B TAM with <5% penetration today."},
                {"title": "Margin expansion from AI mix", "body": "Higher-margin AI services and Copilot subscriptions structurally improve operating margins toward 50%+."},
            ],
            "bear_cases": [
                {"title": "Capex overshoot risk", "body": "AI infrastructure spending of $50B+ annually could pressure FCF if Copilot adoption disappoints."},
                {"title": "Enterprise spending fatigue", "body": "CIOs rationalizing cloud budgets could slow Azure growth to 20% range, compressing multiples."},
            ],
            "scenarios": {
                "bear": {"price": 380, "return_pct": -5.0, "weight": 0.18, "trigger": "If Azure growth decelerates to <25% for two quarters"},
                "base": {"price": 440, "return_pct": 10.0, "weight": 0.52, "trigger": "Azure maintains 28-32% growth with gradual Copilot penetration"},
                "bull": {"price": 510, "return_pct": 27.5, "weight": 0.30, "trigger": "If Copilot reaches 20%+ penetration driving 35%+ Azure growth"},
            },
            "adversarial_debate_used": True,
        },
    },
    "COST": {
        "view": "HOLD", "conviction": 55, "sector": "Consumer Defensive",
        "thesis": "Costco's membership model and operational efficiency are best-in-class, but premium valuation at 48x forward P/E limits upside. Membership fee increases and e-commerce growth provide steady compounding, but the stock prices in near-perfection.",
        "why_now": "Recent membership fee increase provides earnings tailwind, but stock is near all-time highs.",
        "risks": "Valuation compression if consumer spending weakens or membership growth plateaus.",
        "probability_bull": 0.45, "primary_risk": "Multiple compression from 48x to sector-average 25x in a consumer downturn",
        "target_range": {"target_low": 640, "target_base": 760, "target_high": 870},
        "signals": {"balance_sheet": "Strong", "revenue_trend": "Stable", "profitability_fcf": "Healthy", "guidance": "Steady"},
        "checklist": {
            "bull_cases": [
                {"title": "Membership pricing power", "body": "95%+ renewal rates support fee increases every 5-6 years, directly flowing to earnings with minimal churn risk."},
                {"title": "E-commerce growth runway", "body": "Online sales growing 20%+ off a small base provide a long runway for digital expansion and delivery monetization."},
            ],
            "bear_cases": [
                {"title": "Premium valuation risk", "body": "At 48x forward P/E vs sector median 22x, any earnings miss could trigger 30%+ multiple compression."},
                {"title": "Consumer spending headwinds", "body": "Macro slowdown could reduce same-store sales growth from 5% to 1-2%, insufficient to justify premium multiple."},
            ],
            "scenarios": {
                "bear": {"price": 640, "return_pct": -15.8, "weight": 0.30, "trigger": "If same-store sales growth falls below 2% for two consecutive quarters"},
                "base": {"price": 760, "return_pct": 0.0, "weight": 0.50, "trigger": "Steady 4-5% same-store sales growth with membership fee tailwind"},
                "bull": {"price": 870, "return_pct": 14.5, "weight": 0.20, "trigger": "If e-commerce reaches 15% of sales and membership reaches 140M households"},
            },
            "adversarial_debate_used": True,
        },
    },
    "LLY": {
        "view": "BUY", "conviction": 70, "sector": "Healthcare",
        "thesis": "Eli Lilly's GLP-1 franchise (Mounjaro/Zepbound) is a generational revenue opportunity with a $100B+ TAM in obesity and diabetes. Supply constraints are the main near-term bottleneck, not demand. Pipeline depth in Alzheimer's (donanemab) adds optionality.",
        "why_now": "GLP-1 supply capacity coming online in 2025-26 unlocking pent-up demand that has been constrained for 18+ months.",
        "risks": "GLP-1 competition from Novo Nordisk and oral alternatives could commoditize pricing.",
        "probability_bull": 0.58, "primary_risk": "GLP-1 pricing pressure from competitive entries and PBM negotiations",
        "target_range": {"target_low": 650, "target_base": 790, "target_high": 950},
        "signals": {"balance_sheet": "Healthy", "revenue_trend": "Expanding", "profitability_fcf": "Growing", "guidance": "Raised"},
        "checklist": {
            "bull_cases": [
                {"title": "GLP-1 obesity market expansion", "body": "Zepbound addressing the $100B+ obesity TAM with superior weight loss data. Supply expansion unlocks massive pent-up demand."},
                {"title": "Pipeline optionality", "body": "Donanemab in Alzheimer's and orforglipron (oral GLP-1) provide multi-billion dollar revenue optionality beyond current franchise."},
            ],
            "bear_cases": [
                {"title": "Competition intensifying", "body": "Novo Nordisk's semaglutide and emerging oral GLP-1s could erode Lilly's pricing power and market share."},
                {"title": "Extreme valuation", "body": "At 55x forward P/E, the stock prices in near-perfect execution with no room for clinical or commercial disappointment."},
            ],
            "scenarios": {
                "bear": {"price": 650, "return_pct": -17.7, "weight": 0.22, "trigger": "If GLP-1 pricing declines >15% due to competitive pressure or PBM rebates"},
                "base": {"price": 790, "return_pct": 0.0, "weight": 0.48, "trigger": "Mounjaro/Zepbound on track for $25B+ combined revenue by 2027"},
                "bull": {"price": 950, "return_pct": 20.3, "weight": 0.30, "trigger": "If oral GLP-1 approval adds $10B+ revenue potential and supply fully meets demand"},
            },
            "adversarial_debate_used": True,
        },
    },
    "BRK-B": {
        "view": "BUY", "conviction": 68, "sector": "Financial Services",
        "thesis": "Berkshire Hathaway's $200B+ cash pile, diversified earnings streams, and operational excellence make it the ultimate defensive compounder. Trading below intrinsic value with significant optionality from capital deployment in a downturn.",
        "why_now": "Record cash reserves position Berkshire to deploy capital aggressively in any market dislocation.",
        "risks": "Succession uncertainty post-Buffett and suboptimal capital allocation from massive cash position.",
        "probability_bull": 0.55, "primary_risk": "Capital deployment challenges — difficulty finding large enough acquisitions at reasonable valuations",
        "target_range": {"target_low": 365, "target_base": 415, "target_high": 480},
        "signals": {"balance_sheet": "Strong", "revenue_trend": "Stable", "profitability_fcf": "Healthy", "guidance": "Steady"},
        "checklist": {
            "bull_cases": [
                {"title": "Fortress balance sheet", "body": "Record $200B+ cash pile provides unmatched dry powder for acquisitions during market dislocations."},
                {"title": "Diversified earnings resilience", "body": "GEICO, BNSF, and energy subsidiaries provide recession-resistant cash flows supporting 8-10% annual book value growth."},
            ],
            "bear_cases": [
                {"title": "Succession overhang", "body": "Post-Buffett transition introduces execution risk as investment philosophy and culture may evolve under new leadership."},
                {"title": "Cash drag on returns", "body": "Massive T-bill holdings earning 5% when equity returns exceed 10% creates significant opportunity cost."},
            ],
            "scenarios": {
                "bear": {"price": 365, "return_pct": -12.0, "weight": 0.22, "trigger": "If insurance losses spike and investment returns underperform book value growth"},
                "base": {"price": 415, "return_pct": 0.0, "weight": 0.53, "trigger": "Steady 8-10% book value growth with modest buybacks and selective acquisitions"},
                "bull": {"price": 480, "return_pct": 15.7, "weight": 0.25, "trigger": "If a major acquisition deploys $50B+ at attractive returns during market stress"},
            },
            "adversarial_debate_used": True,
        },
    },
    "NVDA": {
        "view": "HOLD", "conviction": 58, "sector": "Technology",
        "thesis": "NVIDIA dominates AI training with 80%+ GPU market share but trades at an extreme premium. Blackwell architecture ramp is strong, but sustainability of hyperscaler capex at current levels is the key debate. Quality is undeniable but priced for perfection.",
        "why_now": "Blackwell production ramp beginning but customer concentration risk with top 4 cloud providers representing 50%+ of revenue.",
        "risks": "Customer concentration, custom ASIC competition from Google TPU and Amazon Trainium, and capex cycle normalization.",
        "probability_bull": 0.50, "primary_risk": "Hyperscaler capex cycle normalizing 30-40% below peak, compressing GPU revenue growth",
        "target_range": {"target_low": 90, "target_base": 125, "target_high": 165},
        "signals": {"balance_sheet": "Strong", "revenue_trend": "Expanding", "profitability_fcf": "Healthy", "guidance": "Raised"},
        "checklist": {
            "bull_cases": [
                {"title": "AI infrastructure supercycle", "body": "Enterprise AI adoption still early innings with training + inference demand growing faster than supply for 2+ more years."},
                {"title": "Software and licensing moat", "body": "CUDA ecosystem lock-in and networking (InfiniBand/NVLink) create switching costs that custom ASICs can't easily replicate."},
            ],
            "bear_cases": [
                {"title": "Customer ASIC competition", "body": "Google TPU, Amazon Trainium, and Microsoft Maia custom chips could capture 20-30% of inference workloads within 3 years."},
                {"title": "Capex cycle risk", "body": "If hyperscalers slow AI infrastructure spending from 50%+ growth to 15-20%, NVIDIA revenue could decline sequentially."},
            ],
            "scenarios": {
                "bear": {"price": 90, "return_pct": -25.0, "weight": 0.25, "trigger": "If hyperscaler capex growth falls below 20% YoY and custom ASIC share exceeds 20%"},
                "base": {"price": 125, "return_pct": 4.0, "weight": 0.50, "trigger": "Data center revenue grows 40%+ but decelerating, with gradual custom ASIC share gains"},
                "bull": {"price": 165, "return_pct": 37.5, "weight": 0.25, "trigger": "If inference demand creates sustained 60%+ data center growth through 2027"},
            },
            "adversarial_debate_used": True,
        },
    },
    "GOOGL": {
        "view": "BUY", "conviction": 70, "sector": "Communication Services",
        "thesis": "Google's search dominance with AI integration, YouTube's $40B+ ad revenue, and Cloud at 30%+ growth create a diversified growth engine. Trading at a discount to mega-cap peers despite AI Overviews actually increasing engagement and monetization.",
        "why_now": "AI Overviews rollout showing increased search engagement, disproving the narrative that AI search disrupts Google's moat.",
        "risks": "DOJ antitrust ruling could force distribution changes for Chrome and Android, costing billions in traffic acquisition savings.",
        "probability_bull": 0.60, "primary_risk": "DOJ antitrust remedies forcing unbundling of search defaults from Chrome/Android",
        "target_range": {"target_low": 145, "target_base": 175, "target_high": 205},
        "signals": {"balance_sheet": "Strong", "revenue_trend": "Growing", "profitability_fcf": "Healthy", "guidance": "Steady"},
        "checklist": {
            "bull_cases": [
                {"title": "AI search monetization", "body": "AI Overviews increase time on search and ad click-through rates, expanding search revenue by 10-15% incremental growth."},
                {"title": "Cloud inflection to profitability", "body": "Google Cloud at $40B+ run-rate and reaching operating profitability, with Vertex AI as differentiation."},
            ],
            "bear_cases": [
                {"title": "Antitrust overhang", "body": "DOJ remedies could force Chrome unbundling and default search renegotiation, costing $15-20B in traffic acquisition savings."},
                {"title": "AI capex escalation", "body": "AI infrastructure spending of $50B+ annually could pressure margins if monetization lags investment."},
            ],
            "scenarios": {
                "bear": {"price": 145, "return_pct": -10.0, "weight": 0.22, "trigger": "If antitrust remedies force Chrome divestiture and search defaults renegotiation"},
                "base": {"price": 175, "return_pct": 8.6, "weight": 0.53, "trigger": "Search + YouTube revenue grows 10-12% with Cloud reaching sustained profitability"},
                "bull": {"price": 205, "return_pct": 27.3, "weight": 0.25, "trigger": "If AI Overviews accelerate search growth to 15%+ and Cloud margins expand to 15%+"},
            },
            "adversarial_debate_used": True,
        },
    },
    "META": {
        "view": "BUY", "conviction": 68, "sector": "Communication Services",
        "thesis": "Meta's Reels monetization, AI-driven engagement improvements, and WhatsApp business platform create a multi-year growth runway. Cost discipline under the 'Year of Efficiency' framework structurally improved margins. Reality Labs losses are contained relative to core profitability.",
        "why_now": "Reels monetization reaching parity with Feed, and AI recommendation engine driving 20%+ engagement increases.",
        "risks": "Reality Labs cash burn and regulatory pressure on data collection practices.",
        "probability_bull": 0.60, "primary_risk": "EU data regulation forcing opt-in consent model, reducing targeted ad effectiveness 20-30%",
        "target_range": {"target_low": 450, "target_base": 550, "target_high": 650},
        "signals": {"balance_sheet": "Strong", "revenue_trend": "Growing", "profitability_fcf": "Healthy", "guidance": "Raised"},
        "checklist": {
            "bull_cases": [
                {"title": "AI-driven engagement gains", "body": "AI recommendation engine driving 20%+ time-on-platform increases, directly translating to ad inventory and pricing power."},
                {"title": "WhatsApp monetization begins", "body": "WhatsApp Business Platform and Click-to-WhatsApp ads creating a new $5B+ revenue stream from 2B+ users."},
            ],
            "bear_cases": [
                {"title": "Reality Labs cash burn", "body": "$15B+ annual losses in Reality Labs with uncertain payoff timeline could weigh on free cash flow growth."},
                {"title": "Data privacy regulation", "body": "EU and potential US privacy laws could require opt-in data collection, reducing targeted ad effectiveness and revenue per user."},
            ],
            "scenarios": {
                "bear": {"price": 450, "return_pct": -12.0, "weight": 0.20, "trigger": "If ad revenue growth slows to <8% and Reality Labs losses exceed $18B annually"},
                "base": {"price": 550, "return_pct": 7.8, "weight": 0.52, "trigger": "Ad revenue grows 12-15% with Reels reaching full monetization parity"},
                "bull": {"price": 650, "return_pct": 27.5, "weight": 0.28, "trigger": "If WhatsApp Business reaches $10B+ revenue and AI drives 18%+ overall growth"},
            },
            "adversarial_debate_used": True,
        },
    },
    "AMZN": {
        "view": "BUY", "conviction": 72, "sector": "Consumer Cyclical",
        "thesis": "Amazon's AWS reacceleration and retail margin expansion create a dual-engine growth story. AWS at $100B+ run-rate with AI services as the growth driver. Retail operating margins expanding from 2% to 5%+ as logistics network matures and ad revenue scales.",
        "why_now": "AWS growth reaccelerating to 17%+ as enterprise cloud migration resumes and AI workload demand surges.",
        "risks": "FTC antitrust actions and margin pressure from logistics investment cycles.",
        "probability_bull": 0.62, "primary_risk": "AWS growth slowing to 12-15% if enterprise AI workloads shift to specialized providers",
        "target_range": {"target_low": 165, "target_base": 200, "target_high": 240},
        "signals": {"balance_sheet": "Healthy", "revenue_trend": "Growing", "profitability_fcf": "Improving", "guidance": "Steady"},
        "checklist": {
            "bull_cases": [
                {"title": "AWS AI workload growth", "body": "Bedrock and custom Trainium chips position AWS to capture AI inference workloads, adding 5+ pts to cloud growth."},
                {"title": "Retail margin expansion", "body": "Regional fulfillment optimization and $50B+ ad business drive retail operating margins from 2% toward 5%+."},
            ],
            "bear_cases": [
                {"title": "Cloud competition intensifying", "body": "Azure and GCP gaining share in AI workloads could limit AWS growth to high-teens versus consensus 20%+."},
                {"title": "Regulatory overhang", "body": "FTC actions on marketplace practices and potential AWS bundling restrictions could add compliance costs."},
            ],
            "scenarios": {
                "bear": {"price": 165, "return_pct": -10.0, "weight": 0.20, "trigger": "If AWS growth falls below 15% and retail margins stagnate at 2-3%"},
                "base": {"price": 200, "return_pct": 9.3, "weight": 0.52, "trigger": "AWS grows 18-22% with retail margins expanding to 4-5% over 2 years"},
                "bull": {"price": 240, "return_pct": 31.1, "weight": 0.28, "trigger": "If AWS AI services accelerate growth to 25%+ and retail margins reach 6%"},
            },
            "adversarial_debate_used": True,
        },
    },
    "TSM": {
        "view": "BUY", "conviction": 65, "sector": "Technology",
        "thesis": "TSMC's monopoly on leading-edge chip fabrication (3nm/2nm) makes it the irreplaceable backbone of the AI revolution. Every major AI chip (NVIDIA, Apple, AMD, Qualcomm) depends on TSMC. Pricing power is increasing as advanced node demand outstrips capacity.",
        "why_now": "AI chip demand creating multi-year capacity bookings at premium pricing for 3nm and upcoming 2nm nodes.",
        "risks": "Taiwan geopolitical risk and concentration of advanced fabs in a single geography.",
        "probability_bull": 0.55, "primary_risk": "Taiwan Strait tensions escalating to trade restrictions or supply disruption",
        "target_range": {"target_low": 140, "target_base": 175, "target_high": 210},
        "signals": {"balance_sheet": "Strong", "revenue_trend": "Expanding", "profitability_fcf": "Healthy", "guidance": "Raised"},
        "checklist": {
            "bull_cases": [
                {"title": "AI chip demand supercycle", "body": "Leading-edge node demand from AI accelerators creating multi-year revenue visibility with 20%+ pricing premium."},
                {"title": "Irreplaceable monopoly position", "body": "No viable alternative for 3nm/2nm fabrication, giving TSMC absolute pricing power for advanced nodes."},
            ],
            "bear_cases": [
                {"title": "Geopolitical risk premium", "body": "Taiwan Strait tensions create existential risk that justifies a structural valuation discount vs Western peers."},
                {"title": "US/Japan fab dilution", "body": "Arizona and Kumamoto fab investments are capital-intensive with lower margins than Taiwan operations."},
            ],
            "scenarios": {
                "bear": {"price": 140, "return_pct": -15.0, "weight": 0.25, "trigger": "If geopolitical tensions escalate or AI chip demand normalizes below expectations"},
                "base": {"price": 175, "return_pct": 6.1, "weight": 0.50, "trigger": "Revenue grows 20-25% driven by 3nm ramp and steady AI chip demand"},
                "bull": {"price": 210, "return_pct": 27.3, "weight": 0.25, "trigger": "If 2nm node pricing exceeds expectations and fab utilization stays above 90%"},
            },
            "adversarial_debate_used": True,
        },
    },
    "AVGO": {
        "view": "BUY", "conviction": 70, "sector": "Technology",
        "thesis": "Broadcom's custom ASIC business and VMware integration create a unique AI + enterprise software double play. Custom AI chips for hyperscalers (Google TPU, Meta) provide visibility into the AI infrastructure buildout. VMware adds $12B+ of recurring high-margin software revenue.",
        "why_now": "VMware cost synergies accelerating ahead of plan while custom AI chip revenue doubles year-over-year.",
        "risks": "Custom ASIC customer concentration (top 3 represent 80%+) and VMware integration execution risk.",
        "probability_bull": 0.60, "primary_risk": "Key hyperscaler customer insourcing ASIC design, reducing Broadcom's custom chip revenue",
        "target_range": {"target_low": 160, "target_base": 195, "target_high": 235},
        "signals": {"balance_sheet": "Healthy", "revenue_trend": "Growing", "profitability_fcf": "Strong", "guidance": "Raised"},
        "checklist": {
            "bull_cases": [
                {"title": "Custom ASIC growth", "body": "AI custom chip revenue doubling annually as Google, Meta, and others deploy custom silicon for inference at scale."},
                {"title": "VMware margin expansion", "body": "VMware subscription conversion driving 80%+ gross margins with $4B+ in annual cost synergies by 2026."},
            ],
            "bear_cases": [
                {"title": "Customer concentration", "body": "Top 3 AI ASIC customers represent 80%+ of custom chip revenue — loss of any one would materially impact growth."},
                {"title": "VMware customer churn", "body": "Aggressive VMware pricing migration could push customers to open-source alternatives like Proxmox or Kubernetes."},
            ],
            "scenarios": {
                "bear": {"price": 160, "return_pct": -12.0, "weight": 0.22, "trigger": "If a major ASIC customer insources design or VMware churn exceeds 10%"},
                "base": {"price": 195, "return_pct": 7.1, "weight": 0.50, "trigger": "AI revenue doubles and VMware synergies deliver on schedule"},
                "bull": {"price": 235, "return_pct": 29.1, "weight": 0.28, "trigger": "If custom ASIC wins expand to 5+ hyperscalers and VMware margins exceed 75%"},
            },
            "adversarial_debate_used": True,
        },
    },
}


# The demo uses a deterministic weekly perspective. A new ephemeral demo user is
# created on every visit, so model-authored prose would be slow and expensive;
# rotating a small set by ISO week makes the cadence truthful without pretending
# old news was written today. Daily prices, weights, movers, and calendar facts
# are assembled independently by morning_brief.
_DEMO_WEEKLY_NOTES: tuple[dict, ...] = (
    {
        "headline": "The shared AI-spending dependency deserves the first question this week.",
        "market_take": "Several holdings benefit from the same investment cycle, but a shared theme is not proof that the stocks move as one. Keep classification and measured correlation separate.",
        "market_news": [
            {"headline": "AI infrastructure is the common driver", "analysis": "TSM, NVDA, AVGO, MSFT, GOOGL and AMZN touch different layers of the same spending chain."},
            {"headline": "Rates remain the cross-portfolio sensitivity", "analysis": "Higher discount rates matter most where expectations and valuation leave little room for disappointment."},
        ],
        "portfolio_read": "The portfolio is concentrated in growth businesses with overlapping economic drivers, while the measured correlation evidence must decide how much of that overlap has actually behaved like one trade.",
        "stock_notes": [
            {"symbol": "TSM", "body": "Leading-edge demand and utilization connect the semiconductor names to the same customer spending cycle."},
            {"symbol": "MSFT", "body": "Azure and Copilot provide one of the clearest tests of whether AI spending is turning into durable revenue."},
            {"symbol": "NVDA", "body": "The central question is the durability of customer capex, not the quality of the technology."},
        ],
        "idea_pitch": None,
        "watch_items": [{"body": "Revisit the cluster when measured correlation or the shared driver evidence changes materially."}],
    },
    {
        "headline": "META's size deserves an explicit target, not an accidental default.",
        "market_take": "The largest position has enough influence to move the whole portfolio, so its intended size and the evidence supporting it belong in the wealth-review agenda.",
        "market_news": [
            {"headline": "Position size is the portfolio-level question", "analysis": "A strong company read does not by itself answer how much capital should depend on one name."},
            {"headline": "Tax lots shape the feasible route", "analysis": "The destination can be discussed first; implementation should then reflect the actual lot-level cost."},
        ],
        "portfolio_read": "The useful sequence is to verify the company evidence, choose an intentional target, and only then compare the tax and timing routes that could reach it.",
        "stock_notes": [
            {"symbol": "META", "body": "Separate the quality of the business from the portfolio decision about how large the position should remain."},
            {"symbol": "AAPL", "body": "Another large position makes the destination mix as important as any single trim."},
            {"symbol": "UBER", "body": "Its different operating model adds useful contrast to the portfolio's dominant growth exposures."},
        ],
        "idea_pitch": None,
        "watch_items": [{"symbol": "META", "body": "Bring the position back when the company evidence, target weight, or lot economics changes."}],
    },
    {
        "headline": "The growth label is a starting point; the relationship evidence is the decision test.",
        "market_take": "TSM, MSFT, NVDA and AVGO can share a style classification without sharing the same return path. The portfolio decision should reflect both the common driver and the observed co-movement.",
        "market_news": [
            {"headline": "Classification shows where to investigate", "analysis": "It identifies a possible concentration, not a conclusion that every holding is interchangeable."},
            {"headline": "Correlation shows what actually moved together", "analysis": "Use the measured relationship and downside periods before treating the cluster as one position."},
        ],
        "portfolio_read": "This week is about verification: understand which risks are genuinely shared, which are company-specific, and whether changing one ticker would materially alter the portfolio exposure.",
        "stock_notes": [
            {"symbol": "TSM", "body": "Foundry utilization and leading-edge demand are distinct from a software monetization thesis."},
            {"symbol": "MSFT", "body": "Enterprise adoption and cloud economics create a different evidence path from semiconductor supply."},
            {"symbol": "AVGO", "body": "Custom silicon and infrastructure software make its driver mix different again."},
        ],
        "idea_pitch": None,
        "watch_items": [{"body": "Treat the cluster as one decision only to the extent the evidence supports the shared dependency."}],
    },
    {
        "headline": "Connect the destination, tax lots, and follow-up before the review ends.",
        "market_take": "A concentration insight becomes actionable only when the released capital has a destination and the implementation costs are visible.",
        "market_news": [
            {"headline": "The destination determines which risk disappears", "analysis": "Moving capital can remove, retain, or recreate the same exposure elsewhere in the portfolio."},
            {"headline": "Implementation belongs after the target", "analysis": "Tax and timing routes are comparable only after the intended position or portfolio mix is explicit."},
        ],
        "portfolio_read": "Use the portfolio priorities to choose the meeting question, inspect the evidence until it is convincing, then preserve the target, route, and revisit conditions in one record.",
        "stock_notes": [
            {"symbol": "META", "body": "Its size makes it a natural place to connect company evidence with a portfolio-level target."},
            {"symbol": "NVDA", "body": "A strong company case can coexist with a need to define the portfolio's exposure ceiling."},
            {"symbol": "GOOGL", "body": "Destination choices should be checked for hidden overlap before they are treated as diversification."},
        ],
        "idea_pitch": None,
        "watch_items": [{"body": "Leave the review with an owner and revisit condition for every unresolved input."}],
    },
)


def demo_weekly_note(now: datetime | None = None) -> dict:
    current = now or datetime.now(timezone.utc)
    iso = current.isocalendar()
    note = deepcopy(_DEMO_WEEKLY_NOTES[(iso.week - 1) % len(_DEMO_WEEKLY_NOTES)])
    note["model_version"] = "demo-weekly:v1"
    note["week_key"] = f"{iso.year}-W{iso.week:02d}"
    return note


def ensure_demo_weekly_note(user_id: str) -> dict:
    """Return the demo perspective for the current ISO week, seeding it once.

    Demo sessions are normally short-lived, but keeping this check on the read
    path makes the cadence true even if a session survives a week boundary or a
    seeded row is missing. It never calls a model.
    """
    from .brief_synthesis import (
        _persist_note,
        _with_period_metadata,
        get_persisted_note,
        narrative_period_start,
    )

    period_start = narrative_period_start()
    persisted = get_persisted_note(user_id, asof_date=period_start)
    if persisted:
        return persisted

    note = demo_weekly_note()
    _persist_note(user_id, note, [])
    return get_persisted_note(user_id, asof_date=period_start) or _with_period_metadata(note, period_start)


# Lot tranches as (share of the position, cost multiple vs average, days held,
# description).
# The cost multiples are chosen so the weighted average lands back on the
# position's stated avg_cost — a demo whose lots contradict its own cost basis
# would be visibly wrong on the first screen that adds them up.
_DEMO_LOT_TRANCHES = (
    (0.50, 0.60, 2100, "Original position"),
    (0.30, 1.20, 720, "Conviction add"),
    (0.20, 1.70, 240, "Recent add"),
)


def _seed_demo_lots(conn, user_id: str, account_id: str, holdings: list[dict], now_iso: str) -> dict:
    """Give every demo holding complete, internally reconciled purchase lots."""
    today = datetime.now(timezone.utc).date()
    seeded = 0
    for h in holdings:
        for index, (share, cost_multiple, days_held, description) in enumerate(_DEMO_LOT_TRANCHES):
            qty = round(h["qty"] * share, 4)
            if qty <= 0:
                continue
            conn.execute(
                text("""
                    INSERT INTO portfolio_lots
                        (lot_id, user_id, account_id, symbol, action, qty,
                         price, trade_date, notes, source, created_at, remaining_qty)
                    VALUES
                        (:lot_id, :uid, :acct, :sym, 'buy', :qty,
                         :price, :trade_date, :notes, 'demo', :created_at, :qty)
                    ON CONFLICT (lot_id) DO UPDATE SET
                        qty = EXCLUDED.qty,
                        price = EXCLUDED.price,
                        trade_date = EXCLUDED.trade_date,
                        notes = EXCLUDED.notes,
                        source = EXCLUDED.source,
                        remaining_qty = EXCLUDED.remaining_qty
                """),
                {
                    "lot_id": f"demo-{user_id[:8]}-{h['symbol']}-{index}",
                    "uid": user_id,
                    "acct": account_id,
                    "sym": h["symbol"],
                    "qty": qty,
                    "price": round(h["avg_cost"] * cost_multiple, 4),
                    "trade_date": (today - timedelta(days=days_held)).isoformat(),
                    "notes": f"Illustrative sample transaction: {description}",
                    "created_at": now_iso,
                },
            )
            seeded += 1

    rows = conn.execute(
        text("""
            SELECT symbol, COUNT(*) AS lot_count,
                   SUM(COALESCE(remaining_qty, qty)) AS open_qty
            FROM portfolio_lots
            WHERE user_id = :uid AND account_id = :acct
              AND action = 'buy' AND source = 'demo'
            GROUP BY symbol
        """),
        {"uid": user_id, "acct": account_id},
    ).mappings().all()
    coverage = {str(row["symbol"]): row for row in rows}
    incomplete = [
        h["symbol"]
        for h in holdings
        if h["symbol"] not in coverage
        or int(coverage[h["symbol"]]["lot_count"] or 0) != len(_DEMO_LOT_TRANCHES)
        or abs(float(coverage[h["symbol"]]["open_qty"] or 0) - float(h["qty"])) > 0.0001
    ]
    if incomplete:
        raise RuntimeError(f"demo lot coverage incomplete for: {', '.join(incomplete)}")
    return {"count": seeded, "symbols": len(coverage), "coverage": 1.0}


def _seed_demo_rankings(conn, holdings: list[dict], now_iso: str) -> None:
    """Mirror the demo research into the table the portfolio surface reads."""
    for h in holdings:
        research = _DEMO_RESEARCH.get(h["symbol"])
        screen = _DEMO_SCREEN_DATA.get(h["symbol"]) or {}
        if not research:
            continue
        try:
            with conn.begin_nested():
                conn.execute(
                    text("""
                        INSERT INTO analyst_rankings
                            (symbol, region, run_ts, analyst_view, conviction,
                             upside_pct, sector, model_version)
                        VALUES
                            (:symbol, 'us', :ts, :view, :conviction,
                             :upside, :sector, 'lead_analyst:v1')
                    """),
                    {
                        "symbol": h["symbol"],
                        "ts": now_iso,
                        "view": research["view"],
                        "conviction": research["conviction"],
                        "upside": research.get("upside_pct"),
                        "sector": screen.get("sector"),
                    },
                )
        except Exception as exc:
            log.debug("demo ranking insert for %s: %s", h["symbol"], exc)


def _seed_demo_convictions(conn, user_id: str, now_iso: str) -> None:
    """Seed authored views so the demo demonstrates the full read -> view loop."""
    for item in _DEMO_CONVICTIONS:
        sym = item["symbol"]
        try:
            exists = conn.execute(
                text("SELECT 1 FROM examined_conviction WHERE user_id = :u AND symbol = :s LIMIT 1"),
                {"u": user_id, "s": sym},
            ).first()
            if exists:
                continue
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
        try:
            with conn.begin_nested():
                conn.execute(
                    text("""
                        INSERT INTO examined_conviction
                            (user_id, symbol, region, stance, stance_action, conviction, reason,
                             revisit_condition, trigger_provenance, source_artifact,
                             grounded_signals, created_at)
                        VALUES
                            (:uid, :sym, 'us', :stance, :action, :conviction, :reason,
                             :revisit, 'pull', 'demo_seed', :signals, :ts)
                    """),
                    {
                        "uid": user_id,
                        "sym": sym,
                        "stance": "neutral",
                        "action": item.get("stance_action") or "hold",
                        "conviction": item.get("conviction"),
                        "reason": item.get("reason"),
                        "revisit": item.get("revisit_condition"),
                        "signals": 3,
                        "ts": now_iso,
                    },
                )
        except Exception as exc:
            log.debug("demo conviction insert %s: %s", sym, exc)


def seed_demo_portfolio(user_id: str, template: str = "tech_heavy") -> dict:
    """
    Seed a demo user with sample portfolio positions, thesis data, and
    advisor insights. Returns {"ok": bool, ...}. Never raises.
    """
    if not DEMO_MODE_ENABLED:
        return {"ok": True, "skipped": True, "reason": "demo_mode_disabled"}

    holdings = TEMPLATES.get(template)
    if not holdings:
        return {"ok": False, "error": f"unknown template: {template}"}

    try:
        eng = get_engine()
        now_iso = datetime.now(timezone.utc).isoformat()
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        # PK on portfolio_positions is (account_id, symbol).  Using "MAIN"
        # would cause all demo users to collide on the same rows.  Each
        # demo user gets a unique account_id (DEMO-<prefix>) so rows never
        # collide.  enrich_holdings loads ALL positions for a user_id
        # regardless of account_id, so the portfolio page works.  For the
        # positions endpoint (day_change overlay), we also register the
        # account in portfolio_accounts.
        demo_account_id = f"DEMO-{user_id[:8]}"

        with eng.connect() as conn:
            # ── 0. Register the demo account so /portfolio/accounts lists it
            # Use a savepoint so a failure here doesn't abort the whole txn
            try:
                with conn.begin_nested():
                    conn.execute(
                        text("""
                            INSERT INTO portfolio_accounts (account_id, user_id, label, source, created_at)
                            VALUES (:acct, :uid, 'Demo Portfolio', 'demo', :ts)
                        """),
                        {"acct": demo_account_id, "uid": user_id, "ts": now_iso},
                    )
            except Exception:
                pass  # table may not exist or constraint — not critical

            # ── 1. Portfolio positions ────────────────────────────────────
            for h in holdings:
                market_price = float((_DEMO_SCREEN_DATA.get(h["symbol"]) or {}).get("price") or h["avg_cost"])
                mkt_value = h["qty"] * market_price
                purchase_date = (
                    datetime.now(timezone.utc).date()
                    - timedelta(days=max(tranche[2] for tranche in _DEMO_LOT_TRANCHES))
                ).isoformat()
                conn.execute(
                    text("""
                        INSERT INTO portfolio_positions
                            (account_id, symbol, user_id, qty, avg_cost, mkt_price,
                             mkt_value, currency, purchase_date, updated_at, source)
                        VALUES
                            (:account_id, :symbol, :user_id, :qty, :avg_cost, :mkt_price,
                             :mkt_value, :currency, :purchase_date, :updated_at, :source)
                        ON CONFLICT (account_id, symbol, user_id) DO UPDATE SET
                            qty = EXCLUDED.qty,
                            avg_cost = EXCLUDED.avg_cost,
                            mkt_price = EXCLUDED.mkt_price,
                            mkt_value = EXCLUDED.mkt_value,
                            purchase_date = EXCLUDED.purchase_date,
                            updated_at = EXCLUDED.updated_at
                    """),
                    {
                        "account_id": demo_account_id,
                        "symbol": h["symbol"],
                        "user_id": user_id,
                        "qty": h["qty"],
                        "avg_cost": h["avg_cost"],
                        "mkt_price": market_price,
                        "mkt_value": mkt_value,
                        "currency": "USD",
                        "purchase_date": purchase_date,
                        "updated_at": now_iso,
                        "source": "demo",
                    },
                )

            # ── 1b. Lot history ───────────────────────────────────────────
            # Positions alone say what someone holds; they do not say when it
            # was bought or at what price, and without that there is no
            # holding period, no cost basis per tranche, and therefore no
            # tax-aware transition path — which is the part of the product
            # worth looking at. A demo that stops one screen short of it is
            # not a demo of this product.
            #
            # Three tranches per holding: an original lot, a later conviction
            # add, and a recent short-term lot. Together they reconcile exactly
            # to the position quantity and average cost while exposing useful
            # gain/loss and holding-period trade-offs.
            lot_summary = _seed_demo_lots(conn, user_id, demo_account_id, holdings, now_iso)

            # ── 2. Thesis versions (user-scoped) ────────────────────────
            for sym, thesis in _DEMO_THESES.items():
                try:
                    with conn.begin_nested():
                        conn.execute(
                            text("""
                                INSERT INTO thesis_versions
                                    (symbol, user_id, view, conviction, thesis_json,
                                     status, version_number, created_at)
                                VALUES
                                    (:symbol, :uid, :view, :conviction, :thesis_json,
                                     'active', 1, :ts)
                            """),
                            {
                                "symbol": sym,
                                "uid": user_id,
                                "view": thesis["view"],
                                "conviction": thesis["conviction"],
                                "thesis_json": json.dumps(thesis["thesis_json"]),
                                "ts": now_iso,
                            },
                        )
                except Exception as e:
                    log.debug("demo thesis insert %s: %s", sym, e)

            # ── 3. Advisor insights (attention items) ────────────────────
            for insight in _DEMO_INSIGHTS:
                try:
                    with conn.begin_nested():
                        conn.execute(
                            text("""
                                INSERT INTO user_advisor_insights
                                    (user_id, insight_date, type, headline, detail, urgency)
                                VALUES
                                    (:user_id, :insight_date, :type, :headline, :detail, :urgency)
                            """),
                            {
                            "user_id": user_id,
                            "insight_date": today_str,
                            "type": insight["type"],
                            "headline": insight["headline"],
                            "detail": insight["detail"],
                            "urgency": insight["urgency"],
                        },
                    )
                except Exception as e:
                    log.debug("demo insight insert: %s", e)

            # ── 4. Screen results ──
            # Demo enrichment data (_DEMO_SCREEN_DATA) is injected directly
            # in compute_portfolio_xray() when is_demo=True, bypassing
            # screen_results entirely.  This avoids schema mismatches
            # (screen_results may lack columns like roe, ebitda_margin, etc.)

            # ── 4b. Analyst rankings ──────────────────────────────────────
            # The enriched-holdings read path joins `analyst_rankings`, not
            # `analyst_research`, so seeding only the latter left every demo
            # verdict, conviction and sector blank on the surface that exists
            # to show them. The two tables carry the same judgement for
            # different readers; the demo needs both.
            _seed_demo_rankings(conn, holdings, now_iso)

            # ── 4c. Authored views for the coverage loop ───────────────────
            # The demo should show the complete product shape: portfolio →
            # sourced read → a recorded view that Today can watch. Without
            # these rows the holdings table correctly said "no view recorded"
            # for a thirty-second-old throwaway user, but that was a poor
            # demonstration of the intended loop.
            _seed_demo_convictions(conn, user_id, now_iso)

            # ── 5. Analyst research for demo stock symbols ──
            all_symbols = [h["symbol"] for h in holdings]
            stock_symbols = [s for s in all_symbols if s in _DEMO_RESEARCH]
            for sym in stock_symbols:
                rd = _DEMO_RESEARCH[sym]
                try:
                    with conn.begin_nested():
                        conn.execute(
                            text("""
                                INSERT INTO analyst_research
                                    (symbol, user_id, region, run_ts, analyst_view,
                                     conviction, thesis, summary, why_now, risks,
                                     probability_bull, primary_risk, sector,
                                     checklist_json, target_range_json, signals_json)
                                VALUES
                                    (:symbol, 'default', 'us', :ts, :view,
                                     :conviction, :thesis, :summary, :why_now, :risks,
                                     :probability_bull, :primary_risk, :sector,
                                     :checklist_json, :target_range_json, :signals_json)
                            """),
                            {
                                "symbol": sym,
                                "ts": now_iso,
                                "view": rd["view"],
                                "conviction": rd["conviction"],
                                "thesis": rd["thesis"],
                                "summary": rd["thesis"],
                                "why_now": rd.get("why_now", ""),
                                "risks": rd.get("risks", ""),
                                "probability_bull": rd.get("probability_bull"),
                                "primary_risk": rd.get("primary_risk", ""),
                                "sector": rd.get("sector", ""),
                                "checklist_json": json.dumps(rd.get("checklist", {})),
                                "target_range_json": json.dumps(rd.get("target_range", {})),
                                "signals_json": json.dumps(rd.get("signals", {})),
                            },
                        )
                except Exception as e:
                    log.debug("demo research insert %s: %s", sym, e)

            conn.commit()

        # ── 6. Weekly portfolio perspective ─────────────────────────────────
        # Seed the ISO-week variant so every demo opened in the same week tells
        # the same story while daily facts continue to come from live prices.
        try:
            from .brief_synthesis import _persist_note
            _persist_note(user_id, demo_weekly_note(), [])
        except Exception as e:
            log.debug("demo note seed: %s", e)

        # Occasions for the seeded holdings.
        #
        # A demo session mints a FRESH ephemeral user, so nothing that runs on a
        # schedule can ever have produced occasions for it — Today would greet
        # every visitor with "nothing needs you", which is a true statement
        # about an account that is thirty seconds old and a poor advertisement
        # for the surface it is meant to demonstrate.
        #
        # Deterministic and free: price moves read from `market_price_daily`,
        # no model call. Best-effort — a demo without occasions is worse than
        # one with them, but far better than a demo that fails to seed.
        occasions_built = 0
        try:
            from .occasions import build_for_user
            from .position_history import snapshot as _pos_snapshot
            with eng.connect() as conn:
                # Read the positions BACK rather than reusing the template.
                # The template carries qty and avg_cost and no market value, so
                # composing from it gives every holding zero exposure — and
                # occasions are ranked by exposure, so the whole thing would
                # silently build nothing. This is also what the nightly job
                # reads, so the demo and a real account rank identically.
                rows = conn.execute(text(
                    "SELECT symbol, qty, mkt_value FROM portfolio_positions "
                    "WHERE user_id = :u"), {"u": user_id}).fetchall()
                positions = [{"symbol": r[0], "qty": r[1], "mkt_value": r[2]}
                             for r in rows]
                # Snapshot first, so the exposure an occasion carries is the one
                # that was true when it was surfaced.
                _pos_snapshot(conn, user_id, positions)
                res = build_for_user(conn, user_id, positions)
                conn.commit()
                occasions_built = int(res.get("created") or 0)
        except Exception as e:
            log.debug("demo occasions seed: %s", e)

        return {"ok": True, "positions": len(holdings), "lots": lot_summary,
                "theses": len(_DEMO_THESES),
                "insights": len(_DEMO_INSIGHTS), "template": template,
                "occasions": occasions_built}

    except Exception as e:
        log.exception("seed_demo_portfolio failed for user %s: %s", user_id, e)
        return {"ok": False, "error": str(e)}
