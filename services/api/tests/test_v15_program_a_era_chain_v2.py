from datetime import date

import pytest

from app.fund_policy.v15_program_a_era_chain_v2 import EraInstrument, audit_origins, instrument_at


def item(sleeve: str, name: str, start: str, grade: str = "ERA_INVESTABLE") -> EraInstrument:
    return EraInstrument(sleeve, name, date.fromisoformat(start), grade, "monthly_total_return")


def test_era_chain_uses_only_products_available_at_origin():
    equity = (
        item("equity", "SPY_EFA_RENORMALIZED", "2001-08-31"),
        item("equity", "SPY_EFA_EEM_55_35_10", "2003-05-01"),
        item("equity", "CURRENT_GLOBAL_EQUITY", "2011-05-16", "EXACT_PRODUCT"),
    )
    assert instrument_at(equity, date(2002, 1, 1)).instrument_id == "SPY_EFA_RENORMALIZED"
    assert instrument_at(equity, date(2007, 1, 1)).instrument_id == "SPY_EFA_EEM_55_35_10"
    assert instrument_at(equity, date(2012, 1, 1)).instrument_id == "CURRENT_GLOBAL_EQUITY"


def test_all_six_sleeves_are_available_at_2002_origin_with_era_chain():
    chains = {
        "equity": (item("equity", "SPY_EFA_RENORMALIZED", "2001-08-31"),),
        "nominal": (item("nominal", "DIRECT_EUR_SOVEREIGN_MODEL", "1999-01-01"),),
        "linker": (item("linker", "DIRECT_OAT_EURO_I_MODEL", "2001-10-25"),),
        "gold": (item("gold", "ALLOCATED_GOLD_EUR_PROXY", "1960-01-01", "RESEARCH_PROXY"),),
        "commodities": (item("commodities", "COLLATERALIZED_FUTURES_PROXY", "1991-04-11", "RESEARCH_PROXY"),),
        "cash": (item("cash", "EONIA_COMPOUNDED", "1999-01-04"),),
    }
    result = audit_origins((2002, 2007, 2012, 2017, 2022), chains)
    assert all(row["complete"] for row in result)
    assert result[0]["minimum_grade"] == "RESEARCH_PROXY"


def test_chain_rejects_lookahead_and_malformed_lineage():
    future_only = (item("gold", "CURRENT_GOLD_ETC", "2011-04-08", "EXACT_PRODUCT"),)
    with pytest.raises(ValueError, match="no era-available"):
        instrument_at(future_only, date(2002, 1, 1))
    with pytest.raises(ValueError, match="ascending"):
        instrument_at(
            (
                item("gold", "later", "2011-01-01"),
                item("gold", "earlier", "2001-01-01"),
            ),
            date(2012, 1, 1),
        )
