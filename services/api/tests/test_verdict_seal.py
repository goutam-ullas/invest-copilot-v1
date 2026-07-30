"""Tests for verdict_seal — write-once commitment of published verdicts."""
from __future__ import annotations

import json
import pytest
from sqlalchemy import create_engine, text
from app.migrations.runner import run_migrations

_ANALYST_RESEARCH_DDL = """
CREATE TABLE IF NOT EXISTS analyst_research (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_ts TEXT, symbol TEXT NOT NULL, region TEXT, view TEXT, thesis TEXT,
  conviction INTEGER, model_version TEXT, price_snapshot TEXT,
  target_range TEXT, upside_pct REAL
)
"""


@pytest.fixture
def db_engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'vs.db'}")
    run_migrations(engine=eng)
    with eng.begin() as c:
        c.execute(text(_ANALYST_RESEARCH_DDL))
    return eng


def _insert(conn, symbol, *, mv="lead_analyst:v1", view="POSITIVE", conviction=70,
            low=90.0, base=120.0, high=150.0, spot=100.0, upside=0.20,
            thesis="because margins inflect", run_ts="2026-07-30T10:00:00+00:00",
            xe_shape=False):
    tr = ({"low": low, "base": base, "high": high} if xe_shape
          else {"target_low": low, "target_base": base, "target_high": high})
    conn.execute(text(
        "INSERT INTO analyst_research (run_ts, symbol, region, view, thesis, conviction, "
        "model_version, price_snapshot, target_range, upside_pct) "
        "VALUES (:t,:s,'us',:v,:th,:c,:mv,:ps,:tr,:u)"
    ), {"t": run_ts, "s": symbol, "v": view, "th": thesis, "c": conviction, "mv": mv,
        "ps": json.dumps({"price": spot}), "tr": json.dumps(tr), "u": upside})


# ---------------------------------------------------------------------------
# the hygiene gate — write-once means a bad seal is permanent
# ---------------------------------------------------------------------------

def test_sealability_accepts_a_real_distribution():
    from app.engines.verdict_seal import sealability
    ok, reason = sealability({"model_version": "lead_analyst:v1", "view": "POSITIVE",
                              "spot": 100.0, "low": 90.0, "base": 120.0, "high": 150.0})
    assert ok is True and reason == "ok"


@pytest.mark.parametrize("row,expected", [
    # the exact prod shapes the consensus telemetry surfaced
    ({"low": 79.70, "base": 79.70, "high": 471.95}, "degenerate_base_equals_low"),   # CAH
    ({"low": 26.45, "base": 26.45, "high": 156.64}, "degenerate_base_equals_low"),   # SYY
    ({"low": 138.21, "base": 138.21, "high": 138.21}, "degenerate_base_equals_low"), # TSLA
    ({"low": 90.0, "base": 150.0, "high": 150.0}, "degenerate_base_equals_high"),
    ({"low": 90.0, "base": 200.0, "high": 150.0}, "base_outside_bounds"),
    ({"low": 90.0, "base": None, "high": 150.0}, "no_base_target"),
])
def test_sealability_refuses_clamped_and_collapsed_targets(row, expected):
    """A base sitting on its own bound is a clamp artifact, not a forecast. These
    are the rows the 0.35x-spot floor produced; sealing them would make a bug
    permanent and un-retractable."""
    from app.engines.verdict_seal import sealability
    full = {"model_version": "expectations_engine:v1", "view": "NEUTRAL", "spot": 227.72}
    full.update(row)
    ok, reason = sealability(full)
    assert ok is False
    assert reason == expected


def test_sealability_refuses_missing_spot_view_and_etfs():
    from app.engines.verdict_seal import sealability
    base = {"view": "POSITIVE", "spot": 100.0, "low": 90.0, "base": 120.0, "high": 150.0}
    assert sealability({**base, "model_version": "etf_verdict_rule_v1"})[1] == "excluded_model_version"
    assert sealability({**base, "model_version": "lead_analyst:v1", "view": None})[1] == "no_view"
    assert sealability({**base, "model_version": "lead_analyst:v1", "spot": None})[1] == "no_spot"


# ---------------------------------------------------------------------------
# the digest covers the decision, and the reasoning
# ---------------------------------------------------------------------------

def test_digest_is_stable_and_order_independent():
    from app.engines.verdict_seal import verdict_digest
    row = {"symbol": "AAPL", "model_version": "lead_analyst:v1", "run_ts": "2026-07-30",
           "view": "POSITIVE", "conviction": 70, "low": 90.0, "base": 120.0,
           "high": 150.0, "upside_pct": 0.2, "spot": 100.0, "thesis": "t"}
    a = verdict_digest(row)
    b = verdict_digest(dict(reversed(list(row.items()))))
    assert a == b and len(a) == 64


