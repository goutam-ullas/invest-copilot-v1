# services/api/tests/test_scenario_rigor_eval.py
"""Tests for Phase 7.12a Scenario Rigor eval dimension.

Covers 5 scorers in app.evals.scenario_rigor_eval:
  - eval_scenario_coherence
  - eval_method_disagreement
  - eval_consensus_pt_inclusion
  - eval_ebt_fallback_hit_rate (currently stubbed — skip expected)
  - eval_optionality_evidence_quality

Each test class:
  - no-rows → skipped
  - happy path (clean rows) → passed
  - degenerate rows → failed
  - pre-7.5 rows filtered out (no per_scenario_assumptions / thesis_canonical)
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, text

from app.evals import scenario_rigor_eval as sre


def _create_analyst_rankings(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS analyst_rankings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            region TEXT DEFAULT 'us',
            user_id TEXT,
            analyst_view TEXT,
            conviction INTEGER,
            upside_pct REAL,
            run_ts TEXT,
            checklist_json TEXT,
            price_snapshot TEXT,
            thesis TEXT,
            updated_at TEXT
        )
    """))


@pytest.fixture
def empty_engine():
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as conn:
        _create_analyst_rankings(conn)
    return eng


def _seed_row(conn, symbol: str, checklist: dict, days_ago: int = 7) -> None:
    ts = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
    conn.execute(
        text("""
            INSERT INTO analyst_rankings (symbol, region, run_ts, checklist_json)
            VALUES (:sym, 'us', :ts, :cj)
        """),
        {"sym": symbol, "ts": ts, "cj": json.dumps(checklist)},
    )


def _clean_psa(growth=(0.05, 0.15, 0.25), margin=(0.10, 0.18, 0.25),
               wacc=(200, 0, -100)) -> dict:
    """Build a coherent per_scenario_assumptions bundle."""
    scenarios = ("bear", "base", "bull")
    return {
        scenarios[i]: {
            "growth_cagr": growth[i],
            "margin_y5": margin[i],
            "wacc_risk_premium_bps": wacc[i],
            "catalyst": f"{scenarios[i].title()} catalyst: named event Q{i+1} 2027",
            "evidence_citations": ["cite_A", "cite_B"],
            "rationale": f"{scenarios[i]} rationale",
        }
        for i in range(3)
    }


def _clean_method_prices(base_prices=(80, 100, 120, 110, None)) -> dict:
    """Build per_scenario_method_prices with all 5 methods on base."""
    dcf, fpe, peer, consensus, peg = base_prices
    def _scenario(scale: float) -> dict:
        return {
            "dcf": dcf * scale if dcf is not None else None,
            "forward_pe": fpe * scale if fpe is not None else None,
            "peer": peer * scale if peer is not None else None,
            "consensus": consensus * scale if consensus is not None else None,
            "peg": peg * scale if peg is not None else None,
        }
    return {"bear": _scenario(0.8), "base": _scenario(1.0), "bull": _scenario(1.25)}


def _clean_row(symbol: str = "AAPL", with_consensus: bool = True) -> dict:
    return {
        "per_scenario_assumptions": _clean_psa(),
        "per_scenario_method_prices": _clean_method_prices(),
        "thesis_canonical": "Clean thesis long enough to pass checks." * 3,
        "variant_perception": "Consensus misses the catalyst; "
                              "our scenarios triangulate the mispricing.",
        "sell_side_pt": 105.0 if with_consensus else None,
    }


# ---------------------------------------------------------------------------
# TestScenarioCoherence
# ---------------------------------------------------------------------------

