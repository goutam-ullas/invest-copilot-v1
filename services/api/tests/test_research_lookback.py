"""Phase Q5 (2026-05-12) — guard against the cutoff-mismatch bug where
`analyst.get_research` and `opportunities._load_deep_pool` read the
same env var (LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS) with DIFFERENT
defaults (7 vs 30). Symbols then surfaced on the Opportunities tile
but rendered "Limited coverage" on the detail page because the
detail-page cutoff filtered out the row that Opportunities was happy
to surface.

Both call sites now resolve through `settings.LEAD_ANALYST_OPPORTUNITY_
LOOKBACK_DAYS`. This test asserts the contract: same value, single
declaration point.
"""

from __future__ import annotations

import importlib
import os


def test_lookback_is_single_sourced_through_settings():
    """settings.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS must be the only
    declaration. opportunities.py reads through settings; analyst.py's
    `get_research` reads through settings."""
    from app.core.config import settings
    from app.engines import opportunities

    # Settings-resolved value must match the module-level constant in
    # opportunities.py (which now reads from settings).
    assert (
        opportunities.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS
        == settings.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS
    ), (
        "opportunities.py must read its lookback through settings, not "
        "via a separate os.getenv with a possibly-different default."
    )


def test_default_lookback_is_30_days():
    """Default (no env override) must be 30 days. 7 was the historical
    detail-page default; raising it to 30 is the Phase Q5 fix that
    aligns it with the Opportunities surface cutoff."""
    from app.core.config import settings
    # Only assert default when no env override is in play.
    if os.getenv("LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS") is None:
        assert settings.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS == 30


def test_env_override_propagates_to_both_callers(monkeypatch):
    """An env-var override must be picked up by BOTH call sites
    (via settings). Reload modules to re-resolve."""
    monkeypatch.setenv("LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS", "14")
    # Reload settings + opportunities so the new env is picked up.
    from app.core import config as _config
    importlib.reload(_config)
    from app.engines import opportunities as _opps
    importlib.reload(_opps)

    assert _config.settings.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS == 14
    assert _opps.LEAD_ANALYST_OPPORTUNITY_LOOKBACK_DAYS == 14
