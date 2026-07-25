"""Analyst-revision (rating-mix drift) pod signal — pure, no DB. See app/evals/revision_pod.py."""
from app.evals import revision_pod as rv


def test_buy_share():
    assert rv._buy_share(6, 17, 9, 1, 1) == (6 + 17) / 34
    assert rv._buy_share(0, 1, 1, 0, 0) is None    # < MIN_ANALYSTS (3)
    assert rv._buy_share(5, 10, 5, 0, 0) == 15 / 20


def test_prev_next_ym():
    assert rv._prev_ym("2026-01", 3) == "2025-10"
    assert rv._next_ym("2025-11", 3) == "2026-02"


def test_latest_le():
    s = {"2025-01": 0.5, "2025-04": 0.6, "2025-07": 0.7}
    assert rv._latest_le(s, "2025-05") == 0.6
    assert rv._latest_le(s, "2025-07") == 0.7
    assert rv._latest_le(s, "2024-12") is None


def test_revision_score_upgrade_downgrade():
    up = {"2025-01": 0.40, "2025-04": 0.55}       # buy_share rose -> positive drift
    dn = {"2025-01": 0.60, "2025-04": 0.45}       # fell -> negative
    assert rv.revision_score(up, "2025-04", lookback_months=3) > 0
    assert rv.revision_score(dn, "2025-04", lookback_months=3) < 0


def test_revision_score_missing_endpoint():
    only_one = {"2025-04": 0.55}
    assert rv.revision_score(only_one, "2025-04", lookback_months=3) is None


def test_revision_scores_drops_incomplete():
    panel = {
        "UP": {"2025-01": 0.40, "2025-04": 0.55},
        "FLAT": {"2025-04": 0.50},                 # only one snapshot -> dropped
    }
    sc = rv.revision_scores(panel, "2025-04")
    assert "UP" in sc and "FLAT" not in sc
