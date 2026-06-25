"use client";

/**
 * IndicatorDetailDrawer — slide-over with 5y history + percentile +
 * interpretation for a single macro indicator.
 *
 * Opened from IndicatorTile via MacroResearchPanel's drawer state.
 */

import React, { useEffect, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fetchMacroIndicator } from "@/lib/client";
import type { MacroIndicatorDetail } from "@/lib/types";
import { SlideOver } from "@/components/shared/SlideOver";
import { useIsMobile } from "@/lib/useIsMobile";
import { getChartColors, getGridColors, getTooltipStyle, getSeriesColors } from "@/components/charts/theme";
import { isRedesignOn } from "@/lib/useRedesign";

type Props = {
  indicator: string;
  onClose: () => void;
};

function shortDate(d: string): string {
  try {
    const dt = new Date(d.slice(0, 10));
    return dt.toLocaleDateString(undefined, { month: "short", year: "2-digit" });
  } catch {
    return d.slice(0, 10);
  }
}

function fullDate(d: string): string {
  try {
    return new Date(d.slice(0, 10)).toLocaleDateString(undefined, {
      month: "short", day: "numeric", year: "numeric",
    });
  } catch {
    return d.slice(0, 10);
  }
}

export function IndicatorDetailDrawer({ indicator, onClose }: Props) {
  const isMobile = useIsMobile();
  const [detail, setDetail] = useState<MacroIndicatorDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetchMacroIndicator(indicator)
      .then((d) => { if (!cancelled) setDetail(d); })
      .catch((e) => { if (!cancelled) setError(String(e?.message || e)); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [indicator]);

  // House-style chart palette, gated so flag-OFF returns the exact original
  // literals (Recharts SVG attrs can't resolve var()).
  const rd = isRedesignOn();
  const chartC = getChartColors();
  const grid = getGridColors();
  const series = getSeriesColors();
  const gridStroke = rd ? grid.grid : "rgba(148,163,184,0.2)";
  const axisTickFill = rd ? chartC.axis : "#9ca3af";
  const xAxisLineStroke = rd ? grid.gridStrong : "rgba(148,163,184,0.32)";
  const lineStroke = rd ? series.primary : "#1A8FD4";
  const detailTooltip = rd
    ? getTooltipStyle()
    : {
        contentStyle: { background: "#0e1014", border: "1px solid var(--border)", borderRadius: 6, fontSize: "0.78rem", color: "#e8eaed" },
      };

  return (
    <SlideOver onClose={onClose} width={isMobile ? "100%" : "560px"}>
      <div style={{ padding: "0 24px", display: "flex", flexDirection: "column", gap: 16, paddingTop: 24 }}>
        {loading && (
          <div style={{ padding: 32, textAlign: "center", color: "var(--muted)" }}>
            Loading…
          </div>
        )}
        {error && (
          <div style={{ color: "var(--tone-bad)", fontSize: "0.86rem" }}>
            Failed to load: {error}
          </div>
        )}
        {detail && (
          <>
            <div>
              <div
                style={{
                  fontSize: "0.62rem",
                  color: "var(--muted)",
                  textTransform: "uppercase",
                  letterSpacing: "0.08em",
                  fontWeight: 700,
                  marginBottom: 4,
                }}
              >
                {detail.category}
              </div>
              <h2 style={{ fontSize: "1.4rem", fontWeight: 700, margin: 0, color: "var(--text)" }}>
                {detail.label}
              </h2>
              {detail.description && (
                <div style={{ fontSize: "0.84rem", color: "var(--muted)", marginTop: 6, lineHeight: 1.5 }}>
                  {detail.description}
                </div>
              )}
            </div>

            {detail.current && (
              <div
                style={{
                  display: "flex",
                  alignItems: "baseline",
                  gap: 16,
                  flexWrap: "wrap",
                  borderBottom: "1px solid var(--border, rgba(255,255,255,0.08))",
                  paddingBottom: 14,
                }}
              >
                <div>
                  <div style={{ fontSize: "0.62rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                    Current
                  </div>
                  <div className="rd-num" style={{ fontSize: "1.8rem", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>
                    {detail.current.value_fmt}
                  </div>
                  <div style={{ fontSize: "0.7rem", color: "var(--muted)", marginTop: 2 }}>
                    as of {fullDate(detail.current.asof_date)}
                  </div>
                </div>
                {detail.current.trend_90d && (
                  <div>
                    <div style={{ fontSize: "0.62rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                      90d change
                    </div>
                    <div
                      className="rd-num"
                      style={{
                        fontSize: "1.1rem",
                        fontWeight: 700,
                        color: detail.current.trend_90d.direction === "rising" ? "#fbbf24" : detail.current.trend_90d.direction === "falling" ? "#4ade80" : "var(--muted)",
                      }}
                    >
                      {detail.current.trend_90d.change != null
                        ? `${detail.current.trend_90d.change >= 0 ? "+" : ""}${detail.current.trend_90d.change.toFixed(2)}`
                        : "—"}
                      {detail.current.trend_90d.change_pct != null && (
                        <span style={{ marginLeft: 6, fontSize: "0.78rem" }}>
                          ({detail.current.trend_90d.change_pct >= 0 ? "+" : ""}
                          {detail.current.trend_90d.change_pct.toFixed(1)}%)
                        </span>
                      )}
                    </div>
                  </div>
                )}
                <div>
                  <div style={{ fontSize: "0.62rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                    Percentile (full history)
                  </div>
                  <div className="rd-num" style={{ fontSize: "1.1rem", fontWeight: 700 }}>
                    {detail.current.percentile_5y.toFixed(0)}%
                  </div>
                </div>
              </div>
            )}

            {detail.history && detail.history.length >= 5 && (
              <div style={{ width: "100%", height: isMobile ? 240 : 300 }}>
                <ResponsiveContainer>
                  <LineChart data={detail.history} margin={{ top: 6, right: 12, bottom: 4, left: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={gridStroke} />
                    <XAxis
                      dataKey="date"
                      tick={{ fontSize: 10, fill: axisTickFill }}
                      tickLine={false}
                      axisLine={{ stroke: xAxisLineStroke }}
                      tickFormatter={shortDate}
                      minTickGap={40}
                    />
                    <YAxis
                      tick={{ fontSize: 10, fill: axisTickFill }}
                      tickLine={false}
                      axisLine={false}
                      width={50}
                      domain={["auto", "auto"]}
                    />
                    <Tooltip
                      {...detailTooltip}
                      labelFormatter={fullDate}
                    />
                    <Line
                      type="monotone"
                      dataKey="value"
                      stroke={lineStroke}
                      strokeWidth={1.6}
                      dot={false}
                      isAnimationActive={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            )}

            {detail.recent_extremes && (
              <div style={{ display: "flex", gap: 16, fontSize: "0.78rem", color: "var(--muted)" }}>
                {detail.recent_extremes.high_5y && detail.recent_extremes.high_5y.value != null && (
                  <div className="rd-num">
                    <span style={{ color: "var(--text)", fontWeight: 600 }}>5y high:</span>{" "}
                    {detail.recent_extremes.high_5y.value.toFixed(2)} on {fullDate(detail.recent_extremes.high_5y.date)}
                  </div>
                )}
                {detail.recent_extremes.low_5y && detail.recent_extremes.low_5y.value != null && (
                  <div className="rd-num">
                    <span style={{ color: "var(--text)", fontWeight: 600 }}>5y low:</span>{" "}
                    {detail.recent_extremes.low_5y.value.toFixed(2)} on {fullDate(detail.recent_extremes.low_5y.date)}
                  </div>
                )}
              </div>
            )}

            {detail.interpretation && (
              <div
                style={{
                  padding: "12px 14px",
                  background: "rgba(26,143,212,0.06)",
                  border: "1px solid rgba(26,143,212,0.20)",
                  borderRadius: 8,
                  fontSize: "0.84rem",
                  color: "var(--text)",
                  lineHeight: 1.5,
                }}
              >
                {detail.interpretation}
              </div>
            )}
          </>
        )}
      </div>
    </SlideOver>
  );
}
