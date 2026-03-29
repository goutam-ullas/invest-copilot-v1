"use client";

import { ComparisonBars } from "@/components/charts/ComparisonBars";
import { MetricCard } from "@/components/charts/MetricCard";

export function WhatIfInline({ data }: { data: any }) {
  if (!data?.before || !data?.after) return <div className="inlineEmpty">No simulation data</div>;

  const chartData = [
    { metric: "HHI", before: data.before.hhi || 0, after: data.after.hhi || 0 },
    { metric: "Positions", before: data.before.positions || 0, after: data.after.positions || 0 },
    { metric: "Sectors", before: data.before.sectors_covered || 0, after: data.after.sectors_covered || 0 },
  ];

  const delta = data.delta || {};
  const hhiChange = delta.hhi_change || (data.after.hhi - data.before.hhi) || 0;
  const freed = delta.freed_capital || 0;

  return (
    <div>
      <ComparisonBars data={chartData} height={200} />

      <div className="vizMetricRow">
        <MetricCard
          label="HHI Change"
          value={`${hhiChange > 0 ? "+" : ""}${hhiChange.toLocaleString()}`}
          severity={hhiChange < 0 ? "positive" : hhiChange > 100 ? "warning" : "info"}
          deltaDirection={hhiChange < 0 ? "down" : hhiChange > 0 ? "up" : "neutral"}
          compact
        />
        {freed !== 0 && (
          <MetricCard
            label="Capital Freed"
            value={`$${Math.abs(freed).toLocaleString(undefined, { maximumFractionDigits: 0 })}`}
            severity="info"
            compact
          />
        )}
        {data.changes_applied && (
          <MetricCard
            label="Changes"
            value={`${data.changes_applied.length} trade${data.changes_applied.length !== 1 ? "s" : ""}`}
            compact
          />
        )}
      </div>
    </div>
  );
}
