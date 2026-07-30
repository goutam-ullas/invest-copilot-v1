"""R6 must not score clamp artifacts as if they were published views.

The first independence read came back INCONCLUSIVE because it ingested rows whose
published triple had collapsed onto a spot-relative clamp bound — TSLA's range was
a single point. Correlating those against the Street measures the clamp, not our
independence.
"""
from __future__ import annotations

import pytest

from app.engines import consensus_independence as ci
from app.engines.expectations import common


def test_the_detector_r6_uses_is_the_one_the_pipeline_abstains_on():
    """If R6 had its own copy, "what we score" and "what we publish" would drift.
    Same function, so they cannot."""
    import inspect
    assert "degenerate_target_reason" in inspect.getsource(ci.measure_consensus_independence)


def test_a_collapsed_band_is_not_a_published_view():
    assert common.degenerate_target_reason(
        {"p10": 138.215, "p50": 138.215, "p90": 138.215}, 400.0) == "collapsed_band"


def test_a_base_pinned_to_the_floor_is_not_a_published_view():
    """SYY shipped low=base=26.45 with high=156.64 — the wide top made a floor
    constant look like a valuation."""
    assert common.degenerate_target_reason(
        {"p10": 26.453, "p50": 26.453, "p90": 156.64}, 75.0) == "base_pinned_to_low"


def test_a_genuinely_deep_discount_still_counts():
    """The exclusion must not quietly drop real bearish reads — that would bias the
    independence measurement toward agreement with the Street."""
    assert common.degenerate_target_reason(
        {"p10": 40.0, "p50": 62.0, "p90": 110.0}, 100.0) is None


def test_exclusions_are_reported_not_silent():
    """A high exclusion count means the sample is thin for a reason worth knowing,
    not that independence improved. The result has to carry it."""
    import inspect
    src = inspect.getsource(ci.measure_consensus_independence)
    assert '"n_excluded_degenerate"' in src
    assert '"excluded_reasons"' in src


def test_a_detector_failure_does_not_silently_drop_rows():
    """If the detector is unavailable the rows must still be scored — failing
    closed here would shrink the sample invisibly."""
    import inspect
    src = inspect.getsource(ci.measure_consensus_independence)
    assert "_reason = None" in src


# ---------------------------------------------------------------------------
# The two readers of a persisted target must know the same key aliases
# ---------------------------------------------------------------------------

# Every shape the column is persisted in. LA and hybrid rows use target_*;
# expectations-engine rows use bare names; some rows name the base `expected`.
_SHAPES = (
    {"target_low": 110.0, "target_base": 145.0, "target_high": 190.0},
    {"low": 110.0, "base": 145.0, "high": 190.0},
    {"expected": 145.0, "target_low": 110.0, "target_high": 190.0},
)


@pytest.mark.parametrize("tr", _SHAPES)
def test_the_degeneracy_filter_reads_every_shape_the_extractor_reads(tr):
    """The regression this pins. The filter used to read a NARROWER key set than
    `_target_base`: a row whose base is under `expected` gave the detector
    p50=None, which returns "no_fair_value" — truthy — so a healthy target was
    excluded and counted as a clamp artifact. The try/except around the detector
    cannot catch that, because nothing raises."""
    assert ci._target_base(tr) == 145.0
    quantiles = {q: ci._quantile(tr, q) for q in ("p10", "p50", "p90")}
    assert quantiles == {"p10": 110.0, "p50": 145.0, "p90": 190.0}
    assert common.degenerate_target_reason(quantiles, 130.0) is None, (
        "a healthy target in this shape must not be excluded")


@pytest.mark.parametrize("tr", _SHAPES)
def test_a_json_string_column_parses_the_same_as_a_dict(tr):
    """Postgres hands back a dict, SQLite a TEXT blob. Both readers must agree."""
    import json
    assert ci._target_base(json.dumps(tr)) == ci._target_base(tr)
    for q in ("p10", "p50", "p90"):
        assert ci._quantile(json.dumps(tr), q) == ci._quantile(tr, q)


def test_no_fair_value_is_unreachable_once_the_row_has_passed_extraction():
    """Rows are only reached by the filter AFTER `_target_base` returned a
    positive number, and both now read the same aliases — so an exclusion reported
    as `no_fair_value` would mean the two readers have drifted apart again."""
    for tr in _SHAPES:
        base = ci._target_base(tr)
        assert base is not None
        q = {k: ci._quantile(tr, k) for k in ("p10", "p50", "p90")}
        assert common.degenerate_target_reason(q, 130.0) != "no_fair_value"


def test_junk_is_still_rejected_by_both_readers():
    for junk in (None, "", "not-json", [], {}, {"base": 0}, {"base": "x"}):
        assert ci._target_base(junk) is None
        assert ci._quantile(junk, "p50") is None
