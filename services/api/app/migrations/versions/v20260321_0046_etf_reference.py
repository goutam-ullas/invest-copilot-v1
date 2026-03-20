"""
ETF reference table — static metadata for common ETFs so X-Ray can display
sector, country, asset class, expense ratio, etc. for ETF holdings that are
not in screen_results (screener is equity-only).
"""
from __future__ import annotations

from sqlalchemy import text


def upgrade(conn) -> None:
    is_sqlite = conn.engine.dialect.name == "sqlite"
    ts_type = "TEXT" if is_sqlite else "TIMESTAMPTZ"
    now_expr = "CURRENT_TIMESTAMP" if is_sqlite else "now()"

    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS etf_reference (
            symbol          TEXT PRIMARY KEY,
            name            TEXT NOT NULL,
            asset_class     TEXT NOT NULL,
            sector          TEXT,
            country         TEXT DEFAULT 'United States',
            industry        TEXT,
            expense_ratio   REAL,
            dividend_yield  REAL,
            aum             REAL,
            risk_level      TEXT,
            price           REAL,
            created_at      {ts_type} DEFAULT {now_expr}
        )
    """))

    # ── Seed common ETFs ──
    # asset_class values: 'equity', 'fixed_income', 'cash', 'alternatives'

    _SEED: list[dict] = [
        # --- Broad Market Equity ---
        {"symbol": "VTI",  "name": "Vanguard Total Stock Market ETF",   "asset_class": "equity", "sector": "Broad Market",   "industry": "Broad Market ETF",        "expense_ratio": 0.03, "dividend_yield": 1.3, "aum": 410e9, "risk_level": "Moderate", "price": 280.0},
        {"symbol": "VOO",  "name": "Vanguard S&P 500 ETF",             "asset_class": "equity", "sector": "Broad Market",   "industry": "Large Cap Blend ETF",     "expense_ratio": 0.03, "dividend_yield": 1.3, "aum": 530e9, "risk_level": "Moderate", "price": 530.0},
        {"symbol": "SPY",  "name": "SPDR S&P 500 ETF Trust",           "asset_class": "equity", "sector": "Broad Market",   "industry": "Large Cap Blend ETF",     "expense_ratio": 0.09, "dividend_yield": 1.3, "aum": 560e9, "risk_level": "Moderate", "price": 530.0},
        {"symbol": "IVV",  "name": "iShares Core S&P 500 ETF",         "asset_class": "equity", "sector": "Broad Market",   "industry": "Large Cap Blend ETF",     "expense_ratio": 0.03, "dividend_yield": 1.3, "aum": 510e9, "risk_level": "Moderate", "price": 530.0},
        {"symbol": "ITOT", "name": "iShares Core S&P Total US Stock",  "asset_class": "equity", "sector": "Broad Market",   "industry": "Broad Market ETF",        "expense_ratio": 0.03, "dividend_yield": 1.3, "aum": 60e9,  "risk_level": "Moderate", "price": 115.0},
        {"symbol": "SCHB", "name": "Schwab US Broad Market ETF",       "asset_class": "equity", "sector": "Broad Market",   "industry": "Broad Market ETF",        "expense_ratio": 0.03, "dividend_yield": 1.3, "aum": 30e9,  "risk_level": "Moderate", "price": 62.0},
        {"symbol": "VT",   "name": "Vanguard Total World Stock ETF",   "asset_class": "equity", "sector": "Broad Market",   "industry": "Global Equity ETF",       "expense_ratio": 0.07, "dividend_yield": 2.0, "aum": 40e9,  "risk_level": "Moderate", "price": 115.0},
        {"symbol": "QQQ",  "name": "Invesco QQQ Trust",                "asset_class": "equity", "sector": "Technology",     "industry": "Large Cap Growth ETF",    "expense_ratio": 0.20, "dividend_yield": 0.5, "aum": 300e9, "risk_level": "High",     "price": 480.0},
        {"symbol": "IWM",  "name": "iShares Russell 2000 ETF",         "asset_class": "equity", "sector": "Broad Market",   "industry": "Small Cap Blend ETF",     "expense_ratio": 0.19, "dividend_yield": 1.2, "aum": 70e9,  "risk_level": "High",     "price": 210.0},
        {"symbol": "VUG",  "name": "Vanguard Growth ETF",              "asset_class": "equity", "sector": "Broad Market",   "industry": "Large Cap Growth ETF",    "expense_ratio": 0.04, "dividend_yield": 0.5, "aum": 130e9, "risk_level": "Moderate-High", "price": 370.0},
        {"symbol": "VTV",  "name": "Vanguard Value ETF",               "asset_class": "equity", "sector": "Broad Market",   "industry": "Large Cap Value ETF",     "expense_ratio": 0.04, "dividend_yield": 2.3, "aum": 120e9, "risk_level": "Moderate", "price": 165.0},
        {"symbol": "SCHD", "name": "Schwab US Dividend Equity ETF",    "asset_class": "equity", "sector": "Broad Market",   "industry": "Dividend Equity ETF",     "expense_ratio": 0.06, "dividend_yield": 3.4, "aum": 60e9,  "risk_level": "Moderate", "price": 82.0},

        # --- International Equity ---
        {"symbol": "VXUS", "name": "Vanguard Total International Stock ETF", "asset_class": "equity", "sector": "International",  "industry": "International Equity ETF", "expense_ratio": 0.07, "dividend_yield": 3.1, "aum": 75e9,  "risk_level": "Moderate",      "price": 62.0},
        {"symbol": "IXUS", "name": "iShares Core MSCI Total International", "asset_class": "equity", "sector": "International",  "industry": "International Equity ETF", "expense_ratio": 0.07, "dividend_yield": 2.9, "aum": 38e9,  "risk_level": "Moderate",      "price": 72.0},
        {"symbol": "VEA",  "name": "Vanguard FTSE Developed Markets ETF",   "asset_class": "equity", "sector": "International",  "industry": "Developed Markets ETF",    "expense_ratio": 0.05, "dividend_yield": 3.2, "aum": 120e9, "risk_level": "Moderate",      "price": 52.0},
        {"symbol": "EFA",  "name": "iShares MSCI EAFE ETF",                 "asset_class": "equity", "sector": "International",  "industry": "Developed Markets ETF",    "expense_ratio": 0.32, "dividend_yield": 3.0, "aum": 60e9,  "risk_level": "Moderate",      "price": 82.0},
        {"symbol": "VWO",  "name": "Vanguard FTSE Emerging Markets ETF",    "asset_class": "equity", "sector": "International",  "industry": "Emerging Markets ETF",     "expense_ratio": 0.08, "dividend_yield": 3.3, "aum": 80e9,  "risk_level": "High",          "price": 44.0},
        {"symbol": "IEMG", "name": "iShares Core MSCI Emerging Markets",    "asset_class": "equity", "sector": "International",  "industry": "Emerging Markets ETF",     "expense_ratio": 0.09, "dividend_yield": 2.5, "aum": 80e9,  "risk_level": "High",          "price": 54.0},

        # --- Sector Equity ---
        {"symbol": "XLK",  "name": "Technology Select Sector SPDR",     "asset_class": "equity", "sector": "Technology",          "industry": "Technology Sector ETF",    "expense_ratio": 0.09, "dividend_yield": 0.7, "aum": 70e9,  "risk_level": "High",          "price": 220.0},
        {"symbol": "VGT",  "name": "Vanguard Information Technology ETF","asset_class": "equity", "sector": "Technology",          "industry": "Technology Sector ETF",    "expense_ratio": 0.10, "dividend_yield": 0.6, "aum": 75e9,  "risk_level": "High",          "price": 560.0},
        {"symbol": "XLV",  "name": "Health Care Select Sector SPDR",    "asset_class": "equity", "sector": "Healthcare",           "industry": "Healthcare Sector ETF",    "expense_ratio": 0.09, "dividend_yield": 1.5, "aum": 40e9,  "risk_level": "Moderate-High", "price": 145.0},
        {"symbol": "VHT",  "name": "Vanguard Health Care ETF",          "asset_class": "equity", "sector": "Healthcare",           "industry": "Healthcare Sector ETF",    "expense_ratio": 0.10, "dividend_yield": 1.3, "aum": 18e9,  "risk_level": "Moderate-High", "price": 265.0},
        {"symbol": "XLF",  "name": "Financial Select Sector SPDR",      "asset_class": "equity", "sector": "Financial Services",   "industry": "Financials Sector ETF",    "expense_ratio": 0.09, "dividend_yield": 1.6, "aum": 45e9,  "risk_level": "Moderate-High", "price": 45.0},
        {"symbol": "VFH",  "name": "Vanguard Financials ETF",           "asset_class": "equity", "sector": "Financial Services",   "industry": "Financials Sector ETF",    "expense_ratio": 0.10, "dividend_yield": 1.8, "aum": 12e9,  "risk_level": "Moderate-High", "price": 105.0},
        {"symbol": "XLY",  "name": "Consumer Discretionary Select SPDR","asset_class": "equity", "sector": "Consumer Cyclical",    "industry": "Consumer Disc. Sector ETF","expense_ratio": 0.09, "dividend_yield": 0.8, "aum": 20e9,  "risk_level": "High",          "price": 195.0},
        {"symbol": "XLC",  "name": "Communication Services Select SPDR","asset_class": "equity", "sector": "Communication Services","industry": "Communication Sector ETF","expense_ratio": 0.09, "dividend_yield": 0.7, "aum": 20e9,  "risk_level": "Moderate-High", "price": 88.0},
        {"symbol": "XLI",  "name": "Industrial Select Sector SPDR",     "asset_class": "equity", "sector": "Industrials",          "industry": "Industrials Sector ETF",   "expense_ratio": 0.09, "dividend_yield": 1.5, "aum": 20e9,  "risk_level": "Moderate",      "price": 125.0},
        {"symbol": "XLP",  "name": "Consumer Staples Select Sector SPDR","asset_class": "equity","sector": "Consumer Defensive",   "industry": "Consumer Staples Sector ETF","expense_ratio": 0.09,"dividend_yield": 2.6, "aum": 18e9,  "risk_level": "Low-Moderate",  "price": 80.0},
        {"symbol": "XLE",  "name": "Energy Select Sector SPDR",         "asset_class": "equity", "sector": "Energy",               "industry": "Energy Sector ETF",        "expense_ratio": 0.09, "dividend_yield": 3.4, "aum": 35e9,  "risk_level": "High",          "price": 85.0},
        {"symbol": "XLU",  "name": "Utilities Select Sector SPDR",      "asset_class": "equity", "sector": "Utilities",            "industry": "Utilities Sector ETF",     "expense_ratio": 0.09, "dividend_yield": 3.1, "aum": 18e9,  "risk_level": "Low-Moderate",  "price": 75.0},
        {"symbol": "XLB",  "name": "Materials Select Sector SPDR",      "asset_class": "equity", "sector": "Basic Materials",      "industry": "Materials Sector ETF",     "expense_ratio": 0.09, "dividend_yield": 1.7, "aum": 6e9,   "risk_level": "Moderate-High", "price": 88.0},
        {"symbol": "XLRE", "name": "Real Estate Select Sector SPDR",    "asset_class": "alternatives", "sector": "Real Estate",    "industry": "Real Estate Sector ETF",   "expense_ratio": 0.09, "dividend_yield": 3.5, "aum": 7e9,   "risk_level": "Moderate-High", "price": 42.0},
        {"symbol": "VNQ",  "name": "Vanguard Real Estate ETF",          "asset_class": "alternatives", "sector": "Real Estate",    "industry": "Real Estate Sector ETF",   "expense_ratio": 0.12, "dividend_yield": 3.8, "aum": 35e9,  "risk_level": "Moderate-High", "price": 88.0},

        # --- Fixed Income ---
        {"symbol": "BND",  "name": "Vanguard Total Bond Market ETF",    "asset_class": "fixed_income", "sector": "Fixed Income",  "industry": "Aggregate Bond ETF",       "expense_ratio": 0.03, "dividend_yield": 4.1, "aum": 115e9, "risk_level": "Low",           "price": 72.0},
        {"symbol": "AGG",  "name": "iShares Core US Aggregate Bond ETF","asset_class": "fixed_income", "sector": "Fixed Income",  "industry": "Aggregate Bond ETF",       "expense_ratio": 0.03, "dividend_yield": 4.0, "aum": 110e9, "risk_level": "Low",           "price": 99.0},
        {"symbol": "BNDX", "name": "Vanguard Total International Bond ETF","asset_class": "fixed_income","sector": "Fixed Income","industry": "International Bond ETF",   "expense_ratio": 0.07, "dividend_yield": 3.2, "aum": 55e9,  "risk_level": "Low",           "price": 49.0},
        {"symbol": "TLT",  "name": "iShares 20+ Year Treasury Bond ETF","asset_class": "fixed_income", "sector": "Fixed Income",  "industry": "Long-Term Treasury ETF",   "expense_ratio": 0.15, "dividend_yield": 4.3, "aum": 50e9,  "risk_level": "Moderate",      "price": 92.0},
        {"symbol": "IEF",  "name": "iShares 7-10 Year Treasury Bond ETF","asset_class": "fixed_income","sector": "Fixed Income",  "industry": "Intermediate Treasury ETF","expense_ratio": 0.15, "dividend_yield": 3.8, "aum": 30e9,  "risk_level": "Low-Moderate",  "price": 97.0},
        {"symbol": "SHY",  "name": "iShares 1-3 Year Treasury Bond ETF","asset_class": "fixed_income", "sector": "Fixed Income",  "industry": "Short-Term Treasury ETF",  "expense_ratio": 0.15, "dividend_yield": 4.2, "aum": 25e9,  "risk_level": "Low",           "price": 82.0},
        {"symbol": "TIP",  "name": "iShares TIPS Bond ETF",             "asset_class": "fixed_income", "sector": "Fixed Income",  "industry": "Inflation-Protected ETF",  "expense_ratio": 0.19, "dividend_yield": 3.5, "aum": 20e9,  "risk_level": "Low",           "price": 108.0},
        {"symbol": "LQD",  "name": "iShares iBoxx $ Investment Grade Corp","asset_class": "fixed_income","sector": "Fixed Income","industry": "Corporate Bond ETF",       "expense_ratio": 0.14, "dividend_yield": 4.8, "aum": 35e9,  "risk_level": "Low-Moderate",  "price": 109.0},
        {"symbol": "HYG",  "name": "iShares iBoxx $ High Yield Corp Bond","asset_class": "fixed_income","sector": "Fixed Income", "industry": "High Yield Bond ETF",      "expense_ratio": 0.49, "dividend_yield": 5.5, "aum": 18e9,  "risk_level": "Moderate",      "price": 78.0},
        {"symbol": "JNK",  "name": "SPDR Bloomberg High Yield Bond ETF","asset_class": "fixed_income", "sector": "Fixed Income",  "industry": "High Yield Bond ETF",      "expense_ratio": 0.40, "dividend_yield": 5.8, "aum": 9e9,   "risk_level": "Moderate",      "price": 95.0},
        {"symbol": "MUB",  "name": "iShares National Muni Bond ETF",    "asset_class": "fixed_income", "sector": "Fixed Income",  "industry": "Municipal Bond ETF",       "expense_ratio": 0.07, "dividend_yield": 3.0, "aum": 35e9,  "risk_level": "Low",           "price": 108.0},
        {"symbol": "VCIT", "name": "Vanguard Intermediate-Term Corp Bond","asset_class": "fixed_income","sector": "Fixed Income", "industry": "Corporate Bond ETF",       "expense_ratio": 0.04, "dividend_yield": 4.5, "aum": 50e9,  "risk_level": "Low-Moderate",  "price": 80.0},
        {"symbol": "VCSH", "name": "Vanguard Short-Term Corp Bond ETF", "asset_class": "fixed_income", "sector": "Fixed Income",  "industry": "Short-Term Corp Bond ETF", "expense_ratio": 0.04, "dividend_yield": 4.2, "aum": 40e9,  "risk_level": "Low",           "price": 77.0},

        # --- Cash / Ultra-Short ---
        {"symbol": "BIL",  "name": "SPDR Bloomberg 1-3 Month T-Bill ETF","asset_class": "cash",  "sector": "Cash & Equivalents","industry": "T-Bill ETF",              "expense_ratio": 0.14, "dividend_yield": 5.1, "aum": 35e9,  "risk_level": "Very Low",      "price": 91.5},
        {"symbol": "SGOV", "name": "iShares 0-3 Month Treasury Bond ETF","asset_class": "cash",  "sector": "Cash & Equivalents","industry": "Ultra-Short Treasury ETF","expense_ratio": 0.07, "dividend_yield": 5.2, "aum": 30e9,  "risk_level": "Very Low",      "price": 100.3},
        {"symbol": "SHV",  "name": "iShares Short Treasury Bond ETF",    "asset_class": "cash",  "sector": "Cash & Equivalents","industry": "Short Treasury ETF",      "expense_ratio": 0.15, "dividend_yield": 5.0, "aum": 22e9,  "risk_level": "Very Low",      "price": 110.0},
        {"symbol": "USFR", "name": "WisdomTree Floating Rate Treasury Fund","asset_class": "cash","sector": "Cash & Equivalents","industry": "Floating Rate ETF",      "expense_ratio": 0.15, "dividend_yield": 5.1, "aum": 12e9,  "risk_level": "Very Low",      "price": 50.4},

        # --- Alternatives ---
        {"symbol": "GLD",  "name": "SPDR Gold Shares",                  "asset_class": "alternatives", "sector": "Commodities",  "industry": "Gold ETF",                "expense_ratio": 0.40, "dividend_yield": 0.0, "aum": 70e9,  "risk_level": "Moderate",      "price": 240.0},
        {"symbol": "IAU",  "name": "iShares Gold Trust",                 "asset_class": "alternatives", "sector": "Commodities",  "industry": "Gold ETF",                "expense_ratio": 0.25, "dividend_yield": 0.0, "aum": 30e9,  "risk_level": "Moderate",      "price": 48.0},
        {"symbol": "SLV",  "name": "iShares Silver Trust",               "asset_class": "alternatives", "sector": "Commodities",  "industry": "Silver ETF",              "expense_ratio": 0.50, "dividend_yield": 0.0, "aum": 12e9,  "risk_level": "High",          "price": 28.0},
        {"symbol": "GLDM", "name": "SPDR Gold MiniShares Trust",         "asset_class": "alternatives", "sector": "Commodities",  "industry": "Gold ETF",                "expense_ratio": 0.10, "dividend_yield": 0.0, "aum": 9e9,   "risk_level": "Moderate",      "price": 48.0},
        {"symbol": "BITO", "name": "ProShares Bitcoin Strategy ETF",     "asset_class": "alternatives", "sector": "Digital Assets","industry": "Crypto ETF",              "expense_ratio": 0.95, "dividend_yield": 0.0, "aum": 2e9,   "risk_level": "Very High",     "price": 25.0},
        {"symbol": "IBIT", "name": "iShares Bitcoin Trust ETF",          "asset_class": "alternatives", "sector": "Digital Assets","industry": "Crypto ETF",              "expense_ratio": 0.25, "dividend_yield": 0.0, "aum": 50e9,  "risk_level": "Very High",     "price": 55.0},
    ]

    for etf in _SEED:
        # Use INSERT OR IGNORE / ON CONFLICT for idempotency
        if is_sqlite:
            conn.execute(text("""
                INSERT OR IGNORE INTO etf_reference
                    (symbol, name, asset_class, sector, country, industry,
                     expense_ratio, dividend_yield, aum, risk_level, price)
                VALUES
                    (:symbol, :name, :asset_class, :sector, 'United States', :industry,
                     :expense_ratio, :dividend_yield, :aum, :risk_level, :price)
            """), etf)
        else:
            conn.execute(text("""
                INSERT INTO etf_reference
                    (symbol, name, asset_class, sector, country, industry,
                     expense_ratio, dividend_yield, aum, risk_level, price)
                VALUES
                    (:symbol, :name, :asset_class, :sector, 'United States', :industry,
                     :expense_ratio, :dividend_yield, :aum, :risk_level, :price)
                ON CONFLICT (symbol) DO NOTHING
            """), etf)
