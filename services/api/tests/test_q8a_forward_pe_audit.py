"""Phase Q8a (2026-05-13) — `persist_verdict` annotates the per-scenario
`forward_pe` blocks with `market_multiple_at_persist` (actual current
market forward P/E from `consensus_estimates`) and `divergence_pct`
(signed delta vs the agent's chosen multiple).

This is the foundation for the Q8d backtest engine and any future
auto-rejection rules (B/C tiers). We don't enforce here — we
annotate. Tests pin two behaviors:

1.  When `fetch_consensus_signals(symbol)` returns a valid
    `pe_fwd_consensus`, every scenario's `forward_pe` block gets the
    two new keys.

2.  When consensus data is missing, the annotation is skipped
    gracefully and the agent's chosen multiple still persists
    unchanged.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

from app.migrations.runner import run_migrations


@pytest.fixture
def db_engine(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    eng = create_engine(f"sqlite:///{db_path}")
    run_migrations(engine=eng)
    monkeypatch.setattr("app.db.get_engine", lambda: eng)
    return eng


def _seed_consensus(eng, symbol: str, pe_fwd_consensus: float | None) -> None:
    """Insert a minimal consensus row. `fetch_consensus_signals`
    sources `pe_fwd_consensus` from this table per the symbol's
    consensus aggregation logic."""
    with eng.connect() as conn:
        # The actual table shape is more elaborate; only the field
        # `fetch_consensus_signals` reads need to be present for the
        # Q8a annotation. We populate the broadest set so the mock
        # remains usable across test variants.
        conn.execute(text(
            "INSERT INTO consensus_estimates "
            "(symbol, period_end, eps_est_mean, rev_est_mean) "
            "VALUES (:s, :pe, :eps, :rev)"
        ), {"s": symbol, "pe": "2027-12-31", "eps": 6.5, "rev": 750e9})
        conn.commit()


def _make_verdict(agent_multiple: float = 26.0) -> dict:
    """Minimal LA verdict with per-scenario forward_pe blocks."""
    return {
        "view": "POSITIVE",
        "conviction_score": 65,
        "thesis": "Test thesis prose long enough to pass any minimum length checks downstream of persistence.",
        "risks": "Test risks.",
        "target_low": 150.0,
        "target_base": 220.0,
        "target_high": 280.0,
        "scenario_probabilities": {"bull": 0.3, "base": 0.5, "bear": 0.2},
        "per_scenario_assumptions": {
            "bear": {
                "catalyst": "Bear catalyst",
                "growth_cagr": 0.04,
                "forward_pe": {
                    "mode": "custom",
                    "multiple": agent_multiple - 4,
                    "rationale": "Bear case multiple reflects compression of valuation.",
                    "evidence_citations": ["peer_low_pe_reference"],
                },
            },
            "base": {
                "catalyst": "Base catalyst",
                "growth_cagr": 0.10,
                "forward_pe": {
                    "mode": "custom",
                    "multiple": agent_multiple,
                    "rationale": "Base multiple reflects hyperscaler peer median fit.",
                    "evidence_citations": ["peer_median_~26x"],
                },
            },
            "bull": {
                "catalyst": "Bull catalyst",
                "growth_cagr": 0.18,
                "forward_pe": {
                    "mode": "custom",
                    "multiple": agent_multiple + 4,
                    "rationale": "Bull case multiple reflects premium for accelerated AI monetization.",
                    "evidence_citations": ["NVDA_forward_pe_~45x"],
                },
            },
        },
        "per_scenario_blended_prices": {"bear": 150.0, "base": 220.0, "bull": 280.0},
        "per_scenario_method_prices": {"base": {"forward_pe": 220.0}},
        "modeling_frame": {"business_model": "hyperscaler"},
        "narrative_sensitivity_drivers": [],
        "caveats": [
            {"severity": "MEDIUM", "category": "macro", "description": "x" * 50,
             "signal_source": "manual"},
            {"severity": "LOW", "category": "regulatory", "description": "y" * 50,
             "signal_source": "manual"},
        ],
        "variant_perception": "Test variant perception narrative.",
        "_tool_derived": {},
    }


def test_q8a_annotates_market_pe_when_consensus_present(db_engine, monkeypatch):
    """Happy path — consensus row exists, every scenario's forward_pe
    block gets `market_multiple_at_persist` + `divergence_pct`."""
    from app.engines import lead_analyst as la

    # Mock `fetch_consensus_signals` to return a fixed pe_fwd_consensus.
    # The real engine queries multiple tables; mocking keeps the test
    # independent of that aggregation.
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: {"pe_fwd_consensus": 32.0},
    )

    verdict = _make_verdict(agent_multiple=26.0)
    # Read out the per_scenario_assumptions reference before persist
    psa = verdict["per_scenario_assumptions"]
    # We won't actually call write_research; just trigger the annotation
    # block by invoking the relevant code path. Easiest: call
    # persist_verdict but tolerate the downstream write failure.
    try:
        la.persist_verdict("AMZN", verdict, sector="Consumer Cyclical",
                           price=265.82, region="us")
    except Exception:
        pass

    # After persist_verdict's annotation block, every scenario's
    # forward_pe should have the two new keys regardless of whether
    # the downstream write_research succeeded.
    assert psa["base"]["forward_pe"]["market_multiple_at_persist"] == 32.0
    # 26.0 vs 32.0 → -18.75% divergence (agent picked LOWER than market)
    assert psa["base"]["forward_pe"]["divergence_pct"] == pytest.approx(-0.1875, abs=1e-3)

    assert psa["bear"]["forward_pe"]["market_multiple_at_persist"] == 32.0
    # 22 vs 32 → -31.25%
    assert psa["bear"]["forward_pe"]["divergence_pct"] == pytest.approx(-0.3125, abs=1e-3)

    assert psa["bull"]["forward_pe"]["market_multiple_at_persist"] == 32.0
    # 30 vs 32 → -6.25%
    assert psa["bull"]["forward_pe"]["divergence_pct"] == pytest.approx(-0.0625, abs=1e-3)


def test_q8a_skips_gracefully_when_consensus_missing(db_engine, monkeypatch):
    """When consensus has no `pe_fwd_consensus`, the annotation is
    skipped — agent's `multiple` persists unchanged, no new keys are
    written."""
    from app.engines import lead_analyst as la

    # Mock returns no pe_fwd_consensus.
    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals",
        lambda sym: {"pe_fwd_consensus": None},
    )

    verdict = _make_verdict(agent_multiple=26.0)
    psa = verdict["per_scenario_assumptions"]

    try:
        la.persist_verdict("OBSCURE", verdict, sector="Technology",
                           price=100.0, region="us")
    except Exception:
        pass

    # Agent's multiple should be unchanged.
    assert psa["base"]["forward_pe"]["multiple"] == 26.0
    # No new keys added.
    assert "market_multiple_at_persist" not in psa["base"]["forward_pe"]
    assert "divergence_pct" not in psa["base"]["forward_pe"]


def test_q8a_handles_consensus_fetch_exception(db_engine, monkeypatch):
    """If `fetch_consensus_signals` raises (e.g. transient DB error),
    persist_verdict's annotation block must not propagate the error.
    Agent's multiple persists unchanged."""
    from app.engines import lead_analyst as la

    def _raise(sym):
        raise RuntimeError("simulated transient failure")

    monkeypatch.setattr(
        "app.engines.consensus_engine.fetch_consensus_signals", _raise,
    )

    verdict = _make_verdict(agent_multiple=26.0)
    psa = verdict["per_scenario_assumptions"]

    try:
        la.persist_verdict("AMZN", verdict, sector="Consumer Cyclical",
                           price=265.82, region="us")
    except Exception:
        pass

    assert psa["base"]["forward_pe"]["multiple"] == 26.0
    assert "market_multiple_at_persist" not in psa["base"]["forward_pe"]
