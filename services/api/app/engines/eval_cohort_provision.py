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
