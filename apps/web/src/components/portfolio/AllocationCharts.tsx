"use client";

import {
  PieChart, Pie, Cell, Tooltip, ResponsiveContainer,
  RadarChart, PolarGrid, PolarAngleAxis, PolarRadiusAxis, Radar,
} from "recharts";

/* ═══════════════════════════════════════════════
   SECTOR DONUT
   ═══════════════════════════════════════════════ */

const SECTOR_COLORS: Record<string, string> = {
  "Technology": "#3388CC",
  "Information Technology": "#3388CC",
  "Healthcare": "#4ade80",
  "Health Care": "#4ade80",
  "Financials": "#f59e0b",
  "Consumer Discretionary": "#f97316",
  "Communication Services": "#a78bfa",
  "Industrials": "#6b7280",
  "Consumer Staples": "#22d3ee",
  "Energy": "#ef4444",
  "Utilities": "#84cc16",
  "Real Estate": "#e879f9",
  "Materials": "#fb923c",
  "Unknown": "#4b5563",
};

const DEFAULT_COLORS = [
  "#3388CC", "#4ade80", "#f59e0b", "#f97316", "#a78bfa",
  "#6b7280", "#22d3ee", "#ef4444", "#84cc16", "#e879f9", "#fb923c",
];

type SectorEntry = { sector: string; weight: number };

