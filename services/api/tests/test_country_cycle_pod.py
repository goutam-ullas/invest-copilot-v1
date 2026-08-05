# tests/test_country_cycle_pod.py
"""country_cycle:v1 eval mechanics (the REJECTED book — tests keep the harness honest)."""
from __future__ import annotations

import pytest

from app.evals import country_cycle_pod as ccp


def test_published_series_pit_filter():
    series = [("2020-01-31", "2020-06-30", 1.0), ("2020-02-29", "2020-07-31", 2.0)]
    assert ccp._published_series(series, "2020-06-30") == [("2020-01-31", 1.0)]
    assert len(ccp._published_series(series, "2020-08-01")) == 2


def test_latest_and_offset_exact_calendar_months():
    series = [("2019-12-31", 1.0), ("2020-06-30", 2.0), ("2020-12-31", 3.0)]
    assert ccp._latest_and_offset(series, 6) == (3.0, 2.0)
    assert ccp._latest_and_offset(series, 12) == (3.0, 1.0)
    assert ccp._latest_and_offset(series, 3) is None  # gap month -> refuse


def test_cycle_scores_and_weights():
    # 8 countries; c0 most early-cycle (easing + coolest), c7 most late-cycle.
    panel = {}
    for i in range(8):
        c = f"c{i}"
        panel[c] = {
            "policy_rate": [("2025-06-30", "2025-07-07", 2.0 + 0.25 * i), ("2025-12-31", "2026-01-07", 2.0 + 0.5 * i)],
            "cpi_yoy": [("2025-12-31", "2026-01-14", 1.0 + 0.5 * i)],
        }
    scores = ccp.cycle_scores(panel, list(panel), "2026-02-28")
    assert len(scores) == 8
    assert scores["c0"] == max(scores.values())
    assert scores["c7"] == min(scores.values())

    eligible = {f"e{i}": f"c{i}" for i in range(8)}
    w = ccp._weights_from_scores(scores, eligible)
    assert w["e0"] == pytest.approx(1 / 3) and w["e7"] == pytest.approx(-1 / 3)
    assert sum(w.values()) == pytest.approx(0.0)
    # below MIN_COUNTRIES -> no book
    assert ccp._weights_from_scores({"c0": 1.0}, {"e0": "c0"}) == {}


def test_min_component_rule():
    panel = {"c0": {"cpi_yoy": [("2025-12-31", "2026-01-14", 2.0)]}}
    # one component only -> excluded (>=2 required)
    assert ccp.cycle_scores(panel, ["c0"], "2026-02-28") == {}