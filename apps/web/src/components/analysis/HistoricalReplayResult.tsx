"use client";

import { useState } from "react";
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer,
  ReferenceLine, Area, ComposedChart,
} from "recharts";
import { useFormat } from "@/lib/useFormat";
import { getTooltipStyle, getSeriesColors, getGridColors } from "../charts/theme";
import { isRedesignOn } from "@/lib/useRedesign";
import { InfoTooltip, MethodologyCard, Interpretation } from "./RiskGlossary";

type DailyNavRow = { ts: string; value: number; drawdown_pct?: number };
type Position = {
  symbol: string;
  weight_pct: number;
  period_return_pct: number;
  dollar_impact: number;
  fallback?: boolean;
};
type Coverage = {
  observed_count: number;
  fallback_count: number;
  fallback_symbols: string[];
  observed_pct: number;
};

type Props = {
  data: {
    type?: string;
    error?: string;
    scenario?: string;
    period?: string;
    portfolio_return_pct?: number;
    benchmark_return_pct?: number;
    portfolio_dollar_impact?: number;
    total_value?: number;
    daily_nav?: DailyNavRow[];
    benchmark_nav?: DailyNavRow[];
    max_drawdown_pct?: number;
    max_drawdown_date?: string | null;
    time_to_recover_days?: number | null;
    recovery_status?: "recovered" | "still_underwater" | "no_drawdown";
    worst_positions?: Position[];
    best_positions?: Position[];
    coverage?: Coverage;
    interpretation?: string;
    methodology?: string;
  };
  onOpenResearch?: (symbol: string) => void;
};

