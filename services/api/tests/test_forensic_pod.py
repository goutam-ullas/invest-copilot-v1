"""Forensic accruals pod signal — PIT bounding + accruals math, via a minimal SQLite company_facts.
See app/evals/forensic_pod.py."""
import pytest
from sqlalchemy import create_engine, text

from app.evals import forensic_pod as fp


@pytest.fixture
def conn():
    eng = create_engine("sqlite:///:memory:")
    c = eng.connect()
    c.execute(text("CREATE TABLE company_facts (symbol TEXT, concept TEXT, value REAL, period_end TEXT, "
                   "fy INTEGER, fp TEXT, form TEXT, filed TEXT)"))

    def ins(sym, concept, value, period_end, filed):
        c.execute(text("INSERT INTO company_facts (symbol, concept, value, period_end, fp, form, filed) "
                       "VALUES (:s,:c,:v,:pe,'FY','10-K',:f)"),
                  {"s": sym, "c": concept, "v": value, "pe": period_end, "f": filed})
    # LOWACC: cash-backed (ni ~= cfo) -> low accruals -> HIGH (long) score
    ins("LOWACC", "NetIncomeLoss", 100, "2023-12-31", "2024-02-15")
    ins("LOWACC", "NetCashProvidedByUsedInOperatingActivities", 98, "2023-12-31", "2024-02-15")
    ins("LOWACC", "Assets", 1000, "2023-12-31", "2024-02-15")
    ins("LOWACC", "Assets", 1000, "2022-12-31", "2023-02-15")
    # HIGHACC: earnings far above cash flow -> high accruals -> LOW (short) score
    ins("HIGHACC", "NetIncomeLoss", 200, "2023-12-31", "2024-02-15")
    ins("HIGHACC", "NetCashProvidedByUsedInOperatingActivities", 50, "2023-12-31", "2024-02-15")
    ins("HIGHACC", "Assets", 1000, "2023-12-31", "2024-02-15")
    ins("HIGHACC", "Assets", 1000, "2022-12-31", "2023-02-15")
    c.commit()
    return c


def test_accruals_score_sign(conn):
    s_low = fp.forensic_score(conn, "LOWACC", "2024-06-30")
    s_high = fp.forensic_score(conn, "HIGHACC", "2024-06-30")
    assert s_low is not None and s_high is not None
    # score = -(ni-cfo)/avg_assets ; LOWACC accr=(100-98)/1000=0.002 -> -0.002 ; HIGHACC=(200-50)/1000=0.15 -> -0.15
    assert abs(s_low - (-0.002)) < 1e-9
    assert abs(s_high - (-0.15)) < 1e-9
    assert s_low > s_high, "low-accrual (cash-backed) earner ranks above high-accrual"


def test_pit_excludes_unfiled_facts(conn):
    # anchor BEFORE the 2024-02-15 filing -> facts not yet public -> no score
    assert fp.forensic_score(conn, "LOWACC", "2024-01-01") is None


def test_missing_facts_returns_none(conn):
    conn.execute(text("INSERT INTO company_facts (symbol, concept, value, period_end, fp, form, filed) "
                      "VALUES ('NOASSETS','NetIncomeLoss',10,'2023-12-31','FY','10-K','2024-02-15')"))
    conn.commit()
    assert fp.forensic_score(conn, "NOASSETS", "2024-06-30") is None   # only 1 concept, no assets


def test_forensic_scores_cross_section(conn):
    sc = fp.forensic_scores(conn, "2024-06-30", ["LOWACC", "HIGHACC", "MISSING"])
    assert set(sc) == {"LOWACC", "HIGHACC"}
