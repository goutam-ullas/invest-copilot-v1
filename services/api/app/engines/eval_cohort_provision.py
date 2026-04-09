from __future__ import annotations

"""
Provision the canonical 9-user eval cohort into user_investment_policy.

Each user gets a distinct risk_profile × horizon_years × sector slice so that
offline eval sees genuine symbol diversity and all 9 segments are active.
Without sector constraints all profiles converge on the same top-ranked symbols
(selected_unique_symbols=1), making calibration metrics meaningless.

See PRELAUNCH_EVAL_PROTOCOL.md §4 for the authoritative cohort specification.
"""

import json
from datetime import timezone, datetime
from typing import Any

from sqlalchemy import text

from ..db import get_engine
from ..migrations import require_table

# ---------------------------------------------------------------------------
# Canonical 9-user cohort (fixed — do NOT change user IDs or profiles).
# ---------------------------------------------------------------------------

_EVAL_COHORT: list[dict[str, Any]] = [
    {
        "user_id": "eval_us_cons_short",
        "risk_profile": "conservative",
        "horizon_years": 1,
        "liquidity_need": "high",
        "tax_profile": "taxable",
        "goals_json": {
            "objective": "Capital preservation with income",
            "objective_tags": ["income", "defensive"],
        },
        "constraints_json": {
            "max_position_size": 0.10,
            "max_sector_weight": 0.40,
            "max_turnover_monthly": 0.10,
            "min_holdings": 10,
            "target_cash_buffer": 0.05,
            "evidence_min_sources": 2,
            "preferred_sectors": ["utilities", "consumer_staples"],
            "market_cap_focus": "large_cap",
        },
        "ips_json": {
            "investment_policy_statement": {
                "objective": "Capital preservation with income",
                "risk_profile": "conservative",
                "horizon_years": 1,
            }
        },
    },
    {
        "user_id": "eval_us_cons_medium",
        "risk_profile": "conservative",
        "horizon_years": 3,
        "liquidity_need": "medium",
        "tax_profile": "taxable",
        "goals_json": {
            "objective": "Steady income with capital preservation",
            "objective_tags": ["income", "defensive", "healthcare"],
        },
        "constraints_json": {
            "max_position_size": 0.10,
            "max_sector_weight": 0.40,
            "max_turnover_monthly": 0.10,
            "min_holdings": 10,
            "target_cash_buffer": 0.05,
            "evidence_min_sources": 2,
            "preferred_sectors": ["healthcare", "real_estate"],
            "market_cap_focus": "large_cap",
        },
        "ips_json": {
            "investment_policy_statement": {
                "objective": "Steady income with capital preservation",
                "risk_profile": "conservative",
                "horizon_years": 3,
            }
        },
    },
    {
        "user_id": "eval_us_cons_long",
        "risk_profile": "conservative",
        "horizon_years": 7,
        "liquidity_need": "low",
        "tax_profile": "tax_deferred",
        "goals_json": {
            "objective": "Long-term capital preservation with modest growth",
            "objective_tags": ["defensive", "income", "financials"],
        },
        "constraints_json": {
            "max_position_size": 0.10,
            "max_sector_weight": 0.40,
            "max_turnover_monthly": 0.08,
            "min_holdings": 12,
            "target_cash_buffer": 0.04,
            "evidence_min_sources": 2,
            "preferred_sectors": ["financials", "industrials"],
            "market_cap_focus": "large_mid_cap",
        },
        "ips_json": {
            "investment_policy_statement": {
                "objective": "Long-term capital preservation with modest growth",
                "risk_profile": "conservative",
                "horizon_years": 7,
            }
        },
    },
    {
        "user_id": "eval_us_mod_short",
        "risk_profile": "moderate",
        "horizon_years": 1,
        "liquidity_need": "high",
        "tax_profile": "taxable",
        "goals_json": {
            "objective": "Balanced growth with managed risk",
            "objective_tags": ["balanced", "technology", "growth"],
        },
        "constraints_json": {
            "max_position_size": 0.12,
            "max_sector_weight": 0.35,
            "max_turnover_monthly": 0.20,
            "min_holdings": 10,
            "target_cash_buffer": 0.04,
            "evidence_min_sources": 2,
            "preferred_sectors": ["technology", "communication_services"],
            "market_cap_focus": "large_cap",
        },
        "ips_json": {
            "investment_policy_statement": {
                "objective": "Balanced growth with managed risk",
                "risk_profile": "moderate",
                "horizon_years": 1,
            }
        },
    },
    {
        "user_id": "eval_us_mod_medium",
        "risk_profile": "moderate",
        "horizon_years": 3,
        "liquidity_need": "medium",
        "tax_profile": "taxable",
        "goals_json": {
            "objective": "Long-term risk-adjusted growth",
            "objective_tags": ["balanced", "quality"],
        },
        "constraints_json": {
            "max_position_size": 0.12,
            "max_sector_weight": 0.35,
            "max_turnover_monthly": 0.20,
            "min_holdings": 12,
            "target_cash_buffer": 0.04,
            "evidence_min_sources": 2,
            "preferred_sectors": ["consumer_discretionary", "materials"],
            "market_cap_focus": "mid_cap",
        },
        "ips_json": {
            "investment_policy_statement": {
                "objective": "Long-term risk-adjusted growth",
                "risk_profile": "moderate",
                "horizon_years": 3,
            }
        },
    },
    {
        "user_id": "eval_us_mod_long",
        "risk_profile": "moderate",
        "horizon_years": 7,
        "liquidity_need": "low",
        "tax_profile": "tax_deferred",
        "goals_json": {
            "objective": "Long-horizon balanced growth",
            "objective_tags": ["balanced", "industrials", "energy"],
        },
        "constraints_json": {
            "max_position_size": 0.12,
            "max_sector_weight": 0.35,
            "max_turnover_monthly": 0.15,
            "min_holdings": 12,
            "target_cash_buffer": 0.03,
            "evidence_min_sources": 2,
            "preferred_sectors": ["industrials", "energy"],
            "market_cap_focus": "mid_large_cap",
        },
        "ips_json": {
            "investment_policy_statement": {
                "objective": "Long-horizon balanced growth",
                "risk_profile": "moderate",
                "horizon_years": 7,
            }
        },
    },
    {
        "user_id": "eval_us_agg_short",
        "risk_profile": "aggressive",
        "horizon_years": 1,
        "liquidity_need": "high",
        "tax_profile": "taxable",
        "goals_json": {
            "objective": "High growth with higher risk tolerance",
            "objective_tags": ["growth", "technology", "momentum"],
        },
        "constraints_json": {
            "max_position_size": 0.15,
            "max_sector_weight": 0.45,
            "max_turnover_monthly": 0.30,
            "min_holdings": 8,
            "target_cash_buffer": 0.02,
            "evidence_min_sources": 2,
            "preferred_sectors": ["technology", "consumer_discretionary"],
            "market_cap_focus": "mid_small_cap",
        },
        "ips_json": {
            "investment_policy_statement": {
                "objective": "High growth with higher risk tolerance",
                "risk_profile": "aggressive",
                "horizon_years": 1,
            }
        },
    },
    {
        "user_id": "eval_us_agg_medium",
        "risk_profile": "aggressive",
        "horizon_years": 3,
        "liquidity_need": "medium",
        "tax_profile": "taxable",
        "goals_json": {
            "objective": "Aggressive medium-term growth",
            "objective_tags": ["growth", "healthcare", "biotech"],
        },
        "constraints_json": {
            "max_position_size": 0.15,
            "max_sector_weight": 0.45,
            "max_turnover_monthly": 0.25,
            "min_holdings": 8,
            "target_cash_buffer": 0.02,
            "evidence_min_sources": 2,
            "preferred_sectors": ["healthcare", "technology"],
            "market_cap_focus": "mid_cap",
        },
        "ips_json": {
            "investment_policy_statement": {
                "objective": "Aggressive medium-term growth",
                "risk_profile": "aggressive",
                "horizon_years": 3,
            }
        },
    },
    {
        "user_id": "eval_us_agg_long",
        "risk_profile": "aggressive",
        "horizon_years": 7,
        "liquidity_need": "low",
        "tax_profile": "tax_deferred",
        "goals_json": {
            "objective": "Maximum long-term growth via cyclicals and commodities",
            "objective_tags": ["growth", "cyclical", "commodities"],
        },
        "constraints_json": {
            "max_position_size": 0.15,
            "max_sector_weight": 0.45,
            "max_turnover_monthly": 0.20,
            "min_holdings": 8,
            "target_cash_buffer": 0.02,
            "evidence_min_sources": 2,
            "preferred_sectors": ["energy", "materials", "industrials"],
            "market_cap_focus": "small_mid_cap",
        },
        "ips_json": {
            "investment_policy_statement": {
                "objective": "Maximum long-term growth via cyclicals and commodities",
                "risk_profile": "aggressive",
                "horizon_years": 7,
            }
        },
    },
]

