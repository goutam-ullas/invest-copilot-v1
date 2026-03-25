"use client";

import { useMemo } from "react";
import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip } from "recharts";

const SECTOR_COLORS: Record<string, string> = {
  "Technology": "#3388CC",
  "Communication Services": "#22d3ee",
  "Consumer Cyclical": "#f87171",
  "Consumer Defensive": "#a78bfa",
  "Healthcare": "#4ade80",
  "Financials": "#fbbf24",
  "Industrials": "#818cf8",
  "Energy": "#fb923c",
  "Real Estate": "#2dd4bf",
  "Utilities": "#86efac",
  "Basic Materials": "#fca5a1",
};
const FALLBACK_COLOR = "#6b7280";

function sectorColor(sector: string): string {
  return SECTOR_COLORS[sector] || FALLBACK_COLOR;
}

type SectorEntry = { sector: string; weight: number };

type Props = {
  sectors: SectorEntry[];
  missingSectors?: string[];
};

export function SectorChart({ sectors, missingSectors = [] }: Props) {
  const data = useMemo(() => {
    const sorted = [...sectors]
      .filter((s) => s.weight > 0)
      .sort((a, b) => b.weight - a.weight);
    // Group tiny sectors (<2%) into "Other"
    const main: SectorEntry[] = [];
    let otherWeight = 0;
    for (const s of sorted) {
      if (s.weight < 0.02 && main.length >= 6) {
        otherWeight += s.weight;
      } else {
        main.push(s);
      }
    }
    if (otherWeight > 0) {
      main.push({ sector: "Other", weight: otherWeight });
    }
    return main;
  }, [sectors]);

  if (data.length === 0) {
    return <div className="sectorChartEmpty">No sector data available.</div>;
  }

  const renderLabel = ({ sector, weight, cx, cy, midAngle, innerRadius, outerRadius }: any) => {
    if (weight < 0.05) return null;
    const RADIAN = Math.PI / 180;
    const radius = innerRadius + (outerRadius - innerRadius) * 0.5;
    const x = cx + radius * Math.cos(-midAngle * RADIAN);
    const y = cy + radius * Math.sin(-midAngle * RADIAN);
    return (
      <text x={x} y={y} fill="#e8eaed" fontSize={11} fontWeight={500} textAnchor="middle" dominantBaseline="central">
        {`${(weight * 100).toFixed(0)}%`}
      </text>
    );
  };

  return (
    <div className="sectorChart">
      <h3 className="sectorChartTitle">Sector Allocation</h3>

      <div className="sectorChartBody">
        {/* Donut */}
        <div className="sectorChartPie">
          <ResponsiveContainer width={200} height={200}>
            <PieChart>
              <Pie
                data={data}
                dataKey="weight"
                nameKey="sector"
                cx="50%"
                cy="50%"
                innerRadius={50}
                outerRadius={90}
                paddingAngle={1}
                label={renderLabel}
                labelLine={false}
                isAnimationActive={false}
              >
                {data.map((entry) => (
                  <Cell key={entry.sector} fill={sectorColor(entry.sector)} />
                ))}
              </Pie>
              <Tooltip
                contentStyle={{
                  background: "#1a1b1e",
                  border: "1px solid rgba(255,255,255,0.1)",
                  borderRadius: 8,
                  fontSize: 12,
                  color: "#e8eaed",
                }}
                formatter={(value: number) => [`${(value * 100).toFixed(1)}%`, ""]}
              />
            </PieChart>
          </ResponsiveContainer>
        </div>

        {/* Legend */}
        <div className="sectorLegend">
          {data.map((entry) => (
            <div key={entry.sector} className="sectorPill">
              <span className="sectorDot" style={{ background: sectorColor(entry.sector) }} />
              <span className="sectorPillName">{entry.sector}</span>
              <span className="sectorPillWeight">{(entry.weight * 100).toFixed(1)}%</span>
            </div>
          ))}
        </div>
      </div>

      {/* Missing sectors */}
      {missingSectors.length > 0 && (
        <p className="sectorMissing">
          No exposure: {missingSectors.slice(0, 5).join(", ")}
          {missingSectors.length > 5 ? ` +${missingSectors.length - 5} more` : ""}
        </p>
      )}
    </div>
  );
}
