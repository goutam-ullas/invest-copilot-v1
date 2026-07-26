"""Options-flow pod scoring — call-heavy ranks high (-z put/call). SQLite fixture. See app/evals/options_pod.py."""
import pytest
from sqlalchemy import create_engine, text

from app.evals import options_pod as op


@pytest.fixture
def conn():
    op._PANEL_CACHE.clear()          # module-level panel cache -> reset per test for isolation
    eng = create_engine("sqlite:///:memory:")
    c = eng.connect()
    c.execute(text("CREATE TABLE options_day_signals (underlying TEXT, ts TEXT, call_volume INTEGER, "
                   "put_volume INTEGER, total_volume INTEGER, n_call INTEGER, n_put INTEGER)"))

    def ins(u, ts, call, put):
        c.execute(text("INSERT INTO options_day_signals VALUES (:u,:t,:c,:p,:tot,0,0)"),
                  {"u": u, "t": ts, "c": call, "p": put, "tot": call + put})
    # 2025-03: CALLHVY very call-heavy (pc 0.2), PUTHVY put-heavy (pc 3.0), MID neutral (pc 1.0)
    ins("CALLHVY", "2025-03-05", 1000, 200)
    ins("PUTHVY", "2025-03-05", 200, 600)
    ins("MID", "2025-03-05", 500, 500)
    ins("ILLIQ", "2025-03-05", 50, 50)         # < MIN_MONTH_VOLUME -> dropped
    c.commit()
    return c


def test_call_heavy_ranks_high(conn):
    sc = op.options_scores(conn, "2025-03-15")
    assert set(sc) == {"CALLHVY", "PUTHVY", "MID"}, "illiquid name dropped"
    # -z(put/call): CALLHVY (low pc) highest, PUTHVY (high pc) lowest
    assert sc["CALLHVY"] > sc["MID"] > sc["PUTHVY"]


def test_pit_falls_back_to_latest_month(conn):
    # anchor after the data month -> uses the latest available month's flow
    sc = op.options_scores(conn, "2025-06-15")
    assert sc and sc["CALLHVY"] > sc["PUTHVY"]


def test_too_few_names_empty(conn):
    conn.execute(text("DELETE FROM options_day_signals WHERE underlying IN ('PUTHVY','MID')"))
    conn.commit()
    assert op.options_scores(conn, "2025-03-15") == {}   # < 3 names
