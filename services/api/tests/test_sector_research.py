"""Tests for sector_research assembler."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations
from app.engines.sector_research import build_sector_research, _normalize_sector, GICS_SECTORS


@pytest.fixture
def db_engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    return eng


class TestNormalizeSector:
    def test_taxonomy_a_to_b(self):
        assert _normalize_sector("Information Technology") == "Technology"
        assert _normalize_sector("Health Care") == "Healthcare"
        assert _normalize_sector("Financials") == "Financial Services"
        assert _normalize_sector("Consumer Discretionary") == "Consumer Cyclical"
        assert _normalize_sector("Consumer Staples") == "Consumer Defensive"
        assert _normalize_sector("Materials") == "Basic Materials"

    def test_already_normalized(self):
        assert _normalize_sector("Technology") == "Technology"
        assert _normalize_sector("Healthcare") == "Healthcare"
        assert _normalize_sector("Energy") == "Energy"

    def test_pass_through_unknown(self):
        assert _normalize_sector("Unknown Sector") == "Unknown Sector"


class TestBuildSectorResearch:
    def test_returns_ok_with_empty_db(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.sector_research.get_engine", lambda: db_engine)
        result = build_sector_research()
        assert result["ok"] is True
        assert len(result["sectors"]) == len(GICS_SECTORS)
        # All sectors present even with no data
        sector_names = {s["sector"] for s in result["sectors"]}
        assert sector_names == set(GICS_SECTORS)

    def test_sectors_have_expected_fields(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.sector_research.get_engine", lambda: db_engine)
        result = build_sector_research()
        for s in result["sectors"]:
            assert "sector" in s
            assert "composite_score" in s
            assert "recommendation" in s
            assert "rotation" in s
            assert "valuations" in s
            assert "portfolio_weight" in s
            assert "benchmark_weight" in s
            assert "delta" in s
            assert "industries" in s

    def test_with_sector_strategy_data(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.sector_research.get_engine", lambda: db_engine)
        # Insert a sector_strategy row using Taxonomy A name
        with db_engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO sector_strategy (sector, as_of_date, composite_score, recommendation, confidence)
                VALUES ('Information Technology', '2026-06-01', 0.42, 'overweight', 0.7)
            """))
        result = build_sector_research()
        # Should be normalized to Taxonomy B
        tech = next((s for s in result["sectors"] if s["sector"] == "Technology"), None)
        assert tech is not None
        assert tech["composite_score"] == 0.42
        assert tech["recommendation"] == "overweight"

    def test_regime_included(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.sector_research.get_engine", lambda: db_engine)
        result = build_sector_research()
        # regime key exists (may be None if no data)
        assert "regime" in result

    def test_benchmark_weights_normalized(self, db_engine, monkeypatch):
        monkeypatch.setattr("app.engines.sector_research.get_engine", lambda: db_engine)
        result = build_sector_research()
        tech = next((s for s in result["sectors"] if s["sector"] == "Technology"), None)
        assert tech is not None
        # SP500 weights use Taxonomy A ("Information Technology" = 31%)
        # Should be mapped to Technology in the result
        assert tech["benchmark_weight"] is not None
        assert tech["benchmark_weight"] > 0.2  # Tech is ~31% of S&P 500


class TestGicsSectors:
    def test_eleven_sectors(self):
        assert len(GICS_SECTORS) == 11

    def test_canonical_names(self):
        # These are Taxonomy B names
        assert "Technology" in GICS_SECTORS
        assert "Healthcare" in GICS_SECTORS
        assert "Financial Services" in GICS_SECTORS
        assert "Consumer Cyclical" in GICS_SECTORS
        assert "Consumer Defensive" in GICS_SECTORS
        assert "Basic Materials" in GICS_SECTORS
        # Taxonomy A names should NOT be present
        assert "Information Technology" not in GICS_SECTORS
        assert "Health Care" not in GICS_SECTORS