class TestScenarioCoherence:
    def test_no_rows_skipped(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        r = sre.eval_scenario_coherence()
        assert r["ok"] is True
        assert r.get("skipped") is True

    def test_filters_pre_75_rows(self, empty_engine, monkeypatch):
        """Rows without per_scenario_assumptions + thesis_canonical are excluded."""
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            # 15 legacy rows (no Phase 7.5+ markers) — should be skipped
            for i in range(15):
                _seed_row(conn, f"LEGACY{i}", {"debate_used": True, "thesis": "x"})
        r = sre.eval_scenario_coherence()
        assert r["ok"] is True
        assert r.get("skipped") is True

    def test_happy_path_passes(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(15):
                _seed_row(conn, f"SYM{i}", _clean_row(f"SYM{i}"))
        r = sre.eval_scenario_coherence()
        assert r["ok"] is True
        assert r["passed"] is True, r["failures"]
        assert r["metrics"]["pass_rate"] == 1.0
        assert r["metrics"]["rows_scanned"] == 15

    def test_growth_ordering_violation_fails(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            # All 12 rows have bear > bull (inverted growth)
            bad = _clean_row()
            bad["per_scenario_assumptions"] = _clean_psa(growth=(0.30, 0.15, 0.05))
            for i in range(12):
                _seed_row(conn, f"SYM{i}", bad)
        r = sre.eval_scenario_coherence()
        assert r["ok"] is True
        assert r["passed"] is False
        assert any("growth_cagr ordering" in f for f in r["failures"])

    def test_thin_catalyst_fails(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            bad = _clean_row()
            bad["per_scenario_assumptions"]["base"]["catalyst"] = "x"  # too short
            for i in range(12):
                _seed_row(conn, f"SYM{i}", bad)
        r = sre.eval_scenario_coherence()
        assert r["passed"] is False
        assert any("catalyst" in f for f in r["failures"])


# ---------------------------------------------------------------------------
# TestMethodDisagreement
# ---------------------------------------------------------------------------

class TestMethodDisagreement:
    def test_no_rows_skipped(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        r = sre.eval_method_disagreement()
        assert r["ok"] is True
        assert r.get("skipped") is True

    def test_healthy_dispersion_passes(self, empty_engine, monkeypatch):
        """Prices at 90/100/110/105 → CV ≈ 0.08, >0.05 threshold."""
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(12):
                _seed_row(conn, f"SYM{i}", _clean_row())
        r = sre.eval_method_disagreement()
        assert r["ok"] is True
        assert r["passed"] is True, r["failures"]
        assert r["metrics"]["any_disagreement_rate"] > 0

    def test_monotone_fails(self, empty_engine, monkeypatch):
        """All methods return the exact same price → no disagreement → fail."""
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            row = _clean_row()
            # Force all methods to identical price
            identical = {"dcf": 100.0, "forward_pe": 100.0, "peer": 100.0,
                         "consensus": 100.0, "peg": 100.0}
            row["per_scenario_method_prices"] = {
                "bear": identical, "base": identical, "bull": identical,
            }
            for i in range(12):
                _seed_row(conn, f"SYM{i}", row)
        r = sre.eval_method_disagreement()
        assert r["passed"] is False
        assert any("monotone" in f for f in r["failures"])

    def test_catastrophic_fails(self, empty_engine, monkeypatch):
        """CV > 0.80 on all rows → catastrophic disagreement → fail."""
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            row = _clean_row()
            row["per_scenario_method_prices"] = {
                "bear": {"dcf": 5, "forward_pe": 500, "peer": 250, "consensus": 10, "peg": None},
                "base": {"dcf": 5, "forward_pe": 500, "peer": 250, "consensus": 10, "peg": None},
                "bull": {"dcf": 5, "forward_pe": 500, "peer": 250, "consensus": 10, "peg": None},
            }
            for i in range(12):
                _seed_row(conn, f"SYM{i}", row)
        r = sre.eval_method_disagreement()
        assert r["passed"] is False
        assert any("catastrophic" in f for f in r["failures"])


# ---------------------------------------------------------------------------
# TestConsensusPtInclusion
# ---------------------------------------------------------------------------

class TestConsensusPtInclusion:
    def test_no_rows_skipped(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        r = sre.eval_consensus_pt_inclusion()
        assert r["ok"] is True
        assert r.get("skipped") is True

    def test_happy_path_passes(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(15):
                _seed_row(conn, f"SYM{i}", _clean_row(with_consensus=True))
        r = sre.eval_consensus_pt_inclusion()
        assert r["passed"] is True, r["failures"]
        assert r["metrics"]["inclusion_rate"] == 1.0

    def test_no_sell_side_pt_skipped(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(15):
                _seed_row(conn, f"SYM{i}", _clean_row(with_consensus=False))
        r = sre.eval_consensus_pt_inclusion()
        assert r.get("skipped") is True
        assert "sell_side_pt" in r["reason"]

    def test_low_inclusion_fails(self, empty_engine, monkeypatch):
        """sell_side_pt present but method_prices.consensus missing on all rows."""
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(15):
                row = _clean_row(with_consensus=True)
                # Strip consensus from method_prices to simulate non-blending
                for s in ("bear", "base", "bull"):
                    row["per_scenario_method_prices"][s]["consensus"] = None
                _seed_row(conn, f"SYM{i}", row)
        r = sre.eval_consensus_pt_inclusion()
        assert r["passed"] is False
        assert any("inclusion rate" in f for f in r["failures"])


# ---------------------------------------------------------------------------
# TestEbtFallbackHitRate — currently stubbed
# ---------------------------------------------------------------------------

class TestEbtFallbackHitRate:
    def test_returns_stub_skip(self):
        """Scorer is stubbed until `_margin_source` lands in checklist_json."""
        r = sre.eval_ebt_fallback_hit_rate()
        assert r["ok"] is True
        assert r.get("skipped") is True
        assert "margin_source" in r["reason"]


# ---------------------------------------------------------------------------
# TestOptionalityEvidenceQuality
# ---------------------------------------------------------------------------

class TestOptionalityEvidenceQuality:
    def test_no_rows_skipped(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        r = sre.eval_optionality_evidence_quality()
        assert r["ok"] is True
        assert r.get("skipped") is True

    def test_no_optionality_rows_skipped(self, empty_engine, monkeypatch):
        """All rows lack optionality block → skip (not evaluated)."""
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(15):
                _seed_row(conn, f"SYM{i}", _clean_row())
        r = sre.eval_optionality_evidence_quality()
        assert r.get("skipped") is True
        assert "optionality" in r["reason"]

    def test_clean_optionality_passes(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(12):
                row = _clean_row()
                # TAM study mechanism referenced in variant_perception
                row["variant_perception"] = (
                    "Consensus understates the robotaxi TAM opportunity "
                    "which our scenarios explicitly value."
                )
                row["per_scenario_assumptions"]["bull"]["optionality"] = {
                    "value_per_share": 30.0,
                    "evidence": [
                        {
                            "mechanism": "robotaxi TAM study from BCG sizes 5M fleet",
                            "magnitude_source": "tam_study",
                            "value_per_share": 30.0,
                        },
                    ],
                }
                _seed_row(conn, f"SYM{i}", row)
        r = sre.eval_optionality_evidence_quality()
        assert r["passed"] is True, r["failures"]
        assert r["metrics"]["optionality_rows"] == 12
        assert r["metrics"]["pass_rate"] == 1.0

    def test_short_mechanism_fails(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(12):
                row = _clean_row()
                row["per_scenario_assumptions"]["bull"]["optionality"] = {
                    "value_per_share": 30.0,
                    "evidence": [
                        {
                            "mechanism": "too short",  # <20 chars
                            "magnitude_source": "tam_study",
                            "value_per_share": 30.0,
                        },
                    ],
                }
                _seed_row(conn, f"SYM{i}", row)
        r = sre.eval_optionality_evidence_quality()
        assert r["passed"] is False
        assert any("mechanism" in f for f in r["failures"])

    def test_bad_magnitude_source_fails(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(12):
                row = _clean_row()
                row["per_scenario_assumptions"]["bull"]["optionality"] = {
                    "value_per_share": 30.0,
                    "evidence": [
                        {
                            "mechanism": "robotaxi TAM study from BCG sizes 5M fleet",
                            "magnitude_source": "vibes",  # not in enum
                            "value_per_share": 30.0,
                        },
                    ],
                }
                _seed_row(conn, f"SYM{i}", row)
        r = sre.eval_optionality_evidence_quality()
        assert r["passed"] is False
        assert any("magnitude_source" in f for f in r["failures"])

    def test_sum_divergence_fails(self, empty_engine, monkeypatch):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        with empty_engine.begin() as conn:
            for i in range(12):
                row = _clean_row()
                row["variant_perception"] = "robotaxi optionality"
                row["per_scenario_assumptions"]["bull"]["optionality"] = {
                    "value_per_share": 30.0,  # declared
                    "evidence": [
                        {
                            "mechanism": "robotaxi TAM study from BCG sizes 5M fleet",
                            "magnitude_source": "tam_study",
                            "value_per_share": 10.0,  # only 10 — diverges >5%
                        },
                    ],
                }
                _seed_row(conn, f"SYM{i}", row)
        r = sre.eval_optionality_evidence_quality()
        assert r["passed"] is False
        assert any("diverges" in f for f in r["failures"])


# ---------------------------------------------------------------------------
# Shape regression — every scorer returns the standard dict
# ---------------------------------------------------------------------------

class TestResultShape:
    @pytest.mark.parametrize("scorer_name", [
        "eval_scenario_coherence",
        "eval_method_disagreement",
        "eval_consensus_pt_inclusion",
        "eval_ebt_fallback_hit_rate",
        "eval_optionality_evidence_quality",
    ])
    def test_result_shape(self, empty_engine, monkeypatch, scorer_name):
        monkeypatch.setattr(sre, "get_engine", lambda: empty_engine)
        scorer = getattr(sre, scorer_name)
        r = scorer()
        assert isinstance(r, dict)
        assert r.get("ok") is True
        assert "metrics" in r
        assert "failures" in r
        assert isinstance(r["failures"], list)
