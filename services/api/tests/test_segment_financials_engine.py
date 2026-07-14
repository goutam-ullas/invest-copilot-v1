import pytest
from sqlalchemy import create_engine, text

from app.engines import segment_financials_engine as sfe
from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'seg_fin.db'}")
    run_migrations(engine=eng)
    return eng


def test_normalize_rows_scales_and_filters_non_segments():
    raw = {
        "unit_scale": 1000000,
        "period_ends": ["2024-01-28", "2023-01-29"],
        "segments": [
            {"name": "Compute & Networking", "revenue": [47405, 15068],
             "operating_income": [32016, 5083]},
            {"name": "Graphics", "revenue": [13517, 11906],
             "operating_income": [5846, 4552]},
            # these must be dropped
            {"name": "Consolidated", "revenue": [60922, 26974], "operating_income": [1]},
            {"name": "Reconciling Items", "revenue": [0], "operating_income": [0]},
        ],
    }
    rows = sfe._normalize_rows(raw, filing={"accession_no": "0001-24-01", "filed": "2024-02-21"})
    names = {r["segment_name"] for r in rows}
    assert names == {"Compute & Networking", "Graphics"}
    cn_2024 = next(r for r in rows if r["segment_name"] == "Compute & Networking"
                   and r["period_end"] == "2024-01-28")
    assert cn_2024["revenue"] == pytest.approx(47405e6)
    assert cn_2024["operating_income"] == pytest.approx(32016e6)
    assert cn_2024["fy"] == 2024


def test_to_float_and_iso_period_edge_cases():
    assert sfe._to_float("(2,656)") == pytest.approx(-2656.0)
    assert sfe._to_float("$1,234.5") == pytest.approx(1234.5)
    assert sfe._to_float("—") is None
    assert sfe._iso_period("2026-01-25") == "2026-01-25"
    assert sfe._iso_period("Jan. 25, 2026") == "2026-01-25"
    assert sfe._iso_period(None) is None


def test_get_segment_financials_asof_is_leak_proof(db_engine):
    with db_engine.begin() as conn:
        # An older filing (filed 2023-02) and a newer one (filed 2024-02).
        conn.execute(text("""
            INSERT INTO company_segment_financials
              (symbol, region, period_end, segment_name, revenue, operating_income,
               fy, fp, accession_no, filed, source)
            VALUES
              ('AMZN','us','2022-12-31','AWS', 80e9, 22e9, 2022,'FY','a1','2023-02-03','sec_rfile'),
              ('AMZN','us','2022-12-31','North America', 315e9, -2e9, 2022,'FY','a1','2023-02-03','sec_rfile'),
              ('AMZN','us','2023-12-31','AWS', 90e9, 24e9, 2023,'FY','a2','2024-02-02','sec_rfile'),
              ('AMZN','us','2023-12-31','North America', 352e9, 14e9, 2023,'FY','a2','2024-02-02','sec_rfile')
        """))
    with db_engine.connect() as conn:
        # Anchor before the 2024 filing -> must use the 2023 filing's FY2022 mix.
        segs = sfe.get_segment_financials_asof(conn, symbol="AMZN", anchor="2024-01-02")
    names = {s["name"]: s for s in segs}
    assert set(names) == {"AWS", "North America"}
    assert names["AWS"]["revenue"] == pytest.approx(80e9)
    assert names["AWS"]["operating_margin"] == pytest.approx(22e9 / 80e9, abs=1e-3)
    # fractions normalise over the segment set
    assert abs(sum(s["fraction"] for s in segs) - 1.0) < 1e-6


def test_get_segment_financials_asof_uses_latest_available_filing(db_engine):
    with db_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO company_segment_financials
              (symbol, region, period_end, segment_name, revenue, operating_income,
               fy, fp, accession_no, filed, source)
            VALUES
              ('AMZN','us','2022-12-31','AWS', 80e9, 22e9, 2022,'FY','a1','2023-02-03','sec_rfile'),
              ('AMZN','us','2022-12-31','North America', 315e9, -2e9, 2022,'FY','a1','2023-02-03','sec_rfile'),
              ('AMZN','us','2023-12-31','AWS', 90e9, 24e9, 2023,'FY','a2','2024-02-02','sec_rfile'),
              ('AMZN','us','2023-12-31','North America', 352e9, 14e9, 2023,'FY','a2','2024-02-02','sec_rfile')
        """))
    with db_engine.connect() as conn:
        segs = sfe.get_segment_financials_asof(conn, symbol="AMZN", anchor="2025-01-02")
    names = {s["name"]: s for s in segs}
    assert names["AWS"]["revenue"] == pytest.approx(90e9)  # FY2023 from the 2024 filing