export function HistoricalReplayResult({ data, onOpenResearch }: Props) {
  const { fmtC } = useFormat();
  const fc = (v: number) =>
    fmtC(v, undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 });
  const [showFallback, setShowFallback] = useState(false);

  if (data?.error) {
    return (
      <div className="analysisResultPanel">
        <h3 className="analysisResultTitle">Historical Replay</h3>
        <p className="analysisResultDesc">{data.error}</p>
      </div>
    );
  }

  const dailyNav = data.daily_nav || [];
  const benchmarkNav = data.benchmark_nav || [];
  const totalValue = data.total_value || 0;
  const portReturn = data.portfolio_return_pct ?? 0;
  const benchReturn = data.benchmark_return_pct ?? 0;
  const maxDD = data.max_drawdown_pct ?? 0;
  const ttr = data.time_to_recover_days;
  const recovery = data.recovery_status;
  const coverage = data.coverage;

  // Merge series into a single chart-friendly array.
  const chartData = dailyNav.map((row, i) => ({
    ts: row.ts,
    portfolio: row.value,
    benchmark: benchmarkNav[i]?.value,
    drawdown: row.drawdown_pct ?? 0,
  }));

  // Recharts SVG color attrs can't resolve var() — the old
  // `var(--accent, #1A8FD4)` silently fell back to the #1A8FD4 hex. Gate to the
  // house-style series when the redesign flag is on; flag-OFF keeps the exact
  // literal that was actually rendered.
  const rd = isRedesignOn();
  const grid = getGridColors();
  const portColor = rd ? getSeriesColors().primary : "#1A8FD4";
  const benchColor = rd ? getSeriesColors().muted : "rgba(148,163,184,0.6)";

  const ddBadge =
    maxDD < -0.001
      ? `${maxDD.toFixed(1)}% max drawdown`
      : "no drawdown";
  const recoveryBadge =
    recovery === "recovered" && ttr != null
      ? `recovered in ${ttr} trading days`
      : recovery === "still_underwater"
      ? "did not recover within window"
      : null;

  return (
    <div className="analysisResultPanel">
      <h3 className="analysisResultTitle">{data.scenario || "Historical Replay"}</h3>
      {data.period && (
        <p className="analysisResultDesc" style={{ opacity: 0.65, marginBottom: 12 }}>
          {data.period}
        </p>
      )}

      <MethodologyCard>
        We replay your <em>current</em> holdings through the actual daily prices from this period.
        The chart shows what your portfolio would have done day by day if you'd held it back then.
        {coverage && coverage.fallback_count > 0 && (
          <> Some positions didn't exist back then — those are modeled with the S&amp;P 500 (see coverage note below).</>
        )}
      </MethodologyCard>

      {/* Headline numbers */}
      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", margin: "6px 0 12px" }}>
        <div>
          <div className="rd-sechead" style={{ fontSize: "0.66rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)" }}>
            Portfolio
          </div>
          <div className="rd-num" style={{ fontSize: "1.2rem", fontWeight: 700, color: "var(--text)" }}>
            {portReturn >= 0 ? "+" : ""}{portReturn.toFixed(1)}%
          </div>
          <div className="rd-num" style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
            {fc(data.portfolio_dollar_impact || 0)}
          </div>
        </div>
        <div>
          <div className="rd-sechead" style={{ fontSize: "0.66rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)" }}>
            S&amp;P 500
          </div>
          <div className="rd-num" style={{ fontSize: "1.2rem", fontWeight: 700, color: "var(--text)", opacity: 0.7 }}>
            {benchReturn >= 0 ? "+" : ""}{benchReturn.toFixed(1)}%
          </div>
        </div>
        <div>
          <div className="rd-sechead" style={{ fontSize: "0.72rem", textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)" }}>
            <InfoTooltip term="max_drawdown" label="Path" />
          </div>
          <div style={{ fontSize: "0.92rem", color: "var(--text)", marginTop: 6 }}>
            {ddBadge}
          </div>
          {recoveryBadge && (
            <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{recoveryBadge}</div>
          )}
          {maxDD < -0.001 && (
            <Interpretation>
              Worst peak-to-trough drop along the path
              {ttr != null && (
                <> · {Math.round(ttr / 21)} {Math.round(ttr / 21) === 1 ? "month" : "months"} of trading to recover</>
              )}
            </Interpretation>
          )}
        </div>
      </div>

      {/* Daily NAV chart */}
      {chartData.length > 0 && (
        <div style={{ width: "100%", height: 260, marginBottom: 16 }}>
          <ResponsiveContainer>
            <ComposedChart data={chartData}>
              <XAxis
                dataKey="ts"
                tick={{ fontSize: 10, fill: "var(--muted)" }}
                interval={Math.max(1, Math.floor(chartData.length / 8))}
              />
              <YAxis
                yAxisId="left"
                tick={{ fontSize: 10, fill: "var(--muted)" }}
                tickFormatter={(v) => `$${(v / 1000).toFixed(0)}k`}
              />
              <YAxis
                yAxisId="right"
                orientation="right"
                tick={{ fontSize: 10, fill: "var(--muted)" }}
                tickFormatter={(v) => `${v}%`}
                domain={["dataMin - 5", 0]}
              />
              <Tooltip
                {...getTooltipStyle()}
                formatter={(value: any, key: any) => {
                  if (key === "drawdown") return [`${Number(value).toFixed(1)}%`, "Drawdown"];
                  if (key === "portfolio") return [fc(Number(value)), "Portfolio"];
                  if (key === "benchmark") return [fc(Number(value)), "S&P 500"];
                  return [value, key];
                }}
              />
              <Area
                yAxisId="right"
                type="monotone"
                dataKey="drawdown"
                stroke="rgba(var(--overlay-rgb, 148,163,184),0.20)"
                fill="rgba(var(--overlay-rgb, 148,163,184),0.06)"
                strokeWidth={1}
                isAnimationActive={false}
              />
              <Line
                yAxisId="left"
                type="monotone"
                dataKey="benchmark"
                stroke={benchColor}
                strokeWidth={1.5}
                strokeDasharray="3 3"
                dot={false}
                isAnimationActive={false}
              />
              <Line
                yAxisId="left"
                type="monotone"
                dataKey="portfolio"
                stroke={portColor}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
              <ReferenceLine yAxisId="left" y={totalValue} stroke={rd ? grid.referenceLine : "rgba(148,163,184,0.35)"} strokeDasharray="2 4" />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}

      {data.interpretation && (
        <p style={{ fontSize: "0.88rem", color: "var(--text)", lineHeight: 1.6, marginBottom: 12 }}>
          {data.interpretation}
        </p>
      )}

      {/* Coverage flag */}
      {coverage && coverage.fallback_count > 0 && (
        <div style={{
          fontSize: "0.78rem",
          color: "var(--muted)",
          padding: "8px 12px",
          background: "var(--card2, rgba(var(--overlay-rgb),0.04))",
          border: "1px solid var(--border)",
          borderRadius: 6,
          marginBottom: 12,
        }}>
          <strong style={{ color: "var(--tone-warn)" }}>Coverage note:</strong>{" "}
          {coverage.fallback_count} of {coverage.observed_count + coverage.fallback_count} positions used
          the S&amp;P 500 series as a proxy because they had no price history during this window.{" "}
          <button
            type="button"
            onClick={() => setShowFallback((v) => !v)}
            style={{
              background: "none",
              border: "none",
              color: "var(--accent)",
              cursor: "pointer",
              padding: 0,
              fontSize: "0.78rem",
            }}
          >
            {showFallback ? "Hide list" : "Show symbols"}
          </button>
          {showFallback && (
            <div style={{ marginTop: 6, color: "var(--text)" }}>
              {coverage.fallback_symbols.join(", ")}
            </div>
          )}
        </div>
      )}

      {/* Worst contributors */}
      {data.worst_positions && data.worst_positions.length > 0 && (
        <div>
          <h4 style={{ fontSize: "0.85rem", marginBottom: 8, fontWeight: 600 }}>Worst contributors</h4>
          <div style={{ display: "grid", gridTemplateColumns: "1fr auto auto auto", gap: "4px 12px", fontSize: "0.82rem" }}>
            <div className="rd-sechead" style={{ color: "var(--muted)", fontWeight: 600 }}>Symbol</div>
            <div className="rd-sechead" style={{ color: "var(--muted)", fontWeight: 600, textAlign: "right" }}>Wt</div>
            <div className="rd-sechead" style={{ color: "var(--muted)", fontWeight: 600, textAlign: "right" }}>Period</div>
            <div className="rd-sechead" style={{ color: "var(--muted)", fontWeight: 600, textAlign: "right" }}>$ Impact</div>
            {data.worst_positions.map((p) => (
              <>
                <button
                  key={`sym-${p.symbol}`}
                  type="button"
                  onClick={() => onOpenResearch?.(p.symbol)}
                  style={{
                    background: "none",
                    border: "none",
                    color: "var(--accent)",
                    cursor: onOpenResearch ? "pointer" : "default",
                    padding: 0,
                    fontWeight: 500,
                    textAlign: "left",
                  }}
                >
                  {p.symbol}
                  {p.fallback && <span style={{ color: "var(--tone-warn)", marginLeft: 4 }}>*</span>}
                </button>
                <div className="rd-num" style={{ textAlign: "right" }}>{p.weight_pct.toFixed(1)}%</div>
                <div className="rd-num" style={{ textAlign: "right", color: p.period_return_pct < 0 ? "var(--tone-bad)" : "var(--text)" }}>
                  {p.period_return_pct >= 0 ? "+" : ""}{p.period_return_pct.toFixed(1)}%
                </div>
                <div className="rd-num" style={{ textAlign: "right" }}>{fc(p.dollar_impact)}</div>
              </>
            ))}
          </div>
        </div>
      )}

      {data.methodology && (
        <p style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5, marginTop: 16, opacity: 0.7 }}>
          {data.methodology}
        </p>
      )}
    </div>
  );
}
