"use client";

import { GaugeChart } from "@/components/charts/GaugeChart";
import { ConcentrationTreemap } from "@/components/charts/ConcentrationTreemap";
import { MetricCard } from "@/components/charts/MetricCard";

export function ConcentrationInline({ data }: { data: any }) {
  if (!data) return <div className="inlineEmpty">No concentration data</div>;

  const conc = data.concentration || {};
  const lt = conc.look_through || {};
  const hhi = lt.effective_hhi || conc.hhi || 0;
  const sectors = data.sector_weights || [];
  const missing = data.missing_sectors || [];
  const divRatio = data.diversification_ratio;
  const hasLookThrough = !!lt.effective_hhi;
  const posCount = lt.effective_position_count || conc.position_count || 0;

  const hhiLabel = hhi > 2500 ? "Very concentrated" : hhi > 1500 ? "Concentrated" : hhi > 1000 ? "Moderate" : "Well diversified";

  // Build treemap data from sector weights
  const treemapData = sectors.map((s: any) => ({
    name: s.sector?.split(" ")[0] || "Other",
    size: s.weight || s.weight_pct || 0,
    sector: s.sector || "Unknown",
  }));

  return (
    <div>
      <div style={{ display: "flex", gap: 16, alignItems: "flex-start" }}>
        {/* HHI Gauge */}
        <div style={{ width: 160, flexShrink: 0 }}>
          <GaugeChart
            value={hhi}
            max={4000}
            label={hhiLabel}
            sublabel={hasLookThrough ? `${posCount} effective holdings` : `${posCount} positions`}
            height={130}
            thresholds={{ green: 1000, amber: 1500, red: 2500 }}
          />
        </div>

        {/* Holdings Treemap */}
        <div style={{ flex: 1, minWidth: 0 }}>
          {treemapData.length > 0 && (
            <ConcentrationTreemap data={treemapData} height={220} />
          )}
        </div>
      </div>

      {/* Metric cards row */}
      <div className="vizMetricRow">
        {divRatio != null && (
          <MetricCard
            label="Diversification"
            value={`${divRatio.toFixed(2)}\u00D7`}
            sublabel={divRatio > 1.3 ? "Good" : divRatio > 1.0 ? "Moderate" : "Low"}
            severity={divRatio > 1.3 ? "positive" : divRatio > 1.0 ? "info" : "warning"}
            compact
          />
        )}
        {conc.max_single && (
          <MetricCard
            label={`Top: ${typeof conc.max_single === "object" ? conc.max_single.symbol : ""}`}
            value={`${((typeof conc.max_single === "object" ? conc.max_single.weight : 0) * (conc.max_single?.weight > 1 ? 1 : 100)).toFixed(0)}%`}
            severity={((typeof conc.max_single === "object" ? conc.max_single.weight : 0) > 0.20) ? "critical" : "warning"}
            compact
          />
        )}
        {missing.length > 0 && (
          <MetricCard
            label="Missing Sectors"
            value={`${missing.length}`}
            sublabel={missing.slice(0, 2).join(", ")}
            severity={missing.length > 3 ? "warning" : "info"}
            compact
          />
        )}
      </div>
    </div>
  );
}
