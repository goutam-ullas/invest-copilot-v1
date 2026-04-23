"""Phase 7.33 — unit + integration tests for splits_engine.

Covers:
  • Pure `adjust_price_for_splits` (factor math, ordering, null-date safety)
  • Split factor semantics (forward + reverse)
  • Heuristic `detect_likely_presplit` (true positives + conservatism)
  • DB round-trip via `persist_manual_split` + `get_splits_for_symbol`
"""
from __future__ import annotations

from datetime import date

import pytest

from app.engines.splits_engine import (
    Split,
    _cumulative_factor,
    adjust_price_for_splits,
    detect_likely_presplit,
    get_splits_for_symbol,
    persist_manual_split,
)


# ── Pure math ───────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_split_factor_forward_10_to_1():
    s = Split("NVDA", date(2024, 6, 10), numerator=10, denominator=1)
    assert s.factor == 10.0


@pytest.mark.unit
def test_split_factor_reverse_1_to_10():
    s = Split("XYZ", date(2020, 1, 1), numerator=1, denominator=10)
    assert s.factor == 0.1


@pytest.mark.unit
def test_cumulative_factor_multi_split():
    # AAPL: 7:1 (2014) + 4:1 (2020) = 28.0 cumulative for a lot from 2010.
    splits = [
        Split("AAPL", date(2020, 8, 31), 4, 1),
        Split("AAPL", date(2014, 6, 9), 7, 1),
    ]
    assert _cumulative_factor(splits) == 28.0


# ── adjust_price_for_splits ─────────────────────────────────────────────────


@pytest.mark.unit
def test_adjust_noop_when_as_of_is_none():
    adj, applied = adjust_price_for_splits("NVDA", 850.0, None, splits=[])
    assert adj == 850.0
    assert applied == []


@pytest.mark.unit
def test_adjust_noop_when_no_splits_after_date():
    # Lot opened AFTER the split — no adjustment applies.
    splits = [Split("NVDA", date(2024, 6, 10), 10, 1)]
    adj, applied = adjust_price_for_splits(
        "NVDA", 130.0, "2024-12-01", splits=splits,
    )
    assert adj == 130.0
    assert applied == []


@pytest.mark.unit
def test_adjust_applies_single_forward_split():
    # Lot opened BEFORE the 10:1 split — $850 → $85.
    splits = [Split("NVDA", date(2024, 6, 10), 10, 1)]
    adj, applied = adjust_price_for_splits(
        "NVDA", 850.0, "2023-01-15", splits=splits,
    )
    assert adj == pytest.approx(85.0, rel=1e-6)
    assert len(applied) == 1
    assert applied[0].ex_date == date(2024, 6, 10)


@pytest.mark.unit
def test_adjust_applies_cumulative_multi_splits():
    # AAPL bought in 2010 pre-7:1 (2014) + 4:1 (2020) → factor 28.
    splits = [
        Split("AAPL", date(2020, 8, 31), 4, 1),
        Split("AAPL", date(2014, 6, 9), 7, 1),
    ]
    adj, applied = adjust_price_for_splits(
        "AAPL", 280.0, "2010-01-01", splits=splits,
    )
    assert adj == pytest.approx(10.0, rel=1e-6)
    assert len(applied) == 2


@pytest.mark.unit
def test_adjust_applies_only_splits_after_lot_date():
    # AAPL bought in 2018 — only the 2020 4:1 applies, not the 2014 7:1.
    splits = [
        Split("AAPL", date(2020, 8, 31), 4, 1),
        Split("AAPL", date(2014, 6, 9), 7, 1),
    ]
    adj, applied = adjust_price_for_splits(
        "AAPL", 200.0, "2018-03-01", splits=splits,
    )
    assert adj == pytest.approx(50.0, rel=1e-6)
    assert len(applied) == 1
    assert applied[0].ex_date == date(2020, 8, 31)


@pytest.mark.unit
def test_adjust_noop_on_zero_price():
    splits = [Split("NVDA", date(2024, 6, 10), 10, 1)]
    adj, applied = adjust_price_for_splits("NVDA", 0.0, "2023-01-01", splits=splits)
    assert adj == 0.0
    assert applied == []


