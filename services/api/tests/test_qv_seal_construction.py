"""Tests for the QV seal-construction audit (app/evals/qv_pod.py).

WHAT IS BEING GUARDED. `qv_factor:v1` carries seals from BOTH sides of the 2026-07-31
remediation under one identifier (2026-07-27 and 2026-07-28 pre, 2026-08-06 post). F12 moved
the value denominators to the anchor-date market cap, which changes the value z-score and so
changes which names the book holds — the seals are different constructions, not different
measurements of one. Scored as a single track they pool two books.

Nothing rewrites a seal. The audit LABELS them so a readout can partition, and fails closed on
anything it has not classified.

Includes sabotage tests, per the policy in test_effective_config.py: a guard that cannot be
shown to fail is not evidence.
"""
from __future__ import annotations

import pytest

from app.evals import qv_pod as qp


class _StubResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _StubConn:
    """Minimal stand-in for a SQLAlchemy connection so these tests need no database."""

    def __init__(self, rows, raise_on_execute=False):
        self._rows = rows
        self._raise = raise_on_execute

    def execute(self, *_a, **_k):
        if self._raise:
            raise RuntimeError("synthetic db failure")
        return _StubResult(self._rows)


PROD_ROWS = [
    ("qv_factor:v1", "2026-07-27", 4982),
    ("qv_factor:v1", "2026-07-28", 4978),
    ("qv_factor:v1", "2026-08-06", 4978),
    ("qv_factor:v2", "2026-07-28", 5068),
]


# ------------------------------------------------------------------ classification
def test_known_seals_are_classified():
    assert qp.seal_construction("qv_factor:v1", "2026-07-27") == qp.CONSTRUCTION_PRE_REMEDIATION
    assert qp.seal_construction("qv_factor:v1", "2026-08-06") == qp.CONSTRUCTION_REMEDIATED
    assert qp.seal_construction("qv_factor:v2", "2026-07-28") == qp.CONSTRUCTION_PRE_REMEDIATION


def test_unclassified_seal_returns_none_and_is_not_current():
    """FAIL CLOSED — the whole point. An unknown seal must not default to comparable."""
    assert qp.seal_construction("qv_factor:v1", "2099-01-01") is None
    assert qp.is_current_construction("qv_factor:v1", "2099-01-01") is False
    assert qp.is_current_construction("qv_factor:v99", "2026-08-06") is False


def test_pre_remediation_seal_is_not_current_construction():
    assert qp.is_current_construction("qv_factor:v1", "2026-07-27") is False
    assert qp.is_current_construction("qv_factor:v1", "2026-08-06") is True


def test_anchor_is_normalised_to_a_date():
    """A timestamp string must classify the same as its date.

    Guards the lexicographic-compare trap already recorded elsewhere in this repo, where
    '2017-01-03 00:00:00+00:00' > '2017-01-03' compared TRUE and faked a PIT leak.
    """
    assert qp.seal_construction("qv_factor:v1", "2026-08-06 00:00:00+00:00") == \
        qp.CONSTRUCTION_REMEDIATED


def test_every_declared_construction_is_a_known_label():
    known = {qp.CONSTRUCTION_PRE_REMEDIATION, qp.CONSTRUCTION_REMEDIATED}
    bad = {k: v for k, v in qp.SEAL_CONSTRUCTION_AUDIT.items() if v not in known}
    assert not bad, f"audit rows with an unknown construction label: {bad}"


# ------------------------------------------------------------------------- the audit
def test_audit_detects_the_mixed_construction_track():
    a = qp.audit_seal_constructions(_StubConn(PROD_ROWS))
    assert a["ok"] is True
    assert a["n_seals"] == 4
    assert a["unclassified"] == []
    # v1 straddles the remediation; v2 does not.
    assert a["mixed_tracks"] == ["qv_factor:v1"]
    assert a["by_construction"][qp.CONSTRUCTION_PRE_REMEDIATION] == 3
    assert a["by_construction"][qp.CONSTRUCTION_REMEDIATED] == 1


def test_audit_never_raises_on_db_failure():
    a = qp.audit_seal_constructions(_StubConn([], raise_on_execute=True))
    assert a["ok"] is False and "error" in a


# -------------------------------------------------------------------------- sabotage
def test_sabotage_a_new_unclassified_seal_is_surfaced():
    """A seal nobody classified must appear as unclassified, not silently join the pool."""
    rows = PROD_ROWS + [("qv_factor:v1", "2026-09-01", 4900)]
    a = qp.audit_seal_constructions(_StubConn(rows))
    assert [u["anchor"] for u in a["unclassified"]] == ["2026-09-01"]
    assert a["unclassified"][0]["current"] is False


def test_sabotage_mixed_track_detection_can_go_green(monkeypatch):
    """Restrict to one construction and `mixed_tracks` must EMPTY.

    A detector that always reports 'mixed' would pass the test above while being useless.
    """
    single = [r for r in PROD_ROWS if r[1] != "2026-08-06"]
    a = qp.audit_seal_constructions(_StubConn(single))
    assert a["mixed_tracks"] == []


def test_sabotage_misclassifying_a_seal_flips_the_verdict(monkeypatch):
    """Prove the predicate reads the audit dict rather than hardcoding a date rule."""
    monkeypatch.setitem(qp.SEAL_CONSTRUCTION_AUDIT,
                        ("qv_factor:v1", "2026-07-27"), qp.CONSTRUCTION_REMEDIATED)
    assert qp.is_current_construction("qv_factor:v1", "2026-07-27") is True
    a = qp.audit_seal_constructions(_StubConn(PROD_ROWS))
    assert a["mixed_tracks"] == ["qv_factor:v1"]      # 07-28 still pre -> still mixed


# ------------------------------------------------------- the series/identity separation
def test_seal_identity_and_analysis_series_are_separate_constants():
    """QV2 must have the same split v1 has, or the v1-vs-v2 comparison is meaningless."""
    assert qp.QV2_MODEL_VERSION == "qv_factor:v2"          # write-once seal identity, unchanged
    assert qp.QV2_SERIES_VERSION != qp.QV2_MODEL_VERSION   # analysis read moved
    assert qp.QV_SERIES_VERSION != qp.QV_MODEL_VERSION


def test_both_legs_read_the_same_correction_stage():
    """v1 and v2 analysis series must be at the SAME correction stage.

    An asymmetry here is exactly the defect being fixed: it made NSI look ~10x better than it is
    (0.158 vs 1.731) purely because v2's series predated the corrections.
    """
    assert qp.QV_SERIES_VERSION.endswith("f9f12")
    assert qp.QV2_SERIES_VERSION.endswith("f9f12")
