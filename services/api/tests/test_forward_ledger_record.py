"""E1 — the forward ledger as a public, auditable record.

Covers the settlement path (which previously ran only as a side effect of
scoring the v1 arm, so the frontier arm was never settled), the commitment
digest, and the public record's honest empty state.
"""
import pytest
from sqlalchemy import create_engine, text

from app.evals import forward_ledger as fl


@pytest.fixture
def db_engine(tmp_path):
    return create_engine(f"sqlite:///{tmp_path / 'ledger.db'}")


@pytest.fixture
def wired(db_engine, monkeypatch):
    monkeypatch.setattr(fl, "get_engine", lambda: db_engine)
    with db_engine.connect() as conn:
        fl._ensure_table(conn)
    return db_engine


def _seed(eng, symbol, anchor, mv, *, spot=100.0, af=0.2, realized=None):
    with eng.begin() as conn:
        conn.execute(text("""
            INSERT INTO signal_forward_ledger
              (symbol, region, anchor_date, model_version, universe, spot,
               value, quality, momentum, assumption_value_gap, beat_logodds, dcf_sensitivity_span, sellside_revision_momentum, realized_365d)
            VALUES (:s, 'us', :a, :mv, 'easy_games', :spot,
                    0.1, 0.2, 0.3, :af, 0.05, 0.06, 0.07, :rr)
        """), {"s": symbol, "a": anchor, "mv": mv, "spot": spot, "af": af, "rr": realized})


# ── settlement ──────────────────────────────────────────────────────────────

def test_settle_covers_every_arm(wired, monkeypatch):
    """The regression this fixes: the frontier arm accumulated sealed rows that
    settlement never touched, because settlement was hard-coded to the v1 arm."""
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION)
    _seed(wired, "BBB", "2024-01-01", fl.FRONTIER_LEDGER_MODEL_VERSION)
    monkeypatch.setattr(fl.pa, "_fwd_return", lambda conn, sym, anc, h: 0.15)

    res = fl.settle(horizon=365)
    assert res["ok"] is True
    assert res["arms"][fl.LEDGER_MODEL_VERSION]["settled"] == 1
    assert res["arms"][fl.FRONTIER_LEDGER_MODEL_VERSION]["settled"] == 1

    with wired.connect() as conn:
        n = conn.execute(text(
            "SELECT COUNT(*) FROM signal_forward_ledger WHERE realized_365d IS NOT NULL")).scalar()
    assert n == 2


def test_settle_can_narrow_to_one_arm(wired, monkeypatch):
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION)
    _seed(wired, "BBB", "2024-01-01", fl.FRONTIER_LEDGER_MODEL_VERSION)
    monkeypatch.setattr(fl.pa, "_fwd_return", lambda conn, sym, anc, h: 0.15)

    fl.settle(horizon=365, model_version=fl.FRONTIER_LEDGER_MODEL_VERSION)
    with wired.connect() as conn:
        rows = dict(conn.execute(text(
            "SELECT model_version, realized_365d FROM signal_forward_ledger")).fetchall())
    assert rows[fl.FRONTIER_LEDGER_MODEL_VERSION] is not None
    assert rows[fl.LEDGER_MODEL_VERSION] is None


def test_settle_skips_unmatured_anchors(wired, monkeypatch):
    from datetime import date, timedelta
    recent = (date.today() - timedelta(days=10)).isoformat()
    _seed(wired, "AAA", recent, fl.LEDGER_MODEL_VERSION)
    monkeypatch.setattr(fl.pa, "_fwd_return", lambda conn, sym, anc, h: 0.15)

    res = fl.settle(horizon=365)
    assert res["arms"] == {}  # nothing is past the maturity cutoff
    with wired.connect() as conn:
        assert conn.execute(text(
            "SELECT realized_365d FROM signal_forward_ledger")).scalar() is None


def test_settle_is_idempotent(wired, monkeypatch):
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION)
    monkeypatch.setattr(fl.pa, "_fwd_return", lambda conn, sym, anc, h: 0.15)
    fl.settle(horizon=365)
    again = fl.settle(horizon=365)
    arm = again["arms"][fl.LEDGER_MODEL_VERSION]
    assert arm["settled"] == 0 and arm["already"] == 1


