# app/engines/income_projections.py
"""
Income projection engine — compute projected annual income from
bond ETF yields + equity dividends for user's portfolio.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

INCOME_PROJECTIONS_ENABLED = os.getenv("INCOME_PROJECTIONS_ENABLED", "1").lower() in ("1", "true", "yes")


def compute_income_projections(
    user_id: str,
    account_id: str | None = None,
    account_type: str | None = None,
    tax_residence: str = "US",
    citizenship: str = "US",
) -> dict:
    """
    Compute projected annual income from all held positions.
    Uses dividend_yield from etf_reference/etf_analysis for bond ETFs,
    and consensus dividend data for equities.
    Now account-type aware: computes after-tax income for taxable accounts.
    Returns {"ok": True, "projections": {...}}.
    """
    if not INCOME_PROJECTIONS_ENABLED:
        return {"ok": True, "skipped": True, "reason": "income_projections_disabled"}
    try:
        eng = get_engine()
        with eng.connect() as conn:
            acct_filter = "AND p.account_id = :acct" if account_id else ""
            positions = conn.execute(text(f"""
                SELECT p.symbol, p.qty, p.avg_cost, p.mkt_price, p.mkt_value,
                       COALESCE(er.dividend_yield, ea.dividend_yield) AS div_yield,
                       COALESCE(er.asset_class, ea.asset_class, 'equity') AS asset_class,
                       er.name AS etf_name
                FROM portfolio_positions p
                LEFT JOIN etf_reference er ON er.symbol = p.symbol
                LEFT JOIN etf_analysis ea ON ea.symbol = p.symbol
                WHERE p.user_id = :uid
                  {acct_filter}
                  AND COALESCE(p.qty, 0) > 0
                ORDER BY p.mkt_value DESC
            """), {"uid": user_id, **({"acct": account_id} if account_id else {})}).fetchall()

            items: list[dict] = []
            total_income = 0.0
            total_value = 0.0
            bond_income = 0.0
            equity_income = 0.0
            total_cost_basis = 0.0

            for row in positions:
                m = dict(row._mapping)
                mv = m["mkt_value"] or 0
                div_yield = m["div_yield"]
                ac = (m["asset_class"] or "equity").lower()
                avg_cost = m["avg_cost"] or 0
                qty = m["qty"] or 0

                annual_income = 0.0
                if div_yield and div_yield > 0 and mv > 0:
                    # div_yield from DB is typically stored as decimal (0.04 = 4%)
                    # Some sources store as percentage (4.0 = 4%)
                    # Normalize: if > 1, it's percentage; if < 1, it's decimal
                    dy = div_yield if div_yield < 1 else div_yield / 100
                    annual_income = round(mv * dy, 2)

                total_value += mv
                total_income += annual_income
                total_cost_basis += avg_cost * qty

                if ac == "fixed_income":
                    bond_income += annual_income
                else:
                    equity_income += annual_income

                if annual_income > 0:
                    items.append({
                        "symbol": m["symbol"],
                        "name": m["etf_name"],
                        "asset_class": ac,
                        "market_value": round(mv, 2),
                        "dividend_yield": round((div_yield if div_yield < 1 else div_yield / 100) * 100, 2) if div_yield else 0,
                        "annual_income": annual_income,
                        "monthly_income": round(annual_income / 12, 2),
                        "quarterly_income": round(annual_income / 4, 2),
                    })

            # Sort by income contribution
            items.sort(key=lambda x: x["annual_income"], reverse=True)

            portfolio_yield = round((total_income / total_value * 100), 2) if total_value > 0 else 0
            yield_on_cost = round((total_income / total_cost_basis * 100), 2) if total_cost_basis > 0 else 0

            # Compute after-tax income based on account type
            tax_classification = "taxable"
            after_tax_income = total_income
            tax_note = None

            if account_type:
                try:
                    from .account_type_utils import get_tax_classification, ACCOUNT_TYPE_LABELS
                    tax_classification = get_tax_classification(account_type, tax_residence, citizenship)
                    label = ACCOUNT_TYPE_LABELS.get(account_type, account_type)

                    if tax_classification == "tax_free":
                        after_tax_income = total_income
                        tax_note = f"Dividends in {label} are tax-free."
                    elif tax_classification == "tax_deferred":
                        after_tax_income = total_income  # No current tax; taxed on withdrawal
                        tax_note = f"Dividends in {label} reinvest tax-deferred. Taxed as ordinary income on withdrawal."
                    elif tax_classification == "taxable":
                        # Apply approximate dividend tax
                        try:
                            from .tax_engine import get_tax_config
                            cfg = get_tax_config(user_id)
                            from .account_type_utils import _residence_region
                            region = _residence_region(tax_residence)
                            if region == "US":
                                # Qualified dividends taxed at LTCG rate
                                div_rate = cfg.get("ltcg_rate") or 0.15
                                state_rate = cfg.get("state_rate") or 0
                                after_tax_income = total_income * (1 - div_rate - state_rate)
                                tax_note = f"Estimated after-tax (qualified div rate {int(div_rate * 100)}% + state)."
                            elif region == "UK":
                                # UK dividend allowance £1,000, then basic/higher
                                allowance = 1000
                                taxable_divs = max(0, total_income - allowance)
                                higher_rate = cfg.get("uk_higher_rate") or 0.3375
                                after_tax_income = total_income - (taxable_divs * higher_rate)
                                tax_note = f"UK dividend allowance £1,000 applied. Higher rate {int(higher_rate * 100)}%."
                            else:
                                after_tax_income = total_income * 0.75  # ~25% generic estimate
                                tax_note = "Estimated ~25% dividend tax (generic EU estimate). Consult local professional."
                        except Exception:
                            after_tax_income = total_income * 0.80  # ~20% fallback
                            tax_note = "Approximate after-tax estimate."
                except Exception:
                    pass

            projections = {
                "annual_income": round(total_income, 2),
                "monthly_income": round(total_income / 12, 2),
                "quarterly_income": round(total_income / 4, 2),
                "portfolio_yield_pct": portfolio_yield,
                "yield_on_cost_pct": yield_on_cost,
                "total_portfolio_value": round(total_value, 2),
                "bond_income": round(bond_income, 2),
                "equity_income": round(equity_income, 2),
                "positions": items,
                "position_count": len(items),
                "after_tax_annual_income": round(after_tax_income, 2),
                "after_tax_monthly_income": round(after_tax_income / 12, 2),
                "tax_classification": tax_classification,
            }
            if tax_note:
                projections["tax_note"] = tax_note

            return {"ok": True, "projections": projections}
    except Exception as e:
        log.exception("compute_income_projections(%s) failed: %s", user_id, e)
        return {"ok": False, "error": str(e)}