# ── Heuristic ──────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_detect_presplit_matches_single_split():
    splits = [Split("NVDA", date(2024, 6, 10), 10, 1)]
    # $850 / $130 ≈ 6.54; not close to 10. Should NOT flag.
    assert detect_likely_presplit("NVDA", 850.0, 130.0, splits=splits) is None
    # $1300 / $130 = 10; perfect match.
    match = detect_likely_presplit("NVDA", 1300.0, 130.0, splits=splits)
    assert match is not None and len(match) == 1


@pytest.mark.unit
def test_detect_presplit_within_tolerance():
    splits = [Split("NVDA", date(2024, 6, 10), 10, 1)]
    # Ratio 9.0 vs factor 10 = 10% off — within 15% tolerance.
    assert detect_likely_presplit("NVDA", 1080.0, 120.0, splits=splits) is not None
    # Ratio 7.0 vs factor 10 = 30% off — outside tolerance, don't flag.
    assert detect_likely_presplit("NVDA", 840.0, 120.0, splits=splits) is None


@pytest.mark.unit
def test_detect_presplit_matches_cumulative_multi_splits():
    # AAPL: cumulative factor 28 (7:1 + 4:1). Also should match just 4
    # (for a lot opened between 2014 and 2020).
    splits = [
        Split("AAPL", date(2020, 8, 31), 4, 1),
        Split("AAPL", date(2014, 6, 9), 7, 1),
    ]
    # Ratio 28 → full match (both splits).
    match = detect_likely_presplit("AAPL", 280.0, 10.0, splits=splits)
    assert match is not None and len(match) == 2
    # Ratio 4 → partial match (just the most recent).
    match = detect_likely_presplit("AAPL", 40.0, 10.0, splits=splits)
    assert match is not None and len(match) == 1
    assert match[0].ex_date == date(2020, 8, 31)


@pytest.mark.unit
def test_detect_presplit_ignores_small_ratios():
    # Legit 30% loss on NVDA → should NOT be flagged as pre-split.
    splits = [Split("NVDA", date(2024, 6, 10), 10, 1)]
    assert detect_likely_presplit("NVDA", 180.0, 130.0, splits=splits) is None


@pytest.mark.unit
def test_detect_presplit_no_splits_returns_none():
    assert detect_likely_presplit("NOW", 767.0, 88.0, splits=[]) is None


@pytest.mark.unit
def test_detect_presplit_handles_bad_inputs():
    assert detect_likely_presplit("NVDA", 0, 130, splits=[]) is None
    assert detect_likely_presplit("NVDA", 850, 0, splits=[]) is None
    assert detect_likely_presplit("NVDA", None, 130, splits=[]) is None  # type: ignore[arg-type]


# ── DB round-trip (integration) ────────────────────────────────────────────


@pytest.mark.integration
def test_persist_and_read(db_engine):
    ok = persist_manual_split("NVDA", "2024-06-10", 10, 1, provider="seed")
    assert ok is True
    rows = get_splits_for_symbol("NVDA")
    assert len(rows) == 1
    assert rows[0].factor == 10.0
    assert rows[0].ex_date == date(2024, 6, 10)


@pytest.mark.integration
def test_persist_is_idempotent(db_engine):
    assert persist_manual_split("NVDA", "2024-06-10", 10, 1) is True
    assert persist_manual_split("NVDA", "2024-06-10", 10, 1) is True
    rows = get_splits_for_symbol("NVDA")
    assert len(rows) == 1  # UPSERT, not duplicate.


@pytest.mark.integration
def test_get_splits_since_filter(db_engine):
    persist_manual_split("AAPL", "2014-06-09", 7, 1)
    persist_manual_split("AAPL", "2020-08-31", 4, 1)
    all_rows = get_splits_for_symbol("AAPL")
    assert len(all_rows) == 2
    # Lot opened in 2015 → only the 2020 split should come back.
    since = get_splits_for_symbol("AAPL", since=date(2015, 1, 1))
    assert len(since) == 1
    assert since[0].ex_date == date(2020, 8, 31)


@pytest.mark.integration
def test_persist_rejects_bad_input(db_engine):
    assert persist_manual_split("NVDA", "not-a-date", 10, 1) is False
    assert persist_manual_split("NVDA", "2024-06-10", 0, 1) is False
    assert persist_manual_split("NVDA", "2024-06-10", 10, 0) is False
