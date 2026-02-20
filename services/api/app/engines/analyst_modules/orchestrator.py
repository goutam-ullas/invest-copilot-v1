from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .models import AnalystContext, EvidencePacket, FactSignals, RankingResult, ValuationOutput


class AnalystOrchestrator:
    """Thin module boundary around the monolithic analyst engine.

    This is intentionally incremental: existing legacy functions still compute
    results, while this orchestrator defines stable interfaces for future splits.
    """

    def __init__(self, legacy_module: Any):
        self.legacy = legacy_module

    def build_evidence(self, ctx: AnalystContext) -> EvidencePacket:
        rows = self.legacy._fetch_evidence(ctx.symbol)
        return EvidencePacket(symbol=ctx.symbol, items=list(rows or []))

    def build_facts_signals(self, ctx: AnalystContext, evidence: EvidencePacket) -> FactSignals:
        vals = self.legacy._facts_signals(ctx.symbol)
        if isinstance(vals, dict):
            return FactSignals(symbol=ctx.symbol, values=vals)
        return FactSignals(symbol=ctx.symbol, values={"raw": vals})

    def run_valuation(self, ctx: AnalystContext, signals: FactSignals) -> ValuationOutput:
        vals = self.legacy._compute_valuation_signals(ctx.symbol)
        if not isinstance(vals, dict):
            vals = {"raw": vals}
        return ValuationOutput(
            symbol=ctx.symbol,
            fair_value_low=vals.get("target_low"),
            fair_value_high=vals.get("target_high"),
            values=vals,
        )

    def rank(self, ctx: AnalystContext, signals: FactSignals, valuation: ValuationOutput) -> RankingResult:
        merged = dict(signals.values)
        merged.update(valuation.values)
        score = float(self.legacy._score_from_signals(merged))
        action = self.legacy._final_action_from_components(
            self.legacy._score_quality_component(merged),
            self.legacy._score_valuation_component(merged),
            self.legacy._score_risk_component(merged),
        )
        reason = self.legacy._build_rank_reason(merged)
        return RankingResult(symbol=ctx.symbol, score=score, action=action, reason=reason, payload=merged)

    def snapshot(self, ranking: RankingResult) -> dict[str, Any]:
        return asdict(ranking)