@pytest.mark.parametrize("field,value", [
    ("view", "NEGATIVE"), ("conviction", 71), ("base", 121.0),
    ("upside_pct", 0.21), ("spot", 101.0),
    ("thesis", "a different reason"),      # the reasoning cannot be rewritten either
])
def test_digest_moves_when_any_part_of_the_call_changes(field, value):
    from app.engines.verdict_seal import verdict_digest
    row = {"symbol": "AAPL", "model_version": "lead_analyst:v1", "run_ts": "2026-07-30",
           "view": "POSITIVE", "conviction": 70, "low": 90.0, "base": 120.0,
           "high": 150.0, "upside_pct": 0.2, "spot": 100.0, "thesis": "t"}
    before = verdict_digest(row)
    assert verdict_digest({**row, field: value}) != before


def test_digest_tolerates_float_reserialization():
    """An insignificant float round-trip must not read as tampering."""
    from app.engines.verdict_seal import verdict_digest
    row = {"symbol": "AAPL", "model_version": "m", "run_ts": "2026-07-30",
           "view": "POSITIVE", "conviction": 70, "low": 90.0, "base": 120.0,
           "high": 150.0, "upside_pct": 0.2, "spot": 100.0, "thesis": "t"}
    assert verdict_digest(row) == verdict_digest({**row, "base": 120.0000000001})


# ---------------------------------------------------------------------------
# sealing end to end
# ---------------------------------------------------------------------------

def test_seal_is_write_once_and_idempotent(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.verdict_seal.get_engine", lambda: db_engine)
    from app.engines.verdict_seal import seal_published_verdicts

    with db_engine.connect() as conn:
        _insert(conn, "AAPL")
        _insert(conn, "MSFT", xe_shape=True, mv="expectations_engine:v1")
        conn.commit()

    first = seal_published_verdicts()
    assert first["ok"] is True
    assert first["n_sealed"] == 2, first

    second = seal_published_verdicts()
    assert second["n_sealed"] == 0
    assert second["n_already_sealed"] == 2
    assert second["n_drifted"] == 0


def test_seal_refuses_the_degenerate_row_but_seals_its_neighbours(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.verdict_seal.get_engine", lambda: db_engine)
    from app.engines.verdict_seal import seal_published_verdicts

    with db_engine.connect() as conn:
        _insert(conn, "AAPL")                                              # healthy
        _insert(conn, "TSLA", xe_shape=True, mv="expectations_engine:v1",
                low=138.21, base=138.21, high=138.21, spot=394.90, upside=-0.65)
        conn.commit()

    r = seal_published_verdicts()
    assert r["n_sealed"] == 1
    assert [x["symbol"] for x in r["refused"]] == ["TSLA"]
    assert r["refused"][0]["reason"].startswith("degenerate")


def test_editing_a_sealed_verdict_is_detected_as_drift(db_engine, monkeypatch):
    """The point of the exercise: change the call after sealing and the original
    commitment survives while the mismatch becomes visible."""
    monkeypatch.setattr("app.engines.verdict_seal.get_engine", lambda: db_engine)
    from app.engines.verdict_seal import seal_published_verdicts, verify_verdict_seal

    with db_engine.connect() as conn:
        _insert(conn, "AAPL", view="POSITIVE", base=120.0)
        conn.commit()
    assert seal_published_verdicts()["n_sealed"] == 1
    assert verify_verdict_seal("AAPL")["verified"] is True

    # quietly rewrite the published call, same run_ts
    with db_engine.connect() as conn:
        conn.execute(text(
            "UPDATE analyst_research SET view='NEGATIVE', "
            "target_range=:tr WHERE symbol='AAPL'"
        ), {"tr": json.dumps({"target_low": 60.0, "target_base": 70.0, "target_high": 80.0})})
        conn.commit()

    v = verify_verdict_seal("AAPL")
    assert v["sealed"] is True
    assert v["verified"] is False, "tampering must be detectable"
    assert v["committed_digest"] != v["recomputed_digest"]

    again = seal_published_verdicts()
    assert again["n_drifted"] == 1
    assert again["n_sealed"] == 0, "the original commitment must never be overwritten"


def test_dry_run_writes_nothing(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.verdict_seal.get_engine", lambda: db_engine)
    from app.engines.verdict_seal import seal_published_verdicts, verify_verdict_seal

    with db_engine.connect() as conn:
        _insert(conn, "AAPL")
        conn.commit()

    r = seal_published_verdicts(dry_run=True)
    assert r["n_sealed"] == 1
    assert verify_verdict_seal("AAPL")["sealed"] is False, "dry run must not commit"


def test_verify_reports_unsealed_symbols_honestly(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.verdict_seal.get_engine", lambda: db_engine)
    from app.engines.verdict_seal import verify_verdict_seal

    assert verify_verdict_seal("NOPE")["sealed"] is False
    with db_engine.connect() as conn:
        _insert(conn, "TSLA", xe_shape=True, low=1.0, base=1.0, high=1.0)
        conn.commit()
    v = verify_verdict_seal("TSLA")
    assert v["sealed"] is False and v["sealable"] is False


def test_disabled_flag_is_a_no_op(db_engine, monkeypatch):
    monkeypatch.setattr("app.engines.verdict_seal.get_engine", lambda: db_engine)
    monkeypatch.setattr("app.engines.verdict_seal.VERDICT_SEAL_ENABLED", False)
    from app.engines.verdict_seal import seal_published_verdicts

    r = seal_published_verdicts()
    assert r["skipped"] is True