export function SectorDonut({ data }: { data: SectorEntry[] }) {
  if (!data.length) return null;

  const chartData = data.map((d) => ({
    name: d.sector,
    value: Math.round(d.weight * 1000) / 10, // convert to %
  }));

  return (
    <div className="allocationChart">
      <h3 className="allocationChartTitle">Sector allocation</h3>
      <div className="donutContainer">
        <ResponsiveContainer width="100%" height={160}>
          <PieChart>
            <Pie
              data={chartData}
              cx="50%"
              cy="50%"
              innerRadius={42}
              outerRadius={65}
              dataKey="value"
              stroke="none"
            >
              {chartData.map((entry, i) => (
                <Cell
                  key={entry.name}
                  fill={SECTOR_COLORS[entry.name] || DEFAULT_COLORS[i % DEFAULT_COLORS.length]}
                />
              ))}
            </Pie>
            <Tooltip
              contentStyle={{
                background: "#111214",
                border: "1px solid rgba(255,255,255,0.1)",
                borderRadius: 8,
                fontSize: 12,
              }}
              labelStyle={{ display: "none" }}
              itemStyle={{ color: "#e8eaed" }}
              formatter={(v: number, name: string) => [`${v.toFixed(1)}%`, name]}
            />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <div className="donutLegend">
        {chartData.map((entry, i) => (
          <div key={entry.name} className="donutLegendItem">
            <span
              className="donutLegendDot"
              style={{ background: SECTOR_COLORS[entry.name] || DEFAULT_COLORS[i % DEFAULT_COLORS.length] }}
            />
            <span className="donutLegendLabel">{entry.name}</span>
            <span className="donutLegendValue">{entry.value.toFixed(1)}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ═══════════════════════════════════════════════
   ASSET CLASS DONUT
   ═══════════════════════════════════════════════ */

const ASSET_CLASS_COLORS: Record<string, string> = {
  "Equities": "#3388CC",
  "equity": "#3388CC",
  "Fixed Income": "#4ade80",
  "fixed_income": "#4ade80",
  "Cash": "#f59e0b",
  "cash": "#f59e0b",
  "Alternatives": "#a78bfa",
  "alternatives": "#a78bfa",
};

type AssetClassEntry = { asset_class: string; weight_pct: number };

export function AssetClassDonut({ data }: { data: AssetClassEntry[] }) {
  if (!data || !data.length) return null;

  const chartData = data
    .filter((d) => d.weight_pct > 0)
    .map((d) => ({
      name: d.asset_class.charAt(0).toUpperCase() + d.asset_class.slice(1).replace(/_/g, " "),
      value: Math.round(d.weight_pct * 10) / 10,
      rawKey: d.asset_class,
    }));

  if (!chartData.length) return null;

  return (
    <div className="allocationChart">
      <h3 className="allocationChartTitle">Asset class breakdown</h3>
      <div className="donutContainer">
        <ResponsiveContainer width="100%" height={150}>
          <PieChart>
            <Pie
              data={chartData}
              cx="50%"
              cy="50%"
              innerRadius={35}
              outerRadius={55}
              dataKey="value"
              stroke="none"
            >
              {chartData.map((entry) => (
                <Cell
                  key={entry.name}
                  fill={ASSET_CLASS_COLORS[entry.rawKey] || ASSET_CLASS_COLORS[entry.name] || "#6b7280"}
                />
              ))}
            </Pie>
            <Tooltip
              contentStyle={{
                background: "#111214",
                border: "1px solid rgba(255,255,255,0.1)",
                borderRadius: 8,
                fontSize: 12,
              }}
              labelStyle={{ display: "none" }}
              itemStyle={{ color: "#e8eaed" }}
              formatter={(v: number, name: string) => [`${v.toFixed(1)}%`, name]}
            />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <div className="donutLegend">
        {chartData.map((entry) => (
          <div key={entry.name} className="donutLegendItem">
            <span
              className="donutLegendDot"
              style={{ background: ASSET_CLASS_COLORS[entry.rawKey] || ASSET_CLASS_COLORS[entry.name] || "#6b7280" }}
            />
            <span className="donutLegendLabel">{entry.name}</span>
            <span className="donutLegendValue">{entry.value.toFixed(1)}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ═══════════════════════════════════════════════
   FACTOR RADAR
   ═══════════════════════════════════════════════ */

type FactorTilts = Record<string, any>;

const FACTOR_KEYS = ["momentum", "value", "quality", "growth", "risk"] as const;

export function FactorRadar({ tilts }: { tilts: FactorTilts }) {
  // Normalize tilts to 0-100 scale (50 = neutral)
  const data = (tilts && Object.keys(tilts).length) ? FACTOR_KEYS.map((f) => {
    const raw = tilts[f];
    const tilt = typeof raw === "object" ? (raw?.tilt || raw?.portfolio || 0) : (raw || 0);
    const normalized = 50 + Number(tilt) * 50; // e.g. tilt=0.5 → 75, tilt=-0.5 → 25
    return {
      factor: f.charAt(0).toUpperCase() + f.slice(1),
      value: Math.max(0, Math.min(100, normalized)),
      raw: Number(tilt),
    };
  }) : [];

  const hasData = data.length > 0 && data.some((d) => d.raw !== 0);

  if (!hasData) {
    return (
      <div className="allocationChart">
        <h3 className="allocationChartTitle">Factor profile</h3>
        <p className="factorSummary" style={{ color: "var(--muted)" }}>
          Factor data not yet available for your holdings.
        </p>
      </div>
    );
  }

  // Find dominant factor
  const dominant = data.reduce((max, d) => Math.abs(d.raw) > Math.abs(max.raw) ? d : max, data[0]);
  const tiltDirection = dominant.raw > 0 ? "toward" : "away from";

  return (
    <div className="allocationChart">
      <h3 className="allocationChartTitle">Factor profile</h3>
      <p className="factorSummary">
        Your portfolio tilts {tiltDirection} <strong>{dominant.factor.toLowerCase()}</strong>
      </p>
      <div className="radarContainer">
        <ResponsiveContainer width="100%" height={180}>
          <RadarChart data={data} cx="50%" cy="50%" outerRadius="70%">
            <PolarGrid stroke="rgba(255,255,255,0.1)" />
            <PolarAngleAxis
              dataKey="factor"
              tick={{ fontSize: 11, fill: "#9ca3af" }}
            />
            <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
            <Radar
              dataKey="value"
              stroke="#3388CC"
              fill="#3388CC"
              fillOpacity={0.25}
              strokeWidth={2}
            />
          </RadarChart>
        </ResponsiveContainer>
      </div>
      <div className="factorLegend">
        {data.map((d) => (
          <span key={d.factor} className="factorLegendItem">
            <span className={`factorLegendDot ${d.raw > 0 ? "factorPos" : d.raw < 0 ? "factorNeg" : ""}`} />
            {d.factor}: {d.raw >= 0 ? "+" : ""}{d.raw.toFixed(2)}
          </span>
        ))}
      </div>
    </div>
  );
}
