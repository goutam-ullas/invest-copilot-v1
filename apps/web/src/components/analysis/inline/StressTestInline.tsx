"use client";

import { ScenarioWaterfall } from "@/components/charts/ScenarioWaterfall";
import { MetricCard } from "@/components/charts/MetricCard";
import { useFormat } from "@/lib/useFormat";

const SCENARIO_LABELS: Record<string, string> = {
  market_crash: "Market Crash",
  rate_spike: "Rate Spike",
  tech_crash: "Tech Crash",
  recession: "Recession",
};

function normPct(v: number): number {
  return Math.round(v * (Math.abs(v) < 1 ? 100 : 1));
}

export function StressTestInline({ data }: { data: any }) {
  const { fmtC } = useFormat();
  if (!data) return <div className="inlineEmpty">No stress test data</div>;

  // Build scenario chart data
  const scenarios = data.scenarios
    ? Object.entries(data.scenarios).map(([key, val]: [string, any]) => ({
        name: SCENARIO_LABELS[key] || key.replace(/_/g, " "),
        portfolio: normPct(val?.estimated_total_loss_pct || 0),
        benchmark: normPct(val?.benchmark_impact_pct || 0),
      }))
    : data.scenario
      ? [{
          name: SCENARIO_LABELS[data.scenario] || data.scenario,
          portfolio: normPct(data.estimated_total_loss_pct || 0),
          benchmark: normPct(data.benchmark_impact_pct || 0),
        }]
      : [];

  // Worst positions from first scenario or top-level
  const scenarioValues = Object.values(data.scenarios || {}) as any[];
  const worst = (data.worst_positions || scenarioValues[0]?.worst_positions || []).slice(0, 4);

  return (
    <div>
      {scenarios.length > 0 && <ScenarioWaterfall data={scenarios} height={240} />}

      {worst.length > 0 && (
        <div className="vizMetricRow">
          {worst.map((pos: any) => {
            const rawLoss = pos.loss_pct ?? pos.estimated_loss_pct ?? 0;
            const lossPct = Math.abs(rawLoss) < 1 ? Math.abs(rawLoss) * 100 : Math.abs(rawLoss);
            const dollarLoss = pos.dollar_impact ?? pos.estimated_loss ?? 0;
            return (
              <MetricCard
                key={pos.symbol}
                label={pos.symbol}
                value={`-${lossPct.toFixed(0)}%`}
                sublabel={dollarLoss ? fmtC(-Math.abs(dollarLoss), undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 }) : undefined}
                severity={lossPct > 50 ? "critical" : lossPct > 30 ? "warning" : "info"}
                compact
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
