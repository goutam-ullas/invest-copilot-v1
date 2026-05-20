"""Tests for app.engines.publisher_credibility.

D7.c (2026-05-20) — verifies the publisher-tier classifier maps known
news sources to the right credibility tier and applies sensible weights.
"""
from __future__ import annotations

import pytest

from app.engines.publisher_credibility import (
    tier_for_publisher,
    weight_for_publisher,
    label_for_tier,
    classify_article,
    TIER_WEIGHTS,
)


@pytest.mark.parametrize(
    "name,expected_tier",
    [
        # Tier 1 — investment-grade
        ("Reuters", 1),
        ("REUTERS", 1),
        ("Bloomberg", 1),
        ("Wall Street Journal", 1),
        ("WSJ", 1),
        ("AP", 1),
        ("Associated Press", 1),
        ("Financial Times", 1),
        ("CNBC", 1),
        ("MarketWatch", 1),
        # Tier 2 — semi-pro
        ("Benzinga", 2),
        ("benzinga", 2),
        ("Seeking Alpha", 2),
        ("Forbes", 2),
        ("Business Insider", 2),
        ("Barron's", 2),
        ("Yahoo Finance", 2),
        # Tier 3 — retail / opinion
        ("The Motley Fool", 3),
        ("Motley Fool", 3),
        ("Investing.com", 3),
        ("Zacks", 3),
        ("Simply Wall St", 3),
        ("FX Leaders", 3),
        ("MoneyCheck", 3),
        ("TipRanks", 3),
        # Tier 4 — PR wires
        ("PRNewswire", 4),
        ("PR Newswire", 4),
        ("GlobeNewswire", 4),
        ("GlobeNewswire Inc.", 4),
        ("BusinessWire", 4),
        ("Business Wire", 4),
        # Polygon-source-prefixed format
        ("polygon:Benzinga", 2),
        ("polygon:The Motley Fool", 3),
        ("polygon:Reuters", 1),
        # Unknown — Tier 0
        ("Random Blog 42", 0),
        ("", 0),
        (None, 0),
    ],
)
def test_tier_for_publisher(name, expected_tier):
    assert tier_for_publisher(name) == expected_tier


def test_weight_for_publisher_ordering():
    """Weights should monotonically decrease T1 > T2 > T3 > T4."""
    assert weight_for_publisher("Reuters") > weight_for_publisher("Benzinga")
    assert weight_for_publisher("Benzinga") > weight_for_publisher("The Motley Fool")
    assert weight_for_publisher("The Motley Fool") > weight_for_publisher("PRNewswire")


def test_weight_for_unknown_publisher_falls_back_to_tier_3():
    """Unknown publishers should not be given Tier 1 weight by default."""
    unknown_w = weight_for_publisher("Random Blog 42")
    # Per the design, unknown maps to Tier 0 with same weight as Tier 3.
    assert unknown_w == TIER_WEIGHTS[3]
    assert unknown_w < weight_for_publisher("Reuters")


def test_label_for_tier():
    assert label_for_tier(1) == "investment-grade"
    assert label_for_tier(2) == "semi-pro financial"
    assert label_for_tier(3) == "retail / opinion"
    assert label_for_tier(4) == "press wire"
    assert label_for_tier(0) == "unknown source"


def test_classify_article_annotates_existing_fields():
    art = {"source": "Reuters", "headline": "AAPL beats", "id": 7}
    out = classify_article(art)
    assert out["headline"] == "AAPL beats"  # preserved
    assert out["id"] == 7
    assert out["credibility_tier"] == 1
    assert out["credibility_label"] == "investment-grade"
    assert out["credibility_weight"] == 1.0


def test_classify_article_no_source():
    art = {"headline": "Some news"}
    out = classify_article(art)
    assert out["credibility_tier"] == 0
    assert out["credibility_label"] == "unknown source"


def test_classify_article_polygon_prefixed_source():
    """polygon:Benzinga format should map to Tier 2 (the underlying publisher)."""
    art = {"source": "polygon:Benzinga"}
    out = classify_article(art)
    assert out["credibility_tier"] == 2
    assert out["credibility_label"] == "semi-pro financial"
