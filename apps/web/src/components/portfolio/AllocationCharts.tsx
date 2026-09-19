"use client";

import {
  PieChart, Pie, Cell, Tooltip, ResponsiveContainer,
  RadarChart, PolarGrid, PolarAngleAxis, PolarRadiusAxis, Radar,
} from "recharts";
import { getTooltipStyle, getChartColors, getGridColors, getSeriesColors } from "../charts/theme";
import { isRedesignOn } from "@/lib/useRedesign";
import { Jargon } from "@/components/shared/Jargon";

/* ═══════════════════════════════════════════════
   SECTOR DONUT
   ═══════════════════════════════════════════════ */

const SECTOR_COLORS: Record<string, string> = {
  "Technology": "#1A8FD4",
  "Information Technology": "#1A8FD4",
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
  "#1A8FD4", "#4ade80", "#f59e0b", "#f97316", "#a78bfa",
  "#6b7280", "#22d3ee", "#ef4444", "#84cc16", "#e879f9", "#fb923c",
];

const ALL_SECTORS = [
  "Technology", "Information Technology", "Healthcare", "Health Care",
  "Financials", "Consumer Discretionary", "Communication Services",
  "Industrials", "Consumer Staples", "Energy", "Utilities", "Real Estate", "Materials",
];

type SectorEntry = { sector: string; weight: number };

function buildSectorExplanation(chartData: { name: string; value: number }[], missingSectorsFromApi?: string[]): string {
  if (!chartData.length) return "";
  const sorted = [...chartData].sort((a, b) => b.value - a.value);
  const top = sorted[0];
  const parts: string[] = [];
  if (top.value >= 50) {
    parts.push(`${top.name} dominates at ${top.value.toFixed(0)}%`);
  } else {
    parts.push(`Top sector: ${top.name} at ${top.value.toFixed(0)}%`);
  }
  // Use backend-computed missing sectors (source of truth) when available
  const missingCount = missingSectorsFromApi?.length ?? 0;
  if (missingCount > 0 && missingCount <= 4) {
    parts.push(`No exposure to ${missingSectorsFromApi!.slice(0, 3).join(", ")}${missingCount > 3 ? ` +${missingCount - 3} more` : ""}`);
  } else if (missingCount > 4) {
    parts.push(`Missing ${missingCount} sectors`);
  }
  return parts.join(". ") + ".";
}

export function SectorDonut({ data, missingSectors }: { data: SectorEntry[]; missingSectors?: string[] }) {
  if (!data.length) return null;

  const chartData = data.map((d) => ({
    name: d.sector,
    value: Math.round(d.weight * 1000) / 10,
  }));

  const explanation = buildSectorExplanation(chartData, missingSectors);

  return (
    <div className="allocationChart">
      <h3 className="allocationChartTitle">Sector allocation</h3>
      <div className="donutWithLegend">
        <div className="donutChartWrap">
          <ResponsiveContainer width="100%" height={120}>
            <PieChart>
              <Pie
                data={chartData}
                cx="50%"
                cy="50%"
                innerRadius={38}
                outerRadius={60}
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
                {...getTooltipStyle()}
                labelStyle={{ display: "none" }}
                formatter={(v: number, name: string) => [`${v.toFixed(1)}%`, name]}
              />
            </PieChart>
          </ResponsiveContainer>
        </div>
        <div className="donutLegendSide">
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
      {explanation && <p className="allocationExplanation">{explanation}</p>}
    </div>
  );
}

/* ═══════════════════════════════════════════════
   ASSET CLASS DONUT
   ═══════════════════════════════════════════════ */

const ASSET_CLASS_COLORS: Record<string, string> = {
  "Equities": "#1A8FD4",
  "equity": "#1A8FD4",
  "Fixed Income": "#4ade80",
  "fixed_income": "#4ade80",
  "Cash": "#f59e0b",
  "cash": "#f59e0b",
  "Alternatives": "#a78bfa",
  "alternatives": "#a78bfa",
};

type AssetClassEntry = { asset_class: string; weight_pct: number };

