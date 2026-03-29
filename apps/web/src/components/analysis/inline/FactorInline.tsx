"use client";

import { FactorRadar } from "@/components/portfolio/AllocationCharts";
import { MetricCard } from "@/components/charts/MetricCard";

export function FactorInline({ data }: { data: any }) {
  // Try multiple possible data shapes from different tool outputs
  const tilts = data?.result?.tilts_json || data?.tilts_json || data?.result?.tilts || data?.tilts || data?.factor_json || data || {};

  // Flatten nested structures
  const flatTilts: Record<string, number> = {};
  for (const f of ["beta", "growth", "value", "momentum", "quality", "risk", "size"]) {
    const v = tilts[f];
    if (typeof v === "number") flatTilts[f] = v;
    else if (typeof v === "object" && v !== null) flatTilts[f] = v.portfolio ?? v.tilt ?? v.value ?? 0;
  }

  const factors = Object.keys(flatTilts).filter((f) => flatTilts[f] != null && f !== "beta");
  const beta = flatTilts.beta;

  if (factors.length === 0 && beta == null) return <div className="inlineEmpty">No factor data</div>;

  // Find extreme tilts for MetricCards
  const extremes = factors
    .map((f) => ({ factor: f, value: flatTilts[f] }))
    .filter((e) => Math.abs(e.value) > 0.1)
    .sort((a, b) => Math.abs(b.value) - Math.abs(a.value))
    .slice(0, 3);

  return (
    <div>
      <FactorRadar tilts={flatTilts} />
      {/* Key metrics row */}
      <div className="vizMetricRow">
        {beta != null && (
          <MetricCard
            label="Portfolio Beta"
            value={`${beta.toFixed(2)}\u00D7`}
            sublabel={beta > 1.3 ? "Aggressive" : beta < 0.7 ? "Defensive" : "Market-like"}
            severity={beta > 1.5 ? "warning" : beta < 0.7 ? "info" : undefined}
            compact
          />
        )}
        {data.active_risk != null && (
          <MetricCard
            label="Active Risk"
            value={`${(data.active_risk * (data.active_risk < 1 ? 100 : 1)).toFixed(1)}%`}
            sublabel="vs. benchmark"
            severity={data.active_risk > 0.15 ? "warning" : "info"}
            compact
          />
        )}
        {extremes.map((e) => (
          <MetricCard
            key={e.factor}
            label={e.factor.charAt(0).toUpperCase() + e.factor.slice(1)}
            value={`${e.value >= 0 ? "+" : ""}${e.value.toFixed(2)}`}
            severity={Math.abs(e.value) > 0.3 ? "warning" : "info"}
            compact
          />
        ))}
      </div>
    </div>
  );
}
