"use client";

import { RadialBarChart, RadialBar, ResponsiveContainer } from "recharts";
import { CHART_COLORS } from "./theme";

type Props = {
  value: number;
  max?: number;
  label?: string;
  sublabel?: string;
  height?: number;
  thresholds?: { green: number; amber: number; red: number };
};

export function GaugeChart({ value, max = 4000, label, sublabel, height = 140, thresholds }: Props) {
  const t = thresholds || { green: 1000, amber: 2000, red: 3000 };
  const color = value >= t.red ? CHART_COLORS.negative
    : value >= t.amber ? CHART_COLORS.warning
    : CHART_COLORS.positive;

  const pct = Math.min(100, Math.max(0, (value / max) * 100));

  const chartData = [
    { name: "value", value: pct, fill: color },
  ];

  return (
    <div style={{ textAlign: "center", position: "relative" }}>
      <ResponsiveContainer width="100%" height={height}>
        <RadialBarChart
          innerRadius="65%"
          outerRadius="90%"
          startAngle={200}
          endAngle={-20}
          data={chartData}
          cx="50%"
          cy="55%"
        >
          <RadialBar background={{ fill: "rgba(255,255,255,0.04)" }} dataKey="value" cornerRadius={6} />
        </RadialBarChart>
      </ResponsiveContainer>
      <div style={{
        position: "absolute", top: "50%", left: "50%", transform: "translate(-50%, -40%)",
        textAlign: "center",
      }}>
        <div style={{ fontSize: "1.3rem", fontWeight: 700, color }}>{value.toLocaleString()}</div>
        {label && <div style={{ fontSize: "0.72rem", color: CHART_COLORS.muted }}>{label}</div>}
        {sublabel && <div style={{ fontSize: "0.65rem", color: CHART_COLORS.muted }}>{sublabel}</div>}
      </div>
    </div>
  );
}