function buildAssetClassExplanation(chartData: { name: string; value: number }[]): string {
  if (!chartData.length) return "";
  if (chartData.length === 1) {
    const missing = ["Equities", "Fixed income", "Cash", "Alternatives"]
      .filter((c) => c.toLowerCase() !== chartData[0].name.toLowerCase());
    return `100% ${chartData[0].name.toLowerCase()} — no ${missing.slice(0, 2).join(" or ").toLowerCase()} allocation.`;
  }
  const sorted = [...chartData].sort((a, b) => b.value - a.value);
  return `${sorted[0].name} ${sorted[0].value.toFixed(0)}%, ${sorted.slice(1).map((d) => `${d.name} ${d.value.toFixed(0)}%`).join(", ")}.`;
}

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

  const explanation = buildAssetClassExplanation(chartData);

  return (
    <div className="allocationChart">
      <h3 className="allocationChartTitle">Asset class breakdown</h3>
      <div className="donutWithLegend">
        <div className="donutChartWrap">
          <ResponsiveContainer width="100%" height={120}>
            <PieChart>
              <Pie
                data={chartData}
                cx="50%"
                cy="50%"
                innerRadius={38}
                outerRadius={60}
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
                {...getTooltipStyle()}
                labelStyle={{ display: "none" }}
                formatter={(v: number, name: string) => [`${v.toFixed(1)}%`, name]}
              />
            </PieChart>
          </ResponsiveContainer>
        </div>
        <div className="donutLegendSide">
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
      {explanation && <p className="allocationExplanation">{explanation}</p>}
    </div>
  );
}

/* ═══════════════════════════════════════════════
   GEOGRAPHY DONUT
   ═══════════════════════════════════════════════ */

const GEO_COLORS: Record<string, string> = {
  "United States": "#1A8FD4",
  "International": "#4ade80",
  "Europe": "#f59e0b",
  "Asia": "#a78bfa",
  "Japan": "#f97316",
  "China": "#ef4444",
  "United Kingdom": "#22d3ee",
  "Canada": "#84cc16",
  "Emerging Markets": "#e879f9",
};

const GEO_DEFAULT_COLORS = [
  "#1A8FD4", "#4ade80", "#f59e0b", "#a78bfa", "#f97316",
  "#ef4444", "#22d3ee", "#84cc16", "#e879f9", "#fb923c",
];

type GeoEntry = { country: string; weight_pct: number };

function buildGeoExplanation(chartData: { name: string; value: number }[]): string {
  if (!chartData.length) return "";
  const usWeight = chartData.find((d) => d.name === "United States")?.value || 0;
  const intlWeight = 100 - usWeight;
  if (intlWeight < 5) {
    return `Nearly all US-exposed (${usWeight.toFixed(0)}%). A common diversification reference range is 15-20% international exposure; the right level depends on your circumstances.`;
  }
  if (intlWeight < 15) {
    return `${intlWeight.toFixed(0)}% international - below a common 15-20% diversification reference range.`;
  }
  return `${intlWeight.toFixed(0)}% international by company domicile. Actual revenue exposure may be higher for US multinationals.`;
}

export function GeographyDonut({ data }: { data: GeoEntry[] }) {
  const filtered = (data || []).filter((d) => d.weight_pct > 0);
  if (!filtered.length) return null;

  const chartData = filtered.map((d) => ({
    name: d.country || "Unknown",
    value: Math.round(d.weight_pct * 10) / 10,
  }));

  const explanation = buildGeoExplanation(chartData);

  return (
    <div className="allocationChart">
      <h3 className="allocationChartTitle">Geography</h3>
      <div className="donutWithLegend">
        <div className="donutChartWrap">
          <ResponsiveContainer width="100%" height={120}>
            <PieChart>
              <Pie
                data={chartData}
                cx="50%"
                cy="50%"
                innerRadius={38}
                outerRadius={60}
                dataKey="value"
                stroke="none"
              >
                {chartData.map((entry, i) => (
                  <Cell
                    key={entry.name}
                    fill={GEO_COLORS[entry.name] || GEO_DEFAULT_COLORS[i % GEO_DEFAULT_COLORS.length]}
                  />
                ))}
              </Pie>
              <Tooltip
                {...getTooltipStyle()}
                labelStyle={{ display: "none" }}
                formatter={(v: number, name: string) => [`${v.toFixed(1)}%`, name]}
              />
            </PieChart>
          </ResponsiveContainer>
        </div>
        <div className="donutLegendSide">
          {chartData.map((entry, i) => (
            <div key={entry.name} className="donutLegendItem">
              <span
                className="donutLegendDot"
                style={{ background: GEO_COLORS[entry.name] || GEO_DEFAULT_COLORS[i % GEO_DEFAULT_COLORS.length] }}
              />
              <span className="donutLegendLabel">{entry.name}</span>
              <span className="donutLegendValue">{entry.value.toFixed(1)}%</span>
            </div>
          ))}
        </div>
      </div>
      {explanation && <p className="allocationExplanation">{explanation}</p>}
    </div>
  );
}