_EVAL_USER_IDS: list[str] = [p["user_id"] for p in _EVAL_COHORT]


def _dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=True, default=str)


def provision_eval_cohort(region: str = "us") -> dict[str, Any]:
    """
    Upsert the 9 canonical eval cohort policies into user_investment_policy.

    Safe to call repeatedly — uses ON CONFLICT DO UPDATE so re-running
    re-syncs any schema drift without duplicating rows.
    """
    require_table("user_investment_policy")
    reg = (region or "us").strip().lower() or "us"
    engine = get_engine()
    is_sqlite = engine.dialect.name == "sqlite"
    now = datetime.now(timezone.utc).isoformat()

    upserted: list[str] = []
    with engine.begin() as conn:
        for profile in _EVAL_COHORT:
            uid = str(profile["user_id"])
            goals = _dumps(profile["goals_json"])
            constraints = _dumps(profile["constraints_json"])
            ips = _dumps(profile["ips_json"])

            if is_sqlite:
                conn.execute(
                    text(
                        """
                        INSERT INTO user_investment_policy (
                          user_id, region, goals_json, constraints_json,
                          risk_profile, horizon_years, liquidity_need, tax_profile,
                          ips_json, source, version, created_at, updated_at
                        ) VALUES (
                          :user_id, :region, :goals_json, :constraints_json,
                          :risk_profile, :horizon_years, :liquidity_need, :tax_profile,
                          :ips_json, :source, :version, :created_at, :updated_at
                        )
                        ON CONFLICT (user_id, region) DO UPDATE SET
                          goals_json = EXCLUDED.goals_json,
                          constraints_json = EXCLUDED.constraints_json,
                          risk_profile = EXCLUDED.risk_profile,
                          horizon_years = EXCLUDED.horizon_years,
                          liquidity_need = EXCLUDED.liquidity_need,
                          tax_profile = EXCLUDED.tax_profile,
                          ips_json = EXCLUDED.ips_json,
                          source = EXCLUDED.source,
                          version = EXCLUDED.version,
                          updated_at = EXCLUDED.updated_at
                        """
                    ),
                    {
                        "user_id": uid,
                        "region": reg,
                        "goals_json": goals,
                        "constraints_json": constraints,
                        "risk_profile": profile["risk_profile"],
                        "horizon_years": int(profile["horizon_years"]),
                        "liquidity_need": profile["liquidity_need"],
                        "tax_profile": profile["tax_profile"],
                        "ips_json": ips,
                        "source": "prelaunch_eval_protocol",
                        "version": 2,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
            else:
                conn.execute(
                    text(
                        """
                        INSERT INTO user_investment_policy (
                          user_id, region, goals_json, constraints_json,
                          risk_profile, horizon_years, liquidity_need, tax_profile,
                          ips_json, source, version, created_at, updated_at
                        ) VALUES (
                          :user_id, :region,
                          CAST(:goals_json AS jsonb), CAST(:constraints_json AS jsonb),
                          :risk_profile, :horizon_years, :liquidity_need, :tax_profile,
                          CAST(:ips_json AS jsonb), :source, :version, now(), now()
                        )
                        ON CONFLICT (user_id, region) DO UPDATE SET
                          goals_json = EXCLUDED.goals_json,
                          constraints_json = EXCLUDED.constraints_json,
                          risk_profile = EXCLUDED.risk_profile,
                          horizon_years = EXCLUDED.horizon_years,
                          liquidity_need = EXCLUDED.liquidity_need,
                          tax_profile = EXCLUDED.tax_profile,
                          ips_json = EXCLUDED.ips_json,
                          source = EXCLUDED.source,
                          version = EXCLUDED.version,
                          updated_at = now()
                        """
                    ),
                    {
                        "user_id": uid,
                        "region": reg,
                        "goals_json": goals,
                        "constraints_json": constraints,
                        "risk_profile": profile["risk_profile"],
                        "horizon_years": int(profile["horizon_years"]),
                        "liquidity_need": profile["liquidity_need"],
                        "tax_profile": profile["tax_profile"],
                        "ips_json": ips,
                        "source": "prelaunch_eval_protocol",
                        "version": 2,
                    },
                )
            upserted.append(uid)

    return {
        "ok": True,
        "region": reg,
        "upserted_count": len(upserted),
        "user_ids": upserted,
    }


def get_eval_cohort_user_ids() -> list[str]:
    """Return the canonical list of eval cohort user IDs."""
    return list(_EVAL_USER_IDS)


# ---------------------------------------------------------------------------
# Seed portfolio positions for eval cohort
# ---------------------------------------------------------------------------

_EVAL_PORTFOLIOS: dict[str, list[dict[str, Any]]] = {
    # Conservative users: defensive, income-oriented stocks
    "eval_us_cons_short": [
        {"symbol": "JNJ", "qty": 60, "avg_cost": 155.0},
        {"symbol": "PG", "qty": 55, "avg_cost": 165.0},
        {"symbol": "KO", "qty": 130, "avg_cost": 62.0},
        {"symbol": "PEP", "qty": 45, "avg_cost": 175.0},
        {"symbol": "NEE", "qty": 100, "avg_cost": 78.0},
        {"symbol": "SO", "qty": 90, "avg_cost": 72.0},
        {"symbol": "O", "qty": 120, "avg_cost": 58.0},
        {"symbol": "VZ", "qty": 140, "avg_cost": 42.0},
        {"symbol": "XOM", "qty": 60, "avg_cost": 110.0},
        {"symbol": "CVX", "qty": 40, "avg_cost": 160.0},
    ],
    "eval_us_cons_medium": [
        {"symbol": "JNJ", "qty": 50, "avg_cost": 155.0},
        {"symbol": "ABT", "qty": 70, "avg_cost": 110.0},
        {"symbol": "MRK", "qty": 65, "avg_cost": 120.0},
        {"symbol": "PFE", "qty": 200, "avg_cost": 28.0},
        {"symbol": "BMY", "qty": 100, "avg_cost": 52.0},
        {"symbol": "AMT", "qty": 30, "avg_cost": 210.0},
        {"symbol": "PSA", "qty": 25, "avg_cost": 290.0},
        {"symbol": "WBA", "qty": 300, "avg_cost": 12.0},
        {"symbol": "MDT", "qty": 80, "avg_cost": 85.0},
        {"symbol": "ABBV", "qty": 50, "avg_cost": 175.0},
    ],
    "eval_us_cons_long": [
        {"symbol": "JPM", "qty": 40, "avg_cost": 195.0},
        {"symbol": "BAC", "qty": 150, "avg_cost": 38.0},
        {"symbol": "WFC", "qty": 100, "avg_cost": 58.0},
        {"symbol": "GS", "qty": 15, "avg_cost": 470.0},
        {"symbol": "BLK", "qty": 8, "avg_cost": 820.0},
        {"symbol": "CAT", "qty": 20, "avg_cost": 360.0},
        {"symbol": "HON", "qty": 35, "avg_cost": 205.0},
        {"symbol": "UNP", "qty": 30, "avg_cost": 245.0},
        {"symbol": "GE", "qty": 35, "avg_cost": 175.0},
        {"symbol": "MMM", "qty": 60, "avg_cost": 105.0},
    ],
    # Moderate users: balanced growth
    "eval_us_mod_short": [
        {"symbol": "AAPL", "qty": 50, "avg_cost": 195.0},
        {"symbol": "MSFT", "qty": 25, "avg_cost": 410.0},
        {"symbol": "GOOGL", "qty": 40, "avg_cost": 170.0},
        {"symbol": "META", "qty": 15, "avg_cost": 510.0},
        {"symbol": "AMZN", "qty": 40, "avg_cost": 195.0},
        {"symbol": "V", "qty": 25, "avg_cost": 285.0},
        {"symbol": "MA", "qty": 15, "avg_cost": 480.0},
        {"symbol": "CRM", "qty": 25, "avg_cost": 290.0},
        {"symbol": "ADBE", "qty": 15, "avg_cost": 480.0},
        {"symbol": "NOW", "qty": 8, "avg_cost": 850.0},
    ],
    "eval_us_mod_medium": [
        {"symbol": "HD", "qty": 20, "avg_cost": 380.0},
        {"symbol": "LOW", "qty": 30, "avg_cost": 250.0},
        {"symbol": "TJX", "qty": 60, "avg_cost": 110.0},
        {"symbol": "NKE", "qty": 80, "avg_cost": 78.0},
        {"symbol": "SBUX", "qty": 70, "avg_cost": 95.0},
        {"symbol": "FCX", "qty": 120, "avg_cost": 45.0},
        {"symbol": "NEM", "qty": 100, "avg_cost": 45.0},
        {"symbol": "APD", "qty": 25, "avg_cost": 280.0},
        {"symbol": "ECL", "qty": 30, "avg_cost": 235.0},
        {"symbol": "SHW", "qty": 15, "avg_cost": 350.0},
    ],
    "eval_us_mod_long": [
        {"symbol": "GE", "qty": 40, "avg_cost": 175.0},
        {"symbol": "RTX", "qty": 55, "avg_cost": 120.0},
        {"symbol": "LMT", "qty": 15, "avg_cost": 460.0},
        {"symbol": "DE", "qty": 18, "avg_cost": 400.0},
        {"symbol": "EMR", "qty": 60, "avg_cost": 115.0},
        {"symbol": "XOM", "qty": 55, "avg_cost": 110.0},
        {"symbol": "CVX", "qty": 35, "avg_cost": 160.0},
        {"symbol": "SLB", "qty": 100, "avg_cost": 48.0},
        {"symbol": "EOG", "qty": 50, "avg_cost": 125.0},
        {"symbol": "HAL", "qty": 150, "avg_cost": 35.0},
    ],
    # Aggressive users: high-growth, higher-beta
    "eval_us_agg_short": [
        {"symbol": "NVDA", "qty": 70, "avg_cost": 130.0},
        {"symbol": "TSLA", "qty": 30, "avg_cost": 250.0},
        {"symbol": "AMD", "qty": 50, "avg_cost": 155.0},
        {"symbol": "SHOP", "qty": 60, "avg_cost": 95.0},
        {"symbol": "SQ", "qty": 70, "avg_cost": 78.0},
        {"symbol": "PLTR", "qty": 200, "avg_cost": 25.0},
        {"symbol": "SNOW", "qty": 30, "avg_cost": 165.0},
        {"symbol": "CRWD", "qty": 18, "avg_cost": 350.0},
        {"symbol": "NET", "qty": 50, "avg_cost": 105.0},
        {"symbol": "DDOG", "qty": 40, "avg_cost": 125.0},
    ],
    "eval_us_agg_medium": [
        {"symbol": "MRNA", "qty": 50, "avg_cost": 110.0},
        {"symbol": "ISRG", "qty": 15, "avg_cost": 450.0},
        {"symbol": "DXCM", "qty": 60, "avg_cost": 80.0},
        {"symbol": "VEEV", "qty": 30, "avg_cost": 220.0},
        {"symbol": "ALGN", "qty": 25, "avg_cost": 280.0},
        {"symbol": "NVDA", "qty": 50, "avg_cost": 130.0},
        {"symbol": "AVGO", "qty": 35, "avg_cost": 185.0},
        {"symbol": "MELI", "qty": 4, "avg_cost": 1750.0},
        {"symbol": "SE", "qty": 50, "avg_cost": 80.0},
        {"symbol": "ABNB", "qty": 40, "avg_cost": 145.0},
    ],
    "eval_us_agg_long": [
        {"symbol": "FSLR", "qty": 30, "avg_cost": 220.0},
        {"symbol": "ENPH", "qty": 50, "avg_cost": 110.0},
        {"symbol": "ALB", "qty": 60, "avg_cost": 85.0},
        {"symbol": "MP", "qty": 200, "avg_cost": 18.0},
        {"symbol": "CLF", "qty": 300, "avg_cost": 15.0},
        {"symbol": "AA", "qty": 100, "avg_cost": 35.0},
        {"symbol": "CF", "qty": 60, "avg_cost": 80.0},
        {"symbol": "MOS", "qty": 120, "avg_cost": 48.0},
        {"symbol": "DVN", "qty": 100, "avg_cost": 45.0},
        {"symbol": "OXY", "qty": 80, "avg_cost": 55.0},
    ],
}


def seed_eval_portfolios(region: str = "us") -> dict[str, Any]:
    """Seed portfolio_positions for all 9 eval cohort users.

    Uses ON CONFLICT DO UPDATE for idempotency. Each user gets 10 positions
    (~$100k total) in symbols matching their risk profile and sector focus.
    Each eval user gets a unique account_id (``eval_<user_id>``) so that
    positions are isolated even when different users hold the same symbol.
    """
    import logging
    log = logging.getLogger(__name__)
    reg = (region or "us").strip().lower() or "us"
    engine = get_engine()
    is_sqlite = engine.dialect.name == "sqlite"
    now = datetime.now(timezone.utc).isoformat()

    users_seeded = 0
    positions_total = 0

    with engine.begin() as conn:
        for user_id, holdings in _EVAL_PORTFOLIOS.items():
            account_id = f"eval_{user_id}"
            for h in holdings:
                sym = h["symbol"]
                qty = h["qty"]
                avg_cost = h["avg_cost"]
                mkt_value = qty * avg_cost  # approximate

                if is_sqlite:
                    conn.execute(text("""
                        INSERT INTO portfolio_positions
                          (account_id, symbol, user_id, qty, avg_cost,
                           mkt_price, mkt_value, currency, updated_at, source)
                        VALUES (:aid, :sym, :uid, :qty, :avg_cost,
                                :mkt_price, :mkt_value, 'USD', :now, 'eval_seed')
                        ON CONFLICT(account_id, symbol) DO UPDATE SET
                          user_id = excluded.user_id,
                          qty = excluded.qty,
                          avg_cost = excluded.avg_cost,
                          mkt_price = excluded.mkt_price,
                          mkt_value = excluded.mkt_value,
                          updated_at = excluded.updated_at,
                          source = excluded.source
                    """), {
                        "aid": account_id, "sym": sym, "uid": user_id,
                        "qty": qty, "avg_cost": avg_cost,
                        "mkt_price": avg_cost, "mkt_value": mkt_value,
                        "now": now,
                    })
                else:
                    conn.execute(text("""
                        INSERT INTO portfolio_positions
                          (account_id, symbol, user_id, qty, avg_cost,
                           mkt_price, mkt_value, currency, updated_at, source)
                        VALUES (:aid, :sym, :uid, :qty, :avg_cost,
                                :mkt_price, :mkt_value, 'USD', now(), 'eval_seed')
                        ON CONFLICT(account_id, symbol) DO UPDATE SET
                          user_id = EXCLUDED.user_id,
                          qty = EXCLUDED.qty,
                          avg_cost = EXCLUDED.avg_cost,
                          mkt_price = EXCLUDED.mkt_price,
                          mkt_value = EXCLUDED.mkt_value,
                          updated_at = now(),
                          source = EXCLUDED.source
                    """), {
                        "aid": account_id, "sym": sym, "uid": user_id,
                        "qty": qty, "avg_cost": avg_cost,
                        "mkt_price": avg_cost, "mkt_value": mkt_value,
                    })
                positions_total += 1
            users_seeded += 1

    log.info("seed_eval_portfolios: %d users, %d positions", users_seeded, positions_total)
    return {
        "ok": True,
        "region": reg,
        "users_seeded": users_seeded,
        "positions_total": positions_total,
    }


def ensure_eval_cohort_ready(region: str = "us") -> dict[str, Any]:
    """Provision eval cohort users AND seed their portfolios.

    Safe to call repeatedly — all operations are idempotent.
    """
    import logging
    log = logging.getLogger(__name__)
    try:
        prov = provision_eval_cohort(region=region)
        seed = seed_eval_portfolios(region=region)
        return {
            "ok": True,
            "provision": prov,
            "seed": seed,
        }
    except Exception as e:
        log.exception("ensure_eval_cohort_ready failed: %s", e)
        return {"ok": False, "error": str(e)}
