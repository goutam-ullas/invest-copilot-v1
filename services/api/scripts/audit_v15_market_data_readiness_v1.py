#!/usr/bin/env python3
"""Read-only V15 candidate data inventory; performs no provider calls or writes."""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "docs/fund/v15-program-b-market-data-readiness-v1-2026-08-21.json"

SYMBOL_ROLES = {
    "SPY": "us_equity_control_proxy",
    "EFA": "developed_ex_us_equity_proxy",
    "EEM": "emerging_equity_proxy",
    "IEF": "us_intermediate_sovereign_proxy",
    "TLT": "us_long_sovereign_proxy",
    "LQD": "us_investment_grade_credit_proxy",
    "HYG": "us_high_yield_credit_proxy",
    "VNQ": "us_listed_property_proxy",
    "DBC": "us_broad_commodity_proxy",
    "GLD": "us_gold_proxy",
    "CBE3.L": "exact_short_eur_sovereign_candidate",
    "IGLE.AS": "exact_eur_hedged_global_sovereign_candidate",
    "IEAA.L": "exact_eur_investment_grade_credit_candidate",
    "HIGH.AS": "exact_eur_high_yield_candidate",
    "EMBE.L": "exact_eur_hedged_em_debt_candidate",
    "INFR.L": "exact_listed_infrastructure_candidate",
    "IWDP.L": "exact_listed_property_candidate",
}


def database_url() -> str:
    from dotenv import dotenv_values

    env = dotenv_values(ROOT / "services/.env")
    value = env.get("DATABASE_URL") or env.get("NEON_CONN_STR")
    if not value:
        raise RuntimeError("owner-controlled Neon connection is unavailable")
    return str(value)


def main() -> int:
    from sqlalchemy import create_engine, text

    symbols = sorted(SYMBOL_ROLES)
    engine = create_engine(database_url(), pool_pre_ping=True)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text("SET TRANSACTION READ ONLY"))
            rows = connection.execute(text("""
                SELECT upper(symbol) AS symbol,
                       count(*) AS physical_rows,
                       count(close_tr) AS total_return_rows,
                       min(ts) AS first_date,
                       max(ts) AS last_date,
                       string_agg(DISTINCT source, ',' ORDER BY source) AS sources
                FROM market_price_daily
                WHERE upper(symbol) = ANY(:symbols)
                GROUP BY upper(symbol)
                ORDER BY upper(symbol)
            """), {"symbols": symbols}).mappings().all()
        finally:
            transaction.rollback()
    found = {str(row["symbol"]): dict(row) for row in rows}
    coverage = []
    for symbol in symbols:
        row = found.get(symbol)
        physical = int(row["physical_rows"]) if row else 0
        total_return = int(row["total_return_rows"]) if row else 0
        coverage.append({
            "symbol": symbol,
            "role": SYMBOL_ROLES[symbol],
            "physical_rows": physical,
            "total_return_rows": total_return,
            "first_date": str(row["first_date"])[:10] if row and row["first_date"] else None,
            "last_date": str(row["last_date"])[:10] if row and row["last_date"] else None,
            "sources": str(row["sources"]).split(",") if row and row["sources"] else [],
            "readiness": (
                "TOTAL_RETURN_PROXY_PRESENT" if total_return >= 252
                else "INSUFFICIENT_TOTAL_RETURN_ROWS" if physical
                else "ABSENT"
            ),
        })
    payload = {
        "schema_version": "1.0",
        "artifact": "v15_program_b_market_data_readiness_v1",
        "status": "READ_ONLY_LOCAL_INVENTORY_COMPLETE",
        "coverage": coverage,
        "interpretation": {
            "proxy_data_can_support_cheap_role_falsification": True,
            "proxy_data_can_admit_exact_ucits_product": False,
            "close_only_rows_are_total_return": False,
            "missing_exact_products_require_new_data": True,
        },
        "controls": {
            "database_transaction": "READ_ONLY_ROLLED_BACK",
            "provider_calls": False,
            "database_writes": False,
            "observation_values_emitted": False,
            "portfolio_authority": False,
        },
    }
    OUT.write_text(json.dumps(payload, indent=2, default=str, sort_keys=True) + "\n")
    print(json.dumps({
        "symbols": len(coverage),
        "total_return_ready": sum(row["readiness"] == "TOTAL_RETURN_PROXY_PRESENT" for row in coverage),
        "present_but_insufficient": sum(row["readiness"] == "INSUFFICIENT_TOTAL_RETURN_ROWS" for row in coverage),
        "absent": sum(row["readiness"] == "ABSENT" for row in coverage),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