/* ═══════════════════════════════════════════════
   FACTOR RADAR
   ═══════════════════════════════════════════════ */

type FactorTilts = Record<string, any>;

const FACTOR_KEYS = ["momentum", "value", "quality", "growth", "risk"] as const;

export function FactorRadar({
  tilts,
  loading,
  // 2026-05-19 — `bare` skips the `.allocationChart` tile wrapper and
  // the `Factor profile` title so callers (Portfolio Exposure section)
  // can render the radar inline alongside other bare donuts. Default
  // is the legacy tile rendering for back-compat with PortfolioSummary
  // and other callers.
  bare = false,
}: { tilts: FactorTilts; loading?: boolean; bare?: boolean }) {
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
    const emptyContent = (
      <p className="factorSummary" style={{ color: "var(--muted)" }}>
        {loading ? "Loading factor data..." : "Factor data not yet available for your holdings."}
      </p>
    );
    if (bare) return emptyContent;
    return (
      <div className="allocationChart">
        <h3 className="allocationChartTitle">Factor profile</h3>
        {emptyContent}
      </div>
    );
  }

  // Phase 7.47 — copy rewrite. The previous "Strong in X. Weak in Y." was
  // ambiguous: it implied a moralized verdict on absolute valuation, but
  // factor tilts are relative to the S&P 500 benchmark. A negative Value
  // tilt means "your portfolio's holdings have higher multiples than the
  // market average" — common for quality/growth strategies, not a problem.
  // The new copy names the direction of tilt without judging strength.
  const positive = data.filter((d) => d.raw > 0.05).sort((a, b) => b.raw - a.raw);
  const negative = data.filter((d) => d.raw < -0.05).sort((a, b) => a.raw - b.raw);
  let explanation = "";
  if (positive.length > 0 && negative.length > 0) {
    explanation =
      `Tilts toward ${positive.map((d) => d.factor.toLowerCase()).join(", ")}` +
      ` — below benchmark on ${negative.map((d) => d.factor.toLowerCase()).join(", ")}.`;
  } else if (positive.length > 0) {
    explanation = `Tilts toward ${positive.map((d) => d.factor.toLowerCase()).join(" and ")}.`;
  } else if (negative.length > 0) {
    explanation = `Below benchmark on ${negative.map((d) => d.factor.toLowerCase()).join(" and ")}.`;
  }

  // 2026-05-19 — `bare` callers (Portfolio Exposure) want the radar
  // sized to match the surrounding inline donuts (~280px tall). The
  // legacy tile-wrapped callers keep the compact 140px form.
  const radarHeight = bare ? 280 : 140;

  // House-style (Editorial Terminal) radar colors, gated so flag-OFF returns
  // the exact original literals. Recharts SVG attrs can't resolve var() — pass
  // resolved hex/rgba only. The categorical donuts above are intentionally NOT
  // touched (distinct sector/asset/geo identity is a legitimate exception).
  const rd = isRedesignOn();
  const radarStroke = rd ? getSeriesColors().primary : "#1A8FD4";
  const radarFill = rd ? getSeriesColors().primary : "#1A8FD4";
  const polarGridStroke = rd ? getGridColors().gridStrong : "rgba(148,163,184,0.22)";
  const polarTickFillBare = rd ? getChartColors().axis : "#cbd5e1";
  const polarTickFillTile = rd ? getChartColors().axis : "#9ca3af";

  // 2026-05-19 (round 3) — per-factor explainers shown next to each
  // legend entry so the user sees what the factor means without
  // having to hover the Jargon ?-icon. Crisp 2-4 word descriptors.
  const FACTOR_EXPLAINERS: Record<string, string> = {
    Momentum: "Trending winners",
    Value: "Cheap on fundamentals",
    Quality: "Strong balance sheets",
    Growth: "Above-average growth",
    Risk: "High-beta / volatile names",
  };

  const body = bare ? (
    // Horizontal layout: radar left, legend right (chart 50% width,
    // legend 50%). Matches the sizing of the surrounding donut grid
    // but flows in one full-width row.
    <>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: 24, alignItems: "center" }}>
        <div style={{ height: radarHeight }}>
          <ResponsiveContainer width="100%" height={radarHeight}>
            <RadarChart data={data} cx="50%" cy="50%" outerRadius="72%">
              <PolarGrid stroke={polarGridStroke} />
              <PolarAngleAxis
                dataKey="factor"
                tick={{ fontSize: 13, fill: polarTickFillBare, fontWeight: 600 }}
              />
              <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
              <Radar dataKey="value" stroke={radarStroke} fill={radarFill} fillOpacity={0.25} strokeWidth={2} />
            </RadarChart>
          </ResponsiveContainer>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: "0.85rem" }}>
          {data.map((d) => (
            <div key={d.factor} style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap", minWidth: 0 }}>
              <span className={`factorLegendDot ${d.raw > 0 ? "factorPos" : d.raw < 0 ? "factorNeg" : ""}`} />
              <span style={{ color: "var(--text)", fontWeight: 600, minWidth: 80 }}>{d.factor}</span>
              <span className={`rd-num ${d.raw > 0 ? "positive" : d.raw < 0 ? "negative" : ""}`} style={{ fontVariantNumeric: "tabular-nums", minWidth: 52 }}>
                {d.raw >= 0 ? "+" : ""}{d.raw.toFixed(2)}
              </span>
              <span style={{ color: "var(--muted)", fontSize: "0.78rem" }}>{FACTOR_EXPLAINERS[d.factor] || ""}</span>
            </div>
          ))}
        </div>
      </div>
      {explanation && <p className="allocationExplanation" style={{ marginTop: 12 }}>{explanation}</p>}
    </>
  ) : (
    <>
      <div className="radarWithLegend">
        <div className="radarChartWrap">
          {/* Container height stays at 140 (preserves tile size). Radar
              shape blown up from 72% → 78% outerRadius — bigger than
              before, but with enough margin for the angle-axis tick
              labels ("Value", "Growth", "Momentum", etc.) to render
              fully outside the outline without getting clipped by the
              chart viewbox. */}
          <ResponsiveContainer width="100%" height={radarHeight}>
            <RadarChart data={data} cx="50%" cy="50%" outerRadius="78%">
              <PolarGrid stroke={polarGridStroke} />
              <PolarAngleAxis
                dataKey="factor"
                tick={{ fontSize: 11, fill: polarTickFillTile }}
              />
              <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
              <Radar
                dataKey="value"
                stroke={radarStroke}
                fill={radarFill}
                fillOpacity={0.25}
                strokeWidth={2}
              />
            </RadarChart>
          </ResponsiveContainer>
        </div>
        <div className="factorLegendSide">
          {data.map((d) => (
            <div key={d.factor} className="factorLegendItemRow">
              <span className={`factorLegendDot ${d.raw > 0 ? "factorPos" : d.raw < 0 ? "factorNeg" : ""}`} />
              <span className="factorLegendName">{d.factor}</span>
              <span className={`factorLegendVal rd-num ${d.raw > 0 ? "positive" : d.raw < 0 ? "negative" : ""}`}>
                {d.raw >= 0 ? "+" : ""}{d.raw.toFixed(2)}
              </span>
            </div>
          ))}
        </div>
      </div>
      {explanation && <p className="allocationExplanation">{explanation}</p>}
    </>
  );
  if (bare) return body;
  return (
    <div className="allocationChart">
      <h3 className="allocationChartTitle" style={{ display: "flex", alignItems: "center", gap: 6 }}>
        <span>Factor profile</span>
        <Jargon term="factor_tilt" iconOnly />
      </h3>
      {body}
    </div>
  );
}
