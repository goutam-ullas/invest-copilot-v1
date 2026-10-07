"use client";

import { FanChart } from "@/components/charts/FanChart";
import { MetricCard } from "@/components/charts/MetricCard";
import { useFormat } from "@/lib/useFormat";

export function MonteCarloInline({ data }: { data: any }) {
  const { fmtC } = useFormat();
  if (!data) return <div className="inlineEmpty">No simulation data</div>;

  // Build fan chart data from sample_paths or percentile data
  const paths = data.sample_paths || data.percentile_paths || [];
  const currentValue = data.current_value || 0;

  // If we have percentile data, use it directly
  let fanData: any[] = [];
  if (data.p5_path && data.median_path && data.p95_path) {
    fanData = data.median_path.map((_: any, i: number) => ({
      day: Math.round((i / data.median_path.length) * (data.horizon_days || 126)),
      p5: data.p5_path[i] || 0,
      p25: data.p25_path?.[i] || data.p5_path[i] || 0,
      median: data.median_path[i] || 0,
      p75: data.p75_path?.[i] || data.p95_path[i] || 0,
      p95: data.p95_path[i] || 0,
    }));
  } else {
    // Synthesize from summary stats
    const horizon = data.horizon_days || 126;
    const medianReturn = data.median_return_pct || 0;
    const p5Return = data.p5_return_pct || (medianReturn - 20);
    const p95Return = data.p95_return_pct || (medianReturn + 30);
    const p25Return = (medianReturn + p5Return) / 2;
    const p75Return = (medianReturn + p95Return) / 2;

    const steps = 10;
    for (let i = 0; i <= steps; i++) {
      const frac = i / steps;
      fanData.push({
        day: Math.round(frac * horizon),
        p5: currentValue * (1 + (p5Return / 100) * frac),
        p25: currentValue * (1 + (p25Return / 100) * frac),
        median: currentValue * (1 + (medianReturn / 100) * frac),
        p75: currentValue * (1 + (p75Return / 100) * frac),
        p95: currentValue * (1 + (p95Return / 100) * frac),
      });
    }
  }

  const probLoss = data.prob_loss || 0;
  const medianReturn = data.median_return_pct || 0;
  const maxDD = data.max_drawdown_median || 0;

  return (
    <div>
      {fanData.length > 0 && <FanChart data={fanData} currentValue={currentValue} height={280} />}

      <div className="vizMetricRow">
        <MetricCard
          label="Prob. of Loss"
          value={`${(probLoss * 100).toFixed(0)}%`}
          severity={probLoss > 0.5 ? "critical" : probLoss > 0.3 ? "warning" : "info"}
        />
        <MetricCard
          label="Median Return"
          value={`${medianReturn >= 0 ? "+" : ""}${medianReturn.toFixed(1)}%`}
          severity={medianReturn >= 0 ? "positive" : "warning"}
        />
        <MetricCard
          label="Max Drawdown"
          value={`${(Math.abs(maxDD) * (Math.abs(maxDD) < 1 ? 100 : 1)).toFixed(0)}%`}
          severity={Math.abs(maxDD) > 0.25 ? "warning" : "info"}
        />
        {data.median_value && (
          <MetricCard
            label="Median Value"
            value={fmtC(data.median_value, undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 })}
          />
        )}
      </div>
    </div>
  );
}
