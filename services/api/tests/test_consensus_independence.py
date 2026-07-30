"""Tests for consensus_independence — the "are we actually a second opinion?" gate."""
from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations

_ANALYST_RESEARCH_DDL = """
CREATE TABLE IF NOT EXISTS analyst_research (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_ts TEXT, symbol TEXT NOT NULL, region TEXT, view TEXT,
  conviction INTEGER, model_version TEXT, price_snapshot TEXT,
  target_range TEXT, upside_pct REAL
)
"""


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'ci.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        c.execute(text(_ANALYST_RESEARCH_DDL))
    return eng


def _row(conn, symbol, mv, target, spot, view="NEUTRAL", run_ts="2026-07-30T00:00:00+00:00"):
    # LA/hybrid rows use target_base; expectations-engine rows use base.
    tr = ({"target_base": target} if mv != "expectations_engine:v1" else {"base": target})
    conn.execute(text(
        "INSERT INTO analyst_research (run_ts, symbol, region, view, model_version, "
        "price_snapshot, target_range) VALUES (:t,:s,'us',:v,:mv,:ps,:tr)"
    ), {"t": run_ts, "s": symbol, "v": view, "mv": mv,
        "ps": json.dumps({"price": spot}), "tr": json.dumps(tr)})


def _patch_street(monkeypatch, mapping):
    """Stub the DB-only consensus accessor."""
    import app.engines.consensus_engine as ce
    monkeypatch.setattr(
        ce, "get_guarded_consensus_target",
        lambda symbol, conn=None, prefer_live=True: (
            {"mean": mapping[symbol], "source": "test"} if symbol in mapping else None
        ),
    )


# ---------------------------------------------------------------------------
# parsing both persisted target shapes
# ---------------------------------------------------------------------------

def test_target_base_reads_both_shapes():
    from app.engines.consensus_independence import _target_base

    assert _target_base({"target_base": 120.0}) == 120.0     # LA / hybrid
    assert _target_base({"base": 95.5}) == 95.5              # expectations engine
    assert _target_base('{"target_base": 80}') == 80.0       # json string
    assert _target_base({"low": 1, "high": 2}) is None       # no base -> unusable
    assert _target_base(None) is None


def test_spearman_basics():
    from app.engines.consensus_independence import _spearman

    assert _spearman([1, 2, 3, 4], [1, 2, 3, 4]) == pytest.approx(1.0)
    assert _spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert _spearman([1, 1, 1, 1], [1, 2, 3, 4]) is None     # no variance
    assert _spearman([1, 2], [2, 1]) is None                 # too few points


# ---------------------------------------------------------------------------
# the gate
# ---------------------------------------------------------------------------

def test_gate_rejects_independence_when_we_track_consensus(db_engine, monkeypatch):
    """Targets sitting on top of the Street's, ranked identically -> the second
    opinion adds nothing and the gate must say so."""
    monkeypatch.setattr("app.engines.consensus_independence.get_engine", lambda: db_engine)
    from app.engines.consensus_independence import measure_consensus_independence

    street = {}
    with db_engine.connect() as conn:
        for i in range(25):
            sym, spot = f"S{i}", 100.0
            # our target is ~1% off the Street's and ordered the same way
            street_t = 100.0 + i
            _row(conn, sym, "lead_analyst:v1", street_t * 1.01, spot)
            street[sym] = street_t
        conn.commit()
    _patch_street(monkeypatch, street)

    r = measure_consensus_independence()
    assert r["ok"] is True
    assert r["n_symbols"] == 25
    assert r["spearman_rho"] == pytest.approx(1.0, abs=0.01)
    assert r["median_abs_rel_diff"] < 0.05
    assert r["gate"]["verdict"] == "not_independent"


