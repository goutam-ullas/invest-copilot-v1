"""Revenue must be read from whichever tag runs latest, not whichever comes first.

`_fetch_concept` returns the first concept in its priority list that has any
rows and never looks at the rest. Revenue concepts are alternative TAGS for the
same quantity, and ASC 606 moved many filers from `Revenues` to
`RevenueFromContractWithCustomer*` partway through their history — so
first-match-wins reads the abandoned tag forever. In production CMCSA's DCF was
built on revenue ending 2023-12-31 while 2025-12-31 sat in the same table.

The order still encodes PRIORITY for tiered lists — operating income puts a
true `OperatingIncomeLoss` ahead of an EBT proxy, and `_which_concept_matched`
reads that order to decide whether the interest add-back fires. A fresher EBT is
not a better operating income. Hence opt-in rather than default.
"""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.engines.forward_model import _fetch_concept


@pytest.fixture
def conn(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'fc.db'}")
    c = eng.connect()
    c.execute(text("""
        CREATE TABLE company_facts (
          id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, concept TEXT,
          unit TEXT, value REAL, period_end TEXT, fy INTEGER, fp TEXT,
          form TEXT, filed TEXT)"""))
    # The production shape: an abandoned tag first, the live one second.
    for pe, v in [("2022-12-31", 100e9), ("2023-12-31", 110e9)]:
        c.execute(text("INSERT INTO company_facts (symbol,concept,unit,value,period_end,fy,fp,form,filed)"
                       " VALUES ('CMCSA','Revenues','USD',:v,:pe,2023,'FY','10-K',:pe)"),
                  {"v": v, "pe": pe})
    for pe, v in [("2024-12-31", 121e9), ("2025-12-31", 124e9)]:
        c.execute(text("INSERT INTO company_facts (symbol,concept,unit,value,period_end,fy,fp,form,filed)"
                       " VALUES ('CMCSA','RevenueFromContractWithCustomerExcludingAssessedTax',"
                       "'USD',:v,:pe,2025,'FY','10-K',:pe)"), {"v": v, "pe": pe})
    c.commit()
    yield c
    c.close()


CONCEPTS = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"]


def test_default_is_unchanged_first_match_wins(conn):
    """Byte-identical behaviour when the flag is off, so tiered lists that rely
    on priority ordering are untouched."""
    rows = _fetch_concept("CMCSA", conn, CONCEPTS)
    assert max(pe for pe, _ in rows) == "2023-12-31"


def test_prefer_freshest_reads_the_live_tag(conn):
    rows = _fetch_concept("CMCSA", conn, CONCEPTS, prefer_freshest=True)
    assert max(pe for pe, _ in rows) == "2025-12-31"
    assert dict(rows)["2025-12-31"] == pytest.approx(124e9)


def test_it_does_not_stitch_two_tags_together(conn):
    """One concept's series, whole. Splicing tags would invent a growth rate
    across a definitional change rather than measuring one."""
    rows = _fetch_concept("CMCSA", conn, CONCEPTS, prefer_freshest=True)
    assert "2023-12-31" not in dict(rows), "series mixes the abandoned tag with the live one"


def test_priority_still_breaks_ties_at_equal_freshness(conn):
    conn.execute(text("INSERT INTO company_facts (symbol,concept,unit,value,period_end,fy,fp,form,filed)"
                      " VALUES ('TIE','Revenues','USD',50e9,'2025-12-31',2025,'FY','10-K','2025-12-31')"))
    conn.execute(text("INSERT INTO company_facts (symbol,concept,unit,value,period_end,fy,fp,form,filed)"
                      " VALUES ('TIE','RevenueFromContractWithCustomerExcludingAssessedTax',"
                      "'USD',99e9,'2025-12-31',2025,'FY','10-K','2025-12-31')"))
    conn.commit()
    rows = _fetch_concept("TIE", conn, CONCEPTS, prefer_freshest=True)
    assert dict(rows)["2025-12-31"] == pytest.approx(50e9), "tie should keep the higher-priority tag"


def test_extract_historical_opts_revenue_in():
    """The fix only matters if the DCF's own revenue read uses it."""
    import inspect
    from app.engines import forward_model
    src = inspect.getsource(forward_model._extract_historical)
    assert "prefer_freshest=True" in src


def test_operating_income_is_left_on_priority():
    """A fresher EBT proxy is not a better operating income, and
    _which_concept_matched reads the priority order to decide the add-back."""
    import inspect
    from app.engines import forward_model
    src = inspect.getsource(forward_model._extract_historical)
    i = src.find('_CONCEPT_MAP["operating_income"]')
    assert i > 0
    assert "prefer_freshest" not in src[i:i + 240], \
        "operating income must stay on priority order"
