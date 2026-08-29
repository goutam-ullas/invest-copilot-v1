"""`view` is sealed and scored, so its meaning must be versioned before it changes.

Phase 3.1 replaces the headline — a probability-weighted expected price becomes
the deterministic required-path read. `view` is not merely rendered: it is
sealed into verdict_outcomes at publish and scored downstream, so a definitional
change without a version pools two different populations into one accuracy
number. 2,140 rows already carry the old basis.

That break is uniquely unrepairable. Once the two are mixed there is no way,
after the fact, to tell which rows meant which thing — and the compounding
calibration record is the north star.
"""
from __future__ import annotations

import inspect
import re

from app.engines import verdict_outcomes as vo


def test_the_outcome_aggregation_groups_by_view_basis():
    src = inspect.getsource(vo)
    m = re.search(r"GROUP BY[^\n]*view, horizon_days", src)
    assert m, "the outcomes aggregation changed shape — re-check this guard"
    assert "view_basis" in m.group(0), (
        "summarize_outcomes groups by view without view_basis, so a change to "
        "what `view` means will silently average two populations together")


def test_the_grouping_tolerates_rows_written_before_the_column():
    """Legacy rows carry NULL, and NULL would form its own silent bucket."""
    src = inspect.getsource(vo)
    assert "COALESCE(view_basis, 'expected_price')" in src


def test_the_migration_backfills_rather_than_defaults():
    """A column DEFAULT would label rows written by un-migrated code as the OLD
    basis — precisely the mislabelling this column exists to prevent."""
    from pathlib import Path
    p = (Path(__file__).resolve().parents[1] / "app" / "migrations" / "versions"
         / "v20260829_0264_view_basis.py")
    src = p.read_text()
    assert "UPDATE" in src and "SET view_basis = 'expected_price'" in src
    assert "DEFAULT 'expected_price'" not in src


def test_both_sealed_tables_carry_the_column():
    from pathlib import Path
    p = (Path(__file__).resolve().parents[1] / "app" / "migrations" / "versions"
         / "v20260829_0264_view_basis.py")
    src = p.read_text()
    for t in ("analyst_research", "verdict_outcomes"):
        assert t in src, f"{t} is sealed/scored on view and has no view_basis"