def test_settle_never_raises_on_missing_prices(wired, monkeypatch):
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION)
    monkeypatch.setattr(fl.pa, "_fwd_return", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no px")))
    res = fl.settle(horizon=365)
    assert res["ok"] is True and res["arms"][fl.LEDGER_MODEL_VERSION]["settled"] == 0


# ── commitment digest ───────────────────────────────────────────────────────

def test_digest_is_deterministic_and_order_independent(wired):
    _seed(wired, "BBB", "2024-01-01", fl.LEDGER_MODEL_VERSION, af=0.3)
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION, af=0.2)
    d1 = fl.anchor_digest("2024-01-01")
    d2 = fl.anchor_digest("2024-01-01")
    assert d1["ok"] and d1["n"] == 2 and len(d1["digest"]) == 64
    assert d1["digest"] == d2["digest"]


def test_digest_changes_when_a_prediction_changes(wired):
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION, af=0.2)
    before = fl.anchor_digest("2024-01-01")["digest"]
    with wired.begin() as conn:
        conn.execute(text("UPDATE signal_forward_ledger SET assumption_value_gap = 0.9 WHERE symbol='AAA'"))
    assert fl.anchor_digest("2024-01-01")["digest"] != before


def test_digest_is_stable_across_settlement(wired, monkeypatch):
    """The commitment must not move when the OUTCOME arrives — otherwise a digest
    published at seal time could never be checked after settlement."""
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION)
    sealed = fl.anchor_digest("2024-01-01")["digest"]
    monkeypatch.setattr(fl.pa, "_fwd_return", lambda conn, sym, anc, h: 0.15)
    fl.settle(horizon=365)
    assert fl.anchor_digest("2024-01-01")["digest"] == sealed


def test_digest_separates_arms(wired):
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION)
    _seed(wired, "AAA", "2024-01-01", fl.FRONTIER_LEDGER_MODEL_VERSION, af=0.9)
    a = fl.anchor_digest("2024-01-01", fl.LEDGER_MODEL_VERSION)
    b = fl.anchor_digest("2024-01-01", fl.FRONTIER_LEDGER_MODEL_VERSION)
    assert a["n"] == b["n"] == 1
    assert a["digest"] != b["digest"]


def test_digest_empty_anchor(wired):
    d = fl.anchor_digest("1999-01-01")
    assert d["ok"] is True and d["n"] == 0 and d["digest"] is None


# ── status / public record ──────────────────────────────────────────────────

def test_status_reports_all_arms(wired):
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION)
    _seed(wired, "BBB", "2024-01-01", fl.FRONTIER_LEDGER_MODEL_VERSION)
    st = fl.status()
    assert st["ok"] is True and st["total_rows"] == 2
    assert {a["model_version"] for a in st["arms"]} == {
        fl.LEDGER_MODEL_VERSION, fl.FRONTIER_LEDGER_MODEL_VERSION}


def test_public_record_claims_no_performance_before_maturity(wired):
    from datetime import date, timedelta
    recent = (date.today() - timedelta(days=30)).isoformat()
    _seed(wired, "AAA", recent, fl.LEDGER_MODEL_VERSION)

    rec = fl.public_record(horizon=365)
    assert rec["ok"] is True
    arm = rec["arms"][0]
    assert arm["performance"] is None
    assert "no performance is claimed" in arm["performance_note"]
    a = arm["anchors"][0]
    assert a["status"] == "sealed"
    assert a["commitment_digest"] is not None
    assert a["matures_on"] > a["anchor_date"]


def test_public_record_marks_matured_and_carries_methodology(wired, monkeypatch):
    _seed(wired, "AAA", "2024-01-01", fl.LEDGER_MODEL_VERSION)
    monkeypatch.setattr(fl.pa, "_fwd_return", lambda conn, sym, anc, h: 0.15)
    fl.settle(horizon=365)

    rec = fl.public_record(horizon=365)
    arm = rec["arms"][0]
    assert arm["anchors"][0]["status"] == "settled"
    assert arm["reasoning_model"] == "gpt-4o-2024-08-06"
    # A single settled name is far below the scoring floor → still no claim.
    assert arm["performance"] is None
    assert set(rec["methodology"]) == {"leak_proof", "commitment", "metric", "no_survivorship"}


def test_public_record_labels_frontier_arm(wired):
    _seed(wired, "AAA", "2024-01-01", fl.FRONTIER_LEDGER_MODEL_VERSION)
    rec = fl.public_record(horizon=365)
    assert rec["arms"][0]["reasoning_model"] == "claude-opus-4-8"


def test_public_record_survives_db_failure(monkeypatch):
    monkeypatch.setattr(fl, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    rec = fl.public_record()
    assert rec["ok"] is False and rec["arms"] == []
