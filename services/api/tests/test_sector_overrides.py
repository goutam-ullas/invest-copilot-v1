"""Tests for sector classification — Phase 7.48 (C4) share-class fallback."""
from __future__ import annotations

import pytest

from app.data.sector_overrides import (
    apply_sector_override,
    _strip_share_class_suffix,
    SP500_GICS,
)


# ---------------------------------------------------------------------------
# _strip_share_class_suffix helper
# ---------------------------------------------------------------------------

def test_strip_returns_primary_for_dot_suffix():
    assert _strip_share_class_suffix("LEN.B") == "LEN"
    assert _strip_share_class_suffix("BRK.B") == "BRK"
    assert _strip_share_class_suffix("BF.A") == "BF"


def test_strip_returns_primary_for_dash_suffix():
    assert _strip_share_class_suffix("RDS-A") == "RDS"
    assert _strip_share_class_suffix("BRK-B") == "BRK"


def test_strip_returns_none_for_plain_ticker():
    assert _strip_share_class_suffix("AAPL") is None
    assert _strip_share_class_suffix("NVDA") is None
    assert _strip_share_class_suffix("") is None
    assert _strip_share_class_suffix(None) is None  # type: ignore[arg-type]


def test_strip_does_not_truncate_short_bases():
    # Single-letter prefix would be ambiguous — refuse to transform.
    assert _strip_share_class_suffix("X.B") is None


# ---------------------------------------------------------------------------
# apply_sector_override — direct hits for newly-added share-class entries
# ---------------------------------------------------------------------------

def test_lenb_classified_as_consumer_cyclical():
    sector, _ = apply_sector_override("LEN.B")
    assert sector == "Consumer Cyclical"


def test_lila_lilak_classified_as_communication_services():
    assert apply_sector_override("LILA")[0] == "Communication Services"
    assert apply_sector_override("LILAK")[0] == "Communication Services"


def test_heia_classified_as_consumer_defensive():
    assert apply_sector_override("HEIA")[0] == "Consumer Defensive"


def test_brkb_classified_as_financial_services():
    assert apply_sector_override("BRK.B")[0] == "Financial Services"


def test_bfb_classified_as_consumer_defensive():
    assert apply_sector_override("BF.B")[0] == "Consumer Defensive"


def test_liberty_holdings_all_communication_services():
    for sym in ("FWONK", "FWONA", "BATRK", "BATRA", "BATRB", "LLYVK", "LLYVA"):
        sector, _ = apply_sector_override(sym)
        assert sector == "Communication Services", f"{sym} → {sector!r}"


# ---------------------------------------------------------------------------
# apply_sector_override — generic share-class suffix fallback
# ---------------------------------------------------------------------------

def test_generic_suffix_fallback_uses_primary_when_known():
    # NVR is in SP500_GICS as Consumer Cyclical (line 137). NVR.B isn't
    # in the static map. The suffix fallback should resolve to NVR's sector.
    assert "NVR" in SP500_GICS  # baseline assertion
    sector, _ = apply_sector_override("NVR.B")
    assert sector == "Consumer Cyclical"


def test_generic_suffix_fallback_returns_unknown_for_unknown_primary():
    # XYZQ.B has no primary in any map, so falls to "Unknown" (Tier 3).
    sector, _ = apply_sector_override("UNKNOWN.B")
    assert sector == "Unknown"


# ---------------------------------------------------------------------------
# apply_sector_override — non-share-class behavior preserved
# ---------------------------------------------------------------------------

def test_aapl_still_resolves_correctly():
    sector, _ = apply_sector_override("AAPL")
    assert sector == "Technology"


def test_apply_with_explicit_fmp_sector_still_normalizes():
    """Symbol not in any map; falls through to FMP normalization."""
    sector, _ = apply_sector_override("UNKNOWNTICKER", sector="Energy")
    assert sector == "Energy"


def test_apply_with_no_sector_returns_unknown():
    sector, _ = apply_sector_override("UNKNOWNTICKER")
    assert sector == "Unknown"
