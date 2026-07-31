"""The scales must carry their own provenance gap in the code that reads them.

The defect was never the arithmetic — it was ten constants that set every
published valuation with no record of what produced them. Documenting that next to
the reader is the minimum fix, and it has to survive refactors.
"""
from __future__ import annotations

import inspect

from app.engines import forward_model as fm


def test_the_reader_records_that_the_values_have_no_repo_provenance():
    d = inspect.getdoc(fm._exit_mult_scale_for_sector) or ""
    assert "PROVENANCE GAP" in d
    assert "env var" in d and "nowhere in" in d


def test_it_records_the_MEASURED_contribution_not_an_impression():
    """'Dominant' was the first reading and it was wrong. The measured share is
    ~1/3, and the number is what stops the next reader over-attributing."""
    d = inspect.getdoc(fm._exit_mult_scale_for_sector) or ""
    assert "12pp" in d and "36pp" in d
    assert "-24.0%" in d, "the scales-off control must be stated"


def test_it_explains_WHY_the_fit_went_stale():
    """A constant fitted to a transient state with no durable mechanism is the
    failure mode. Without that, the next person re-fits and repeats it."""
    d = inspect.getdoc(fm._exit_mult_scale_for_sector) or ""
    assert "+50pp" in d
    assert "compounding" in d or "compound" in d


def test_it_records_that_the_level_is_DISPUTED_not_known_wrong():
    """At CAPE 99th percentile a mean-reverting model reading 'expensive' may be
    right. Anyone changing these needs that context or they will tune away a
    correct signal."""
    d = inspect.getdoc(fm._exit_mult_scale_for_sector) or ""
    assert "99th percentile" in d
    assert "NOT CHANGED" in d or "not changed" in d.lower()


def test_it_says_why_a_regime_conditioned_version_is_not_available():
    """The obvious next idea — condition on the sector's own valuation history —
    is blocked by data, and that has to be recorded or it gets re-proposed."""
    d = inspect.getdoc(fm._exit_mult_scale_for_sector) or ""
    assert "not reconstructible" in d.lower() or "NOT reconstructible" in d
    assert "278" in d and "1,600" in d
