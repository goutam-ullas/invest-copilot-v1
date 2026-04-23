"""Phase 7.34/Bug 5 — country alias normalization tests.

Geographic exposure rendered both "US" and "United States" as
separate buckets because vendor data emitted both. The
`_normalize_country` helper canonicalises common aliases so the
xray's `country_map` accumulates them into one bucket.
"""
from __future__ import annotations

import pytest

from app.engines.portfolio_xray import _normalize_country


@pytest.mark.unit
def test_us_aliases_collapse_to_united_states():
    for s in ["US", "USA", "U.S.", "U.S.A.", "us", "u.s.a.",
              "United States", "UNITED STATES", "United States of America",
              "America"]:
        assert _normalize_country(s) == "United States", f"failed on {s!r}"


@pytest.mark.unit
def test_uk_aliases_collapse():
    for s in ["UK", "U.K.", "Great Britain", "Britain", "United Kingdom"]:
        assert _normalize_country(s) == "United Kingdom"


@pytest.mark.unit
def test_china_aliases_collapse():
    for s in ["PRC", "Mainland China", "China", "CHINA"]:
        assert _normalize_country(s) == "China"


@pytest.mark.unit
def test_korea_aliases_collapse():
    for s in ["South Korea", "Republic of Korea", "Korea", "KOREA"]:
        assert _normalize_country(s) == "South Korea"


@pytest.mark.unit
def test_unknown_country_passes_through_unchanged():
    assert _normalize_country("Brazil") == "Brazil"
    assert _normalize_country("Singapore") == "Singapore"


@pytest.mark.unit
def test_empty_or_none_returns_unknown():
    assert _normalize_country(None) == "Unknown"
    assert _normalize_country("") == "Unknown"
    assert _normalize_country("   ") == "Unknown"


@pytest.mark.unit
def test_strips_whitespace():
    assert _normalize_country("  United States  ") == "United States"
    assert _normalize_country("  USA ") == "United States"
