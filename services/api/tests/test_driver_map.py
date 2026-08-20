"""Tests for the driver/layer coverage instrument.

Pattern follows effective_config: one SABOTAGE test per check (prove the check
can fail), plus a completeness test that fails when a book is added without an
assignment -- an unassigned book is invisible to the readout, which makes the
readout quietly wrong in exactly the direction that matters.
"""
from __future__ import annotations

import json
import os

import pytest

from app.evals.driver_map import (
    BOOK_DRIVERS, DRIVERS, LAYERS, UNCLASSIFIED,
    assignment_for, coverage, describe, format_coverage, unassigned,
)

REAL_MATRIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "app/evals/results/pod_corr_matrix_2026-08-20.json")


def _real():
    with open(REAL_MATRIX) as fh:
        return json.load(fh)


# --- schema ---------------------------------------------------------------

def test_every_assignment_is_well_formed():
    for book, a in BOOK_DRIVERS.items():
        assert a["driver"] in DRIVERS or a["driver"] == UNCLASSIFIED, book
        assert a["layer"] in LAYERS or a["layer"] is None, book
        assert a["rationale"], f"{book} has no rationale"
        if a["driver"] == UNCLASSIFIED:
            assert a["fit"] is None, book
        else:
            assert a["fit"] in ("clean", "partial"), book


def test_assignment_for_returns_a_copy_not_the_live_dict():
    a = assignment_for("qv_factor")
    a["driver"] = "MUTATED"
    assert BOOK_DRIVERS["qv_factor"]["driver"] == "T2"


def test_assignment_for_unknown_book_is_none():
    assert assignment_for("no_such_pod") is None


# --- fail closed ----------------------------------------------------------

def test_unassigned_book_is_reported_and_marks_coverage_not_ok():
    cov = coverage(["qv_factor", "a_brand_new_pod"])
    assert cov["unassigned"] == ["a_brand_new_pod"]
    assert cov["ok"] is False


def test_all_assigned_books_are_ok():
    cov = coverage(list(BOOK_DRIVERS))
    assert cov["unassigned"] == []
    assert cov["ok"] is True


# --- coverage semantics ---------------------------------------------------

def test_empty_tiers_are_identified():
    cov = coverage(["qv_factor"])           # T2 only
    assert "T2" not in cov["empty_tiers"]
    for t in ("T1", "T3", "T4", "T5", "T6", "T7"):
        assert t in cov["empty_tiers"], t


def test_partial_fit_does_not_count_as_a_clean_occupant():
    # futures_trend is T4/partial; cot_positioning is T4/clean.
    cov = coverage(["futures_trend"])
    assert cov["tiers"]["T4"]["occupied"] is True
    assert cov["tiers"]["T4"]["occupied_cleanly"] is False
    assert "T4" in cov["tiers_without_a_clean_occupant"]
    assert "T4" not in cov["empty_tiers"]


def test_unclassified_book_is_not_counted_as_tier_coverage():
    cov = coverage(["merger_arb"])
    assert cov["unclassified_books"] == ["merger_arb"]
    assert all(not cov["tiers"][t]["occupied"] for t in DRIVERS)


def test_layers_partition_the_assigned_books():
    cov = coverage(list(BOOK_DRIVERS))
    listed = sum(len(v) for v in cov["layers"].values())
    n_with_layer = sum(1 for a in BOOK_DRIVERS.values() if a["layer"] is not None)
    assert listed == n_with_layer


# --- block structure: the check that must be able to FAIL ------------------

def test_block_structure_fires_on_a_sabotaged_high_correlation_matrix():
    """SABOTAGE: if the T1 books really were one bet, the flag must fire."""
    t1 = [b for b, a in BOOK_DRIVERS.items() if a["driver"] == "T1"]
    fake = {a: {b: 0.85 for b in t1 if b != a} for a in t1}
    cov = coverage(t1, corr_matrix=fake)
    assert cov["tiers"]["T1"]["within_tier_mean_abs_corr"] == pytest.approx(0.85)
    assert cov["tiers"]["T1"]["block_structure_risk"] is True


def test_block_structure_does_not_fire_on_the_real_matrix():
    """REGRESSION GUARD on a measured finding.

    The architecture review originally claimed T1 was "one bet, four views" at
    pairwise 0.35-0.47. Measured, the five T1 books run mean |corr| ~0.083 --
    genuinely decorrelated. That claim was wrong and was corrected; this test
    pins the measurement so it cannot silently drift back.
    """
    M = _real()
    cov = coverage(list(M), corr_matrix=M)
    t1 = cov["tiers"]["T1"]
    assert t1["n"] == 5
    assert t1["within_tier_mean_abs_corr"] < 0.15
    assert t1["block_structure_risk"] is False


def test_within_tier_corr_is_none_when_no_matrix_or_single_member():
    cov = coverage(list(BOOK_DRIVERS))
    assert cov["tiers"]["T1"]["within_tier_mean_abs_corr"] is None
    M = _real()
    cov2 = coverage(list(M), corr_matrix=M)
    assert cov2["tiers"]["T6"]["within_tier_mean_abs_corr"] is None  # single member


def test_corr_matrix_is_read_symmetrically():
    """Only one direction populated must still be found."""
    t1 = [b for b, a in BOOK_DRIVERS.items() if a["driver"] == "T1"]
    a, b = t1[0], t1[1]
    cov = coverage([a, b], corr_matrix={a: {b: 0.9}})       # b -> a absent
    assert cov["tiers"]["T1"]["within_tier_mean_abs_corr"] == pytest.approx(0.9)


# --- completeness ---------------------------------------------------------

def test_every_book_in_the_real_matrix_has_an_assignment():
    """Adding a pod without a driver assignment fails HERE, not silently in a readout."""
    assert unassigned(list(_real())) == []


def test_describe_and_format_do_not_raise():
    d = describe()
    assert d["n_assigned"] == len(BOOK_DRIVERS)
    M = _real()
    out = format_coverage(coverage(list(M), corr_matrix=M))
    assert "EMPTY T3" in out
    assert "T1" in out
