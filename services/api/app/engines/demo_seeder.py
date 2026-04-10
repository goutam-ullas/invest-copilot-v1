from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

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
        {"symbol": "NVDA",  "qty": 25, "avg_cost": 850.00},
        {"symbol": "GOOGL", "qty": 20, "avg_cost": 155.75},
        {"symbol": "META",  "qty": 35, "avg_cost": 475.00},
        {"symbol": "AMZN",  "qty": 15, "avg_cost": 185.50},
        {"symbol": "TSM",   "qty": 40, "avg_cost": 165.00},
        {"symbol": "AVGO",  "qty": 10, "avg_cost": 175.00},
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
    # ROE as fraction (1.47 = 147%), ebitda_margin as fraction, div_yield as fraction, vol_1y as fraction
    # score_* fields: 0-100 scale for factor radar chart (value, growth, quality, momentum, risk)
    # country field: HQ country for geography chart

    # ── Tech-Heavy Growth ──
    "AAPL":  {"sector": "Technology", "industry": "Consumer Electronics",      "country": "United States", "market_cap": 3400e9, "price": 228.0, "pe_fwd": 31.2, "ps_fwd": 8.9,  "ev_ebitda": 25.4, "roe": 1.47, "ebitda_margin": 0.34, "div_yield": 0.005,  "vol_1y": 0.22, "beta": 1.18, "drawdown_1y": -0.14, "rev_cagr_3y": 0.08, "mom_12m": 0.18, "score_value": 42, "score_growth": 55, "score_quality": 88, "score_momentum": 62, "score_risk": 70},
    "MSFT":  {"sector": "Technology", "industry": "Software - Infrastructure", "country": "United States", "market_cap": 3200e9, "price": 430.0, "pe_fwd": 33.5, "ps_fwd": 13.2, "ev_ebitda": 26.1, "roe": 0.38, "ebitda_margin": 0.52, "div_yield": 0.007,  "vol_1y": 0.21, "beta": 0.92, "drawdown_1y": -0.12, "rev_cagr_3y": 0.14, "mom_12m": 0.12, "score_value": 38, "score_growth": 72, "score_quality": 91, "score_momentum": 55, "score_risk": 75},
    "GOOGL": {"sector": "Technology", "industry": "Internet Content & Info",   "country": "United States", "market_cap": 2100e9, "price": 172.0, "pe_fwd": 22.8, "ps_fwd": 6.5,  "ev_ebitda": 17.9, "roe": 0.31, "ebitda_margin": 0.38, "div_yield": 0.004,  "vol_1y": 0.25, "beta": 1.08, "drawdown_1y": -0.18, "rev_cagr_3y": 0.12, "mom_12m": 0.22, "score_value": 65, "score_growth": 68, "score_quality": 78, "score_momentum": 68, "score_risk": 65},
    "AMZN":  {"sector": "Technology", "industry": "Internet Retail",           "country": "United States", "market_cap": 2200e9, "price": 192.0, "pe_fwd": 35.1, "ps_fwd": 3.4,  "ev_ebitda": 19.8, "roe": 0.22, "ebitda_margin": 0.28, "div_yield": 0.0,    "vol_1y": 0.27, "beta": 1.15, "drawdown_1y": -0.19, "rev_cagr_3y": 0.11, "mom_12m": 0.15, "score_value": 35, "score_growth": 65, "score_quality": 72, "score_momentum": 58, "score_risk": 60},
    "NVDA":  {"sector": "Technology", "industry": "Semiconductors",            "country": "United States", "market_cap": 2800e9, "price": 118.0, "pe_fwd": 38.5, "ps_fwd": 28.1, "ev_ebitda": 35.2, "roe": 1.15, "ebitda_margin": 0.65, "div_yield": 0.0003, "vol_1y": 0.48, "beta": 1.72, "drawdown_1y": -0.28, "rev_cagr_3y": 0.82, "mom_12m": 0.45, "score_value": 22, "score_growth": 95, "score_quality": 85, "score_momentum": 88, "score_risk": 30},
    "META":  {"sector": "Technology", "industry": "Internet Content & Info",   "country": "United States", "market_cap": 1500e9, "price": 590.0, "pe_fwd": 24.6, "ps_fwd": 9.1,  "ev_ebitda": 17.5, "roe": 0.35, "ebitda_margin": 0.42, "div_yield": 0.003,  "vol_1y": 0.30, "beta": 1.22, "drawdown_1y": -0.22, "rev_cagr_3y": 0.15, "mom_12m": 0.35, "score_value": 58, "score_growth": 70, "score_quality": 80, "score_momentum": 75, "score_risk": 55},
    "TSM":   {"sector": "Technology", "industry": "Semiconductors",            "country": "Taiwan",        "market_cap": 900e9,  "price": 178.0, "pe_fwd": 22.5, "ps_fwd": 10.8, "ev_ebitda": 14.2, "roe": 0.28, "ebitda_margin": 0.55, "div_yield": 0.014,  "vol_1y": 0.28, "beta": 1.15, "drawdown_1y": -0.20, "rev_cagr_3y": 0.18, "mom_12m": 0.25, "score_value": 60, "score_growth": 78, "score_quality": 90, "score_momentum": 70, "score_risk": 55},
    "AVGO":  {"sector": "Technology", "industry": "Semiconductors",            "country": "United States", "market_cap": 850e9,  "price": 185.0, "pe_fwd": 28.5, "ps_fwd": 16.2, "ev_ebitda": 22.8, "roe": 0.45, "ebitda_margin": 0.48, "div_yield": 0.012,  "vol_1y": 0.32, "beta": 1.25, "drawdown_1y": -0.18, "rev_cagr_3y": 0.20, "mom_12m": 0.30, "score_value": 45, "score_growth": 72, "score_quality": 82, "score_momentum": 72, "score_risk": 58},

    # ── Diversified Blue-Chip ──
    "JPM":   {"sector": "Financial Services", "industry": "Banks - Diversified",  "country": "United States", "market_cap": 680e9,  "price": 235.0, "pe_fwd": 12.8, "ps_fwd": 3.8,  "ev_ebitda": None,  "roe": 0.17, "ebitda_margin": None,  "div_yield": 0.022,  "vol_1y": 0.20, "beta": 1.05, "drawdown_1y": -0.10, "rev_cagr_3y": 0.09, "mom_12m": 0.28, "score_value": 78, "score_growth": 40, "score_quality": 70, "score_momentum": 72, "score_risk": 75},
    "JNJ":   {"sector": "Healthcare",         "industry": "Drug Manufacturers",   "country": "United States", "market_cap": 380e9,  "price": 155.0, "pe_fwd": 14.8, "ps_fwd": 4.2,  "ev_ebitda": 13.5, "roe": 0.22, "ebitda_margin": 0.35, "div_yield": 0.031,  "vol_1y": 0.15, "beta": 0.55, "drawdown_1y": -0.08, "rev_cagr_3y": 0.03, "mom_12m": -0.05, "score_value": 72, "score_growth": 25, "score_quality": 75, "score_momentum": 30, "score_risk": 85},
    "PG":    {"sector": "Consumer Defensive", "industry": "Household Products",   "country": "United States", "market_cap": 390e9,  "price": 168.0, "pe_fwd": 24.5, "ps_fwd": 4.6,  "ev_ebitda": 19.2, "roe": 0.30, "ebitda_margin": 0.25, "div_yield": 0.024,  "vol_1y": 0.14, "beta": 0.45, "drawdown_1y": -0.06, "rev_cagr_3y": 0.04, "mom_12m": 0.02, "score_value": 55, "score_growth": 28, "score_quality": 82, "score_momentum": 35, "score_risk": 88},
    "XOM":   {"sector": "Energy",             "industry": "Oil & Gas Integrated", "country": "United States", "market_cap": 480e9,  "price": 110.0, "pe_fwd": 13.2, "ps_fwd": 1.4,  "ev_ebitda": 6.8,  "roe": 0.19, "ebitda_margin": 0.22, "div_yield": 0.033,  "vol_1y": 0.22, "beta": 0.85, "drawdown_1y": -0.15, "rev_cagr_3y": 0.05, "mom_12m": 0.08, "score_value": 82, "score_growth": 20, "score_quality": 65, "score_momentum": 45, "score_risk": 70},
    "NEE":   {"sector": "Utilities",          "industry": "Utilities - Regulated","country": "United States", "market_cap": 155e9,  "price": 75.0,  "pe_fwd": 21.5, "ps_fwd": 5.8,  "ev_ebitda": 16.5, "roe": 0.12, "ebitda_margin": 0.45, "div_yield": 0.027,  "vol_1y": 0.18, "beta": 0.65, "drawdown_1y": -0.12, "rev_cagr_3y": 0.10, "mom_12m": 0.15, "score_value": 48, "score_growth": 55, "score_quality": 68, "score_momentum": 52, "score_risk": 78},
    "UNH":   {"sector": "Healthcare",         "industry": "Healthcare Plans",     "country": "United States", "market_cap": 460e9,  "price": 525.0, "pe_fwd": 17.8, "ps_fwd": 1.2,  "ev_ebitda": 14.2, "roe": 0.25, "ebitda_margin": 0.09, "div_yield": 0.015,  "vol_1y": 0.20, "beta": 0.75, "drawdown_1y": -0.14, "rev_cagr_3y": 0.12, "mom_12m": 0.10, "score_value": 68, "score_growth": 58, "score_quality": 78, "score_momentum": 48, "score_risk": 72},
    "CAT":   {"sector": "Industrials",        "industry": "Farm & Construction",  "country": "United States", "market_cap": 175e9,  "price": 315.0, "pe_fwd": 16.5, "ps_fwd": 2.6,  "ev_ebitda": 12.8, "roe": 0.52, "ebitda_margin": 0.22, "div_yield": 0.017,  "vol_1y": 0.24, "beta": 1.10, "drawdown_1y": -0.16, "rev_cagr_3y": 0.08, "mom_12m": 0.18, "score_value": 62, "score_growth": 42, "score_quality": 72, "score_momentum": 60, "score_risk": 65},
    "V":     {"sector": "Financial Services", "industry": "Credit Services",      "country": "United States", "market_cap": 580e9,  "price": 280.0, "pe_fwd": 26.5, "ps_fwd": 16.8, "ev_ebitda": 22.5, "roe": 0.48, "ebitda_margin": 0.68, "div_yield": 0.008,  "vol_1y": 0.17, "beta": 0.95, "drawdown_1y": -0.10, "rev_cagr_3y": 0.11, "mom_12m": 0.12, "score_value": 45, "score_growth": 55, "score_quality": 92, "score_momentum": 50, "score_risk": 80},
    "HD":    {"sector": "Consumer Cyclical",  "industry": "Home Improvement",     "country": "United States", "market_cap": 360e9,  "price": 360.0, "pe_fwd": 22.8, "ps_fwd": 2.3,  "ev_ebitda": 17.5, "roe": None, "ebitda_margin": 0.16, "div_yield": 0.025,  "vol_1y": 0.20, "beta": 1.02, "drawdown_1y": -0.14, "rev_cagr_3y": 0.04, "mom_12m": 0.05, "score_value": 52, "score_growth": 30, "score_quality": 65, "score_momentum": 38, "score_risk": 72},

    # ── Sketchy Picks ──
    "GME":   {"sector": "Consumer Cyclical",  "industry": "Specialty Retail",     "country": "United States", "market_cap": 12e9,   "price": 28.0,  "pe_fwd": None, "ps_fwd": 2.1,  "ev_ebitda": None,  "roe": -0.05,"ebitda_margin": -0.02,"div_yield": 0.0,    "vol_1y": 0.65, "beta": 1.85, "drawdown_1y": -0.45, "rev_cagr_3y": -0.08, "mom_12m": 0.55, "score_value": 15, "score_growth": 10, "score_quality": 12, "score_momentum": 78, "score_risk": 10},
    "AMC":   {"sector": "Communication Services","industry": "Entertainment",     "country": "United States", "market_cap": 5e9,    "price": 9.0,   "pe_fwd": None, "ps_fwd": 1.1,  "ev_ebitda": None,  "roe": -0.80,"ebitda_margin": 0.08, "div_yield": 0.0,    "vol_1y": 0.72, "beta": 2.10, "drawdown_1y": -0.55, "rev_cagr_3y": 0.15, "mom_12m": -0.20, "score_value": 8,  "score_growth": 15, "score_quality": 8,  "score_momentum": 25, "score_risk": 5},
    "RIVN":  {"sector": "Consumer Cyclical",  "industry": "Auto Manufacturers",   "country": "United States", "market_cap": 15e9,   "price": 16.0,  "pe_fwd": None, "ps_fwd": 3.2,  "ev_ebitda": None,  "roe": -0.55,"ebitda_margin": -0.45,"div_yield": 0.0,    "vol_1y": 0.60, "beta": 1.95, "drawdown_1y": -0.50, "rev_cagr_3y": 1.20, "mom_12m": -0.15, "score_value": 5,  "score_growth": 45, "score_quality": 5,  "score_momentum": 22, "score_risk": 8},
    "LCID":  {"sector": "Consumer Cyclical",  "industry": "Auto Manufacturers",   "country": "United States", "market_cap": 8e9,    "price": 3.80,  "pe_fwd": None, "ps_fwd": 10.5, "ev_ebitda": None,  "roe": -0.60,"ebitda_margin": -1.20,"div_yield": 0.0,    "vol_1y": 0.58, "beta": 1.80, "drawdown_1y": -0.48, "rev_cagr_3y": 2.50, "mom_12m": -0.30, "score_value": 3,  "score_growth": 35, "score_quality": 3,  "score_momentum": 15, "score_risk": 5},
    "PLTR":  {"sector": "Technology",         "industry": "Software - Infrastructure","country": "United States","market_cap": 55e9, "price": 24.0,  "pe_fwd": 65.0, "ps_fwd": 22.5, "ev_ebitda": 55.0, "roe": 0.08, "ebitda_margin": 0.22, "div_yield": 0.0,    "vol_1y": 0.52, "beta": 1.65, "drawdown_1y": -0.35, "rev_cagr_3y": 0.22, "mom_12m": 0.85, "score_value": 12, "score_growth": 68, "score_quality": 35, "score_momentum": 90, "score_risk": 15},
    "SOFI":  {"sector": "Financial Services", "industry": "Credit Services",      "country": "United States", "market_cap": 10e9,   "price": 10.0,  "pe_fwd": 45.0, "ps_fwd": 4.5,  "ev_ebitda": None,  "roe": 0.04, "ebitda_margin": 0.12, "div_yield": 0.0,    "vol_1y": 0.55, "beta": 1.70, "drawdown_1y": -0.40, "rev_cagr_3y": 0.35, "mom_12m": 0.40, "score_value": 18, "score_growth": 62, "score_quality": 22, "score_momentum": 75, "score_risk": 12},
    "MARA":  {"sector": "Financial Services", "industry": "Capital Markets",      "country": "United States", "market_cap": 6e9,    "price": 19.0,  "pe_fwd": None, "ps_fwd": 8.5,  "ev_ebitda": None,  "roe": 0.05, "ebitda_margin": 0.30, "div_yield": 0.0,    "vol_1y": 0.85, "beta": 2.80, "drawdown_1y": -0.60, "rev_cagr_3y": 0.45, "mom_12m": 0.65, "score_value": 8,  "score_growth": 55, "score_quality": 15, "score_momentum": 82, "score_risk": 5},
    "SMCI":  {"sector": "Technology",         "industry": "Computer Hardware",     "country": "United States", "market_cap": 25e9,   "price": 48.0,  "pe_fwd": 12.5, "ps_fwd": 1.5,  "ev_ebitda": 10.2, "roe": 0.25, "ebitda_margin": 0.10, "div_yield": 0.0,    "vol_1y": 0.90, "beta": 2.20, "drawdown_1y": -0.65, "rev_cagr_3y": 0.80, "mom_12m": -0.40, "score_value": 55, "score_growth": 85, "score_quality": 28, "score_momentum": 18, "score_risk": 8},

    # ── ETF + Stock Mix ──
    "VOO":   {"sector": "ETF",    "industry": "Equity ETF",  "country": "United States", "market_cap": None, "price": 490.0, "pe_fwd": 21.5, "ps_fwd": 2.8, "ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.013, "vol_1y": 0.16, "beta": 1.00, "drawdown_1y": -0.10, "rev_cagr_3y": None, "mom_12m": 0.22, "expense_ratio": 0.03, "asset_class": "equity_etf", "score_value": 50, "score_growth": 50, "score_quality": 50, "score_momentum": 55, "score_risk": 65},
    "QQQ":   {"sector": "ETF",    "industry": "Equity ETF",  "country": "United States", "market_cap": None, "price": 460.0, "pe_fwd": 28.5, "ps_fwd": 5.8, "ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.006, "vol_1y": 0.20, "beta": 1.15, "drawdown_1y": -0.14, "rev_cagr_3y": None, "mom_12m": 0.28, "expense_ratio": 0.20, "asset_class": "equity_etf", "score_value": 35, "score_growth": 72, "score_quality": 60, "score_momentum": 68, "score_risk": 55},
    "VTI":   {"sector": "ETF",    "industry": "Equity ETF",  "country": "United States", "market_cap": None, "price": 265.0, "pe_fwd": 21.0, "ps_fwd": 2.6, "ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.013, "vol_1y": 0.16, "beta": 1.00, "drawdown_1y": -0.10, "rev_cagr_3y": None, "mom_12m": 0.20, "expense_ratio": 0.03, "asset_class": "equity_etf", "score_value": 50, "score_growth": 50, "score_quality": 50, "score_momentum": 52, "score_risk": 65},
    "COST":  {"sector": "Consumer Defensive", "industry": "Discount Stores",      "country": "United States", "market_cap": 370e9,  "price": 760.0, "pe_fwd": 48.5, "ps_fwd": 1.5,  "ev_ebitda": 32.5, "roe": 0.28, "ebitda_margin": 0.04, "div_yield": 0.006,  "vol_1y": 0.18, "beta": 0.78, "drawdown_1y": -0.12, "rev_cagr_3y": 0.10, "mom_12m": 0.15, "score_value": 22, "score_growth": 55, "score_quality": 85, "score_momentum": 55, "score_risk": 75},
    "LLY":   {"sector": "Healthcare",         "industry": "Drug Manufacturers",   "country": "United States", "market_cap": 750e9,  "price": 790.0, "pe_fwd": 55.0, "ps_fwd": 18.5, "ev_ebitda": 42.0, "roe": 0.65, "ebitda_margin": 0.38, "div_yield": 0.007,  "vol_1y": 0.28, "beta": 0.85, "drawdown_1y": -0.18, "rev_cagr_3y": 0.15, "mom_12m": 0.45, "score_value": 15, "score_growth": 85, "score_quality": 78, "score_momentum": 82, "score_risk": 55},
    "BRK-B": {"sector": "Financial Services", "industry": "Insurance - Diversified","country": "United States","market_cap": 880e9, "price": 415.0, "pe_fwd": 22.0, "ps_fwd": 2.5,  "ev_ebitda": 12.0, "roe": 0.15, "ebitda_margin": 0.25, "div_yield": 0.0,    "vol_1y": 0.15, "beta": 0.55, "drawdown_1y": -0.08, "rev_cagr_3y": 0.08, "mom_12m": 0.25, "score_value": 68, "score_growth": 35, "score_quality": 72, "score_momentum": 65, "score_risk": 82},
    "SCHD":  {"sector": "ETF",    "industry": "Equity ETF",  "country": "United States", "market_cap": None, "price": 80.0,  "pe_fwd": 15.5, "ps_fwd": 1.8, "ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.035, "vol_1y": 0.14, "beta": 0.82, "drawdown_1y": -0.08, "rev_cagr_3y": None, "mom_12m": 0.10, "expense_ratio": 0.06, "asset_class": "equity_etf", "score_value": 72, "score_growth": 30, "score_quality": 68, "score_momentum": 40, "score_risk": 78},
    "GLD":   {"sector": "ETF",    "industry": "Commodity ETF","country": "United States", "market_cap": None, "price": 220.0, "pe_fwd": None, "ps_fwd": None,"ev_ebitda": None, "roe": None, "ebitda_margin": None, "div_yield": 0.0,    "vol_1y": 0.12, "beta": 0.05, "drawdown_1y": -0.05, "rev_cagr_3y": None, "mom_12m": 0.18, "expense_ratio": 0.40, "asset_class": "alternative", "score_value": None, "score_growth": None, "score_quality": None, "score_momentum": 55, "score_risk": 90},

    # ── Legacy (kept for backward compat with old demo sessions) ──
    "TSLA":  {"sector": "Consumer Cyclical", "industry": "Auto Manufacturers",  "country": "United States", "market_cap": 800e9,  "price": 252.0, "pe_fwd": 95.0, "ps_fwd": 8.2,  "ev_ebitda": 55.3, "roe": 0.20, "ebitda_margin": 0.17, "div_yield": 0.0,    "vol_1y": 0.55, "beta": 2.05, "drawdown_1y": -0.35, "rev_cagr_3y": 0.25, "mom_12m": 0.42, "score_value": 10, "score_growth": 60, "score_quality": 35, "score_momentum": 82, "score_risk": 20},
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
            "Browse your holdings, ask Dawo questions, and see how AI-powered "
            "portfolio intelligence works. Sign up to import your real portfolio."
        ),
        "urgency": "normal",
    },
    {
        "type": "concentration_warning",
        "headline": "Tech sector is 78% of your portfolio",
        "detail": (
            "7 of your 8 holdings are in Technology. A sector drawdown "
            "could materially impact returns. Consider adding Healthcare, "
            "Energy, or Consumer Staples for diversification."
        ),
        "urgency": "high",
    },
    {
        "type": "forensic_flag",
        "headline": "Accounting quality flag on TSLA",
        "detail": (
            "Tesla's Beneish M-score crossed the manipulation risk threshold "
            "last quarter, driven by aggressive revenue recognition and high "
            "accruals. This doesn't confirm fraud — but warrants scrutiny of "
            "cash flow vs reported earnings."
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
                mkt_value = h["qty"] * h["avg_cost"]
                conn.execute(
                    text("""
                        INSERT INTO portfolio_positions
                            (account_id, symbol, user_id, qty, avg_cost, mkt_value, currency, updated_at, source)
                        VALUES
                            (:account_id, :symbol, :user_id, :qty, :avg_cost, :mkt_value, :currency, :updated_at, :source)
                        ON CONFLICT (account_id, symbol) DO UPDATE SET
                            qty = EXCLUDED.qty,
                            avg_cost = EXCLUDED.avg_cost,
                            mkt_value = EXCLUDED.mkt_value,
                            updated_at = EXCLUDED.updated_at
                    """),
                    {
                        "account_id": demo_account_id,
                        "symbol": h["symbol"],
                        "user_id": user_id,
                        "qty": h["qty"],
                        "avg_cost": h["avg_cost"],
                        "mkt_value": mkt_value,
                        "currency": "USD",
                        "updated_at": now_iso,
                        "source": "demo",
                    },
                )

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

            conn.commit()

        return {"ok": True, "positions": len(holdings), "theses": len(_DEMO_THESES), "insights": len(_DEMO_INSIGHTS), "template": template}

    except Exception as e:
        log.exception("seed_demo_portfolio failed for user %s: %s", user_id, e)
        return {"ok": False, "error": str(e)}
