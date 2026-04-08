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
        {"symbol": "AAPL",  "qty": 50, "avg_cost": 170.0},
        {"symbol": "MSFT",  "qty": 30, "avg_cost": 380.0},
        {"symbol": "GOOGL", "qty": 20, "avg_cost": 155.0},
        {"symbol": "AMZN",  "qty": 25, "avg_cost": 178.0},
        {"symbol": "NVDA",  "qty": 15, "avg_cost": 875.0},
        {"symbol": "META",  "qty": 20, "avg_cost": 485.0},
        {"symbol": "TSLA",  "qty": 10, "avg_cost": 175.0},
        {"symbol": "JPM",   "qty": 40, "avg_cost": 195.0},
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

            conn.commit()

        return {"ok": True, "positions": len(holdings), "theses": len(_DEMO_THESES), "insights": len(_DEMO_INSIGHTS), "template": template}

    except Exception as e:
        log.exception("seed_demo_portfolio failed for user %s: %s", user_id, e)
        return {"ok": False, "error": str(e)}
