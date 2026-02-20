from __future__ import annotations

from datetime import datetime, timezone

from app.engines.analyst_modules.pipeline import prepare_symbol_inputs


def test_prepare_symbol_inputs_uses_universe_run_ts_for_evidence_and_facts():
    screener_run_ts = datetime(2026, 2, 18, 10, 0, tzinfo=timezone.utc)
    universe_run_ts = datetime(2026, 2, 14, 16, 14, tzinfo=timezone.utc)
    seen: dict[str, datetime] = {}

    def _compute_price_bundle(**kwargs):
        return {
            "price_snapshot": None,
            "price_signals": {"available": False},
            "price_sanity": "unknown",
            "price_sanity_detail": "missing",
            "sell_side_consensus": None,
            "history_points": 0,
            "fetch_errors": [],
        }

    def _fetch_evidence(symbol: str, ref_ts: datetime):
        seen["evidence_ref_ts"] = ref_ts
        return []

    def _facts_signals(symbol: str, ref_ts: datetime):
        seen["facts_ref_ts"] = ref_ts
        return {"enabled": True, "availability": {"revenue_points": 0, "profit_points": 0, "fcf_points": 0}}

    out = prepare_symbol_inputs(
        symbol="TEST",
        row={"symbol": "TEST", "universe_run_ts": universe_run_ts},
        region="us",
        screener_run_ts=screener_run_ts,
        sector="Tech",
        sector_medians={},
        facts_enabled=True,
        compute_price_bundle=_compute_price_bundle,
        fetch_evidence=_fetch_evidence,
        facts_signals=_facts_signals,
        compute_valuation_signals=lambda **kwargs: {},
        compute_target_range=lambda **kwargs: {"available": False},
        valuation_gap_label=lambda x: ("unknown", 0.3),
        make_checklist_base=lambda evidence, facts_meta: {},
        safe_float=lambda x: None,
        safe_pct=lambda x: None,
    )

    assert out["facts_out"]["enabled"] is True
    assert seen["evidence_ref_ts"] == universe_run_ts
    assert seen["facts_ref_ts"] == universe_run_ts
