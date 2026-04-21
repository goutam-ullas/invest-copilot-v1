"""Phase 7.18b — unit tests for `_classify` + `_symbol_score` helpers in
`integration_eval.py`. Pure-function tests, no DB.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.evals.integration_eval import _classify, _symbol_score


_NOW = datetime(2026, 4, 21, 12, 0, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# _classify
# ---------------------------------------------------------------------------

def test_classify_failing_consecutive_failures_dominates():
    """consecutive_failures >= 5 → 'failing' regardless of last_refreshed."""
    # Even with a fresh last_refreshed, 5 failures in a row marks the row failing
    fresh_ts = _NOW - timedelta(hours=1)
    out = _classify(fresh_ts, consecutive_failures=5, threshold_hours=24, now=_NOW)
    assert out == "failing"

    # With 7 failures (well above threshold) and ancient last_refreshed → still failing
    old_ts = _NOW - timedelta(days=30)
    out = _classify(old_ts, consecutive_failures=7, threshold_hours=24, now=_NOW)
    assert out == "failing"


def test_classify_starving_when_last_refreshed_null():
    """last_refreshed = None and below failure-threshold → 'starving'."""
    out = _classify(None, consecutive_failures=0, threshold_hours=24, now=_NOW)
    assert out == "starving"

    # Even if consecutive_failures=2 (below failing threshold of 5), null last_refreshed → starving
    out = _classify(None, consecutive_failures=2, threshold_hours=24, now=_NOW)
    assert out == "starving"


def test_classify_fresh_within_threshold():
    """last_refreshed within threshold_hours → 'fresh'."""
    ts = _NOW - timedelta(hours=12)  # within 24h
    out = _classify(ts, consecutive_failures=0, threshold_hours=24, now=_NOW)
    assert out == "fresh"

    # Right at the boundary minus epsilon → fresh
    ts = _NOW - timedelta(hours=23, minutes=59)
    out = _classify(ts, consecutive_failures=0, threshold_hours=24, now=_NOW)
    assert out == "fresh"


def test_classify_stale_when_past_threshold():
    """last_refreshed older than threshold → 'stale'."""
    ts = _NOW - timedelta(hours=48)  # past 24h cutoff
    out = _classify(ts, consecutive_failures=0, threshold_hours=24, now=_NOW)
    assert out == "stale"

    # Even with consecutive_failures=4 (not yet failing) → stale, not failing
    out = _classify(ts, consecutive_failures=4, threshold_hours=24, now=_NOW)
    assert out == "stale"


def test_classify_handles_string_timestamp():
    """ISO-format string last_refreshed (SQLite) is parsed correctly."""
    ts = (_NOW - timedelta(hours=12)).isoformat()
    out = _classify(ts, consecutive_failures=0, threshold_hours=24, now=_NOW)
    assert out == "fresh"

    # Z-suffix variant (some systems use Z instead of +00:00)
    ts = (_NOW - timedelta(hours=12)).isoformat().replace("+00:00", "Z")
    out = _classify(ts, consecutive_failures=0, threshold_hours=24, now=_NOW)
    assert out == "fresh"


def test_classify_handles_naive_datetime():
    """Timestamp without tzinfo is treated as UTC."""
    naive = (_NOW - timedelta(hours=12)).replace(tzinfo=None)
    out = _classify(naive, consecutive_failures=0, threshold_hours=24, now=_NOW)
    assert out == "fresh"


# ---------------------------------------------------------------------------
# _symbol_score
# ---------------------------------------------------------------------------

def test_symbol_score_all_fresh():
    """All sources fresh → overall = 1.0."""
    classifications = {
        "market_price_daily": "fresh",
        "consensus_estimates": "fresh",
        "forensic_signals": "fresh",
        "insider_signals": "fresh",
        "filing_sentiment": "fresh",
    }
    out = _symbol_score(classifications)
    assert out["critical_fresh_pct"] == 1.0
    assert out["soft_fresh_pct"] == 1.0
    assert out["overall"] == 1.0


def test_symbol_score_all_critical_fresh_no_soft():
    """2/2 critical fresh + 0/3 soft fresh → 0.8 * 1.0 + 0.2 * 0 = 0.80."""
    classifications = {
        "market_price_daily": "fresh",
        "consensus_estimates": "fresh",
        "forensic_signals": "stale",
        "insider_signals": "starving",
        "filing_sentiment": "failing",
    }
    out = _symbol_score(classifications)
    assert out["critical_fresh_pct"] == 1.0
    assert out["soft_fresh_pct"] == 0.0
    assert out["overall"] == 0.80


def test_symbol_score_partial_critical_partial_soft():
    """1/2 critical + 1/3 soft → 0.8*0.5 + 0.2*0.333 = 0.4667."""
    classifications = {
        "market_price_daily": "fresh",
        "consensus_estimates": "stale",
        "forensic_signals": "fresh",
        "insider_signals": "stale",
        "filing_sentiment": "stale",
    }
    out = _symbol_score(classifications)
    assert out["critical_fresh_pct"] == 0.5
    # 1/3 = 0.3333... rounded to 4 decimals
    assert out["soft_fresh_pct"] == round(1 / 3, 4)
    # 0.8 * 0.5 + 0.2 * 0.3333 = 0.4 + 0.06667 = 0.46667
    assert abs(out["overall"] - (0.8 * 0.5 + 0.2 * (1 / 3))) < 1e-3


def test_symbol_score_unknown_source_skipped():
    """Sources not in SIGNAL_SPEC are ignored (defensive against eval-spec drift)."""
    classifications = {
        "market_price_daily": "fresh",
        "consensus_estimates": "fresh",
        "made_up_source": "fresh",  # not in SIGNAL_SPEC — must be ignored
    }
    out = _symbol_score(classifications)
    # 2/2 critical, 0/0 soft (no soft sources present → defaults to 1.0)
    assert out["critical_fresh_pct"] == 1.0
    assert out["soft_fresh_pct"] == 1.0
    assert out["overall"] == 1.0


def test_symbol_score_only_failing_critical():
    """All critical failing → critical_pct=0, overall=0.2 (max from soft)."""
    classifications = {
        "market_price_daily": "failing",
        "consensus_estimates": "failing",
        "forensic_signals": "fresh",
        "insider_signals": "fresh",
        "filing_sentiment": "fresh",
    }
    out = _symbol_score(classifications)
    assert out["critical_fresh_pct"] == 0.0
    assert out["soft_fresh_pct"] == 1.0
    assert out["overall"] == 0.20  # 0.8 * 0 + 0.2 * 1.0