def test_gate_affirms_independence_when_ordering_diverges(db_engine, monkeypatch):
    """An inverted ordering vs the Street is genuine independence."""
    monkeypatch.setattr("app.engines.consensus_independence.get_engine", lambda: db_engine)
    from app.engines.consensus_independence import measure_consensus_independence

    street = {}
    with db_engine.connect() as conn:
        for i in range(25):
            sym, spot = f"S{i}", 100.0
            street_t = 100.0 + i          # Street likes high i
            our_t = 130.0 - i             # we like low i
            _row(conn, sym, "lead_analyst:v1", our_t, spot)
            street[sym] = street_t
        conn.commit()
    _patch_street(monkeypatch, street)

    r = measure_consensus_independence()
    assert r["spearman_rho"] < 0.0
    assert r["gate"]["verdict"] == "independent"


def test_small_sample_is_inconclusive_not_a_pass(db_engine, monkeypatch):
    """Below MIN_SAMPLE the answer is 'we don't know', never 'independent'."""
    monkeypatch.setattr("app.engines.consensus_independence.get_engine", lambda: db_engine)
    from app.engines.consensus_independence import measure_consensus_independence

    street = {}
    with db_engine.connect() as conn:
        for i in range(5):
            _row(conn, f"S{i}", "lead_analyst:v1", 130.0 - i, 100.0)
            street[f"S{i}"] = 100.0 + i
        conn.commit()
    _patch_street(monkeypatch, street)

    r = measure_consensus_independence()
    assert r["n_symbols"] == 5
    assert r["gate"]["verdict"] == "inconclusive"


def test_direction_disagreement_uses_a_deadband(db_engine, monkeypatch):
    """Targets a hair either side of spot must not be scored as a disagreement."""
    monkeypatch.setattr("app.engines.consensus_independence.get_engine", lambda: db_engine)
    from app.engines.consensus_independence import measure_consensus_independence

    street = {}
    with db_engine.connect() as conn:
        # ours +0.5%, Street -0.5%: opposite signs but both inside the deadband
        for i in range(21):
            _row(conn, f"S{i}", "lead_analyst:v1", 100.5, 100.0)
            street[f"S{i}"] = 99.5
        conn.commit()
    _patch_street(monkeypatch, street)

    r = measure_consensus_independence()
    assert r["pct_direction_disagree"] == 0.0


def test_etf_rows_are_excluded_and_measurement_persists(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.consensus_independence.get_engine", lambda: db_engine)
    from app.engines.consensus_independence import measure_consensus_independence

    street = {}
    with db_engine.connect() as conn:
        for i in range(22):
            _row(conn, f"S{i}", "lead_analyst:v1", 120.0 - i, 100.0)
            street[f"S{i}"] = 100.0 + i
        _row(conn, "SPY", "etf_verdict_rule_v1", 500.0, 480.0)
        street["SPY"] = 490.0
        conn.commit()
    _patch_street(monkeypatch, street)

    r = measure_consensus_independence()
    assert "SPY" not in [p["symbol"] for p in r["per_symbol"]]
    assert "etf_verdict_rule_v1" not in r["by_model_version"]

    with db_engine.connect() as conn:
        row = conn.execute(text(
            "SELECT n_symbols, spearman_rho, gate_verdict, gate_rho_max FROM consensus_independence"
        )).fetchone()
    assert row[0] == r["n_symbols"]
    assert row[2] == r["gate"]["verdict"]
    assert row[3] == r["gate"]["rho_max"]      # gate stored WITH the reading


def test_mixed_engine_shapes_are_both_counted(db_engine, monkeypatch):
    """A reader that understands only one target shape would silently halve the
    universe — assert both engines contribute."""
    monkeypatch.setattr("app.engines.consensus_independence.get_engine", lambda: db_engine)
    from app.engines.consensus_independence import measure_consensus_independence

    street = {}
    with db_engine.connect() as conn:
        for i in range(11):
            _row(conn, f"L{i}", "lead_analyst:v1", 120.0 - i, 100.0)
            street[f"L{i}"] = 100.0 + i
        for i in range(11):
            _row(conn, f"X{i}", "expectations_engine:v1", 118.0 - i, 100.0)
            street[f"X{i}"] = 101.0 + i
        conn.commit()
    _patch_street(monkeypatch, street)

    r = measure_consensus_independence()
    assert r["by_model_version"].get("lead_analyst:v1") == 11
    assert r["by_model_version"].get("expectations_engine:v1") == 11
