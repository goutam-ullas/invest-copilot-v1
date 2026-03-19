"use client";

import { useCallback, useEffect, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import {
  portfolioMetrics,
  portfolioEnrichedHoldings,
  portfolioHealthCheck,
  portfolioRebalancePlan,
  portfolioFactorExposure,
  portfolioPerformance,
} from "@/lib/client";
import type {
  PortfolioMetricsResponse,
  EnrichedHolding,
  PortfolioHealth,
  RebalancePlan,
  FactorExposureResponse,
  PortfolioPerfResponse,
} from "@/lib/types";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";

/* ── Helpers ── */

function fmtDollars(v: number | null | undefined): string {
  if (v == null) return "—";
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(1)}K`;
  return `${sign}$${abs.toFixed(0)}`;
}

function fmtPct(v: number | null | undefined): string {
  if (v == null) return "—";
  const pct = v * 100;
  const sign = pct >= 0 ? "+" : "";
  return `${sign}${pct.toFixed(1)}%`;
}

function pnlColor(v: number | null | undefined): string {
  if (v == null) return "var(--muted)";
  return v >= 0 ? "var(--tone-good)" : "var(--tone-bad)";
}

function actionColor(action?: string | null) {
  if (!action) return { bg: "rgba(107,114,128,0.15)", color: "var(--muted)" };
  const a = action.toLowerCase();
  if (a.includes("buy") || a.includes("add") || a.includes("increase"))
    return { bg: "rgba(74,222,128,0.12)", color: "var(--tone-good)" };
  if (a.includes("sell") || a.includes("reduce") || a.includes("trim"))
    return { bg: "rgba(248,113,113,0.12)", color: "var(--tone-bad)" };
  return { bg: "rgba(251,191,36,0.12)", color: "var(--tone-warn)" };
}

/* ── Section wrapper (matches StockResearchCard pattern) ── */

const sectionStyle: React.CSSProperties = {
  background: "var(--card)",
  border: "1px solid var(--border)",
  borderRadius: 14,
  padding: "22px 24px",
  marginBottom: 14,
};

const labelStyle: React.CSSProperties = {
  fontSize: "0.7rem",
  letterSpacing: "0.12em",
  textTransform: "uppercase",
  color: "var(--muted)",
  fontWeight: 600,
  marginBottom: 14,
};

const subLabelStyle: React.CSSProperties = {
  fontSize: "0.78rem",
  color: "rgba(107,114,128,0.7)",
  fontWeight: 400,
  marginTop: 2,
  letterSpacing: "0.02em",
  textTransform: "none",
};

/* ── Component ── */

export function PortfolioSummaryCard() {
  const { setArtifact } = useChat();
  const [metrics, setMetrics] = useState<PortfolioMetricsResponse | null>(null);
  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [health, setHealth] = useState<PortfolioHealth | null>(null);
  const [rebalance, setRebalance] = useState<RebalancePlan | null>(null);
  const [factors, setFactors] = useState<FactorExposureResponse | null>(null);
  const [perf, setPerf] = useState<PortfolioPerfResponse | null>(null);
  const [loading, setLoading] = useState(true);

  // Chart controls
  const [perfWindow, setPerfWindow] = useState("year");
  const [selectedBenchmarks, setSelectedBenchmarks] = useState<string[]>(["SPY"]);
  const [returnType, setReturnType] = useState<"twr" | "mwr">("twr");
  const [perfLoading, setPerfLoading] = useState(false);

  useEffect(() => {
    Promise.allSettled([
      portfolioMetrics(),
      portfolioEnrichedHoldings(),
      portfolioHealthCheck(),
      portfolioRebalancePlan(),
      portfolioFactorExposure(),
      portfolioPerformance("year", null, null, ["SPY"]),
    ]).then(([m, h, hc, rb, fe, pf]) => {
      setMetrics(m.status === "fulfilled" ? m.value : null);
      setHoldings(
        h.status === "fulfilled"
          ? Array.isArray(h.value) ? h.value : (h.value as any)?.holdings || []
          : []
      );
      setHealth(hc.status === "fulfilled" ? hc.value : null);
      setRebalance(rb.status === "fulfilled" ? rb.value : null);
      setFactors(fe.status === "fulfilled" ? fe.value : null);
      setPerf(pf.status === "fulfilled" ? pf.value : null);
      setLoading(false);
    });
  }, []);

  // Re-fetch performance when window or benchmarks change
  const refetchPerf = useCallback((w: string, bm: string[]) => {
    setPerfLoading(true);
    portfolioPerformance(w, null, null, bm)
      .then((res) => setPerf(res))
      .catch(() => {})
      .finally(() => setPerfLoading(false));
  }, []);

  const handleWindowChange = useCallback((w: string) => {
    setPerfWindow(w);
    refetchPerf(w, selectedBenchmarks);
  }, [selectedBenchmarks, refetchPerf]);

  const handleBenchmarkToggle = useCallback((bm: string) => {
    setSelectedBenchmarks((prev) => {
      const next = prev.includes(bm) ? prev.filter((b) => b !== bm) : [...prev, bm];
      refetchPerf(perfWindow, next);
      return next;
    });
  }, [perfWindow, refetchPerf]);

  if (loading) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1rem", marginBottom: 8 }}>Analyzing your portfolio...</div>
        <div style={{ fontSize: "0.82rem" }}>Fetching holdings, signals, and recommendations</div>
      </div>
    );
  }

  if (!metrics) {
    return (
      <div style={{ padding: 40, textAlign: "center", color: "var(--muted)" }}>
        <div style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: 8 }}>No portfolio found</div>
        <div style={{ fontSize: "0.88rem" }}>Upload a CSV or connect your brokerage to get started.</div>
      </div>
    );
  }

  const sortedHoldings = [...holdings].sort((a, b) => (b.mkt_value || 0) - (a.mkt_value || 0));
  const flaggedHoldings = holdings.filter((h) => h.forensic_flag);
  const topTrades = (rebalance?.trades || []).slice(0, 5);
  const perfMetrics = perf?.metrics;

  // Factor tilts
  const tilts = factors?.tilts_json || {};
  const factorNames: Record<string, string> = {
    beta: "Beta", size: "Size", value: "Value",
    momentum: "Momentum", quality: "Quality", risk: "Risk",
  };

  return (
    <div>
      {/* ── 1. Portfolio Header ── */}
      <div style={sectionStyle}>
        <div style={labelStyle}>Portfolio Overview</div>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 16 }}>
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 4 }}>Total Value</div>
            <div style={{ fontSize: "1.8rem", fontWeight: 700, color: "var(--text)" }}>{fmtDollars(metrics.total_value)}</div>
          </div>
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 4 }}>Total P&L</div>
            <div style={{ fontSize: "1.5rem", fontWeight: 700, color: pnlColor(metrics.total_pnl) }}>{fmtDollars(metrics.total_pnl)}</div>
          </div>
          <div>
            <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 4 }}>Return</div>
            <div style={{ fontSize: "1.5rem", fontWeight: 700, color: pnlColor(metrics.total_pnl_pct) }}>{fmtPct(metrics.total_pnl_pct)}</div>
          </div>
        </div>
        {metrics.cost_basis_complete === false && (
          <div style={{ marginTop: 12, fontSize: "0.78rem", color: "var(--tone-warn)", display: "flex", alignItems: "center", gap: 6 }}>
            <span>⚠</span>
            <span>Cost basis incomplete — {metrics.cost_basis_positions_known}/{metrics.cost_basis_positions_total} positions have cost data</span>
          </div>
        )}
      </div>

      {/* ── 2. Portfolio Health ── */}
      {health && (
        <div style={sectionStyle}>
          <div style={labelStyle}>Portfolio Health</div>
          {/* Alignment bar */}
          {health.alignment_pct != null && (
            <div style={{ marginBottom: 16 }}>
              <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.82rem", marginBottom: 6 }}>
                <span style={{ color: "var(--muted)" }}>Analyst Alignment</span>
                <span style={{ color: "var(--text)", fontWeight: 700 }}>{health.alignment_pct.toFixed(0)}%</span>
              </div>
              <div style={{ background: "rgba(255,255,255,0.08)", borderRadius: 6, height: 8, overflow: "hidden" }}>
                <div style={{
                  width: `${Math.min(health.alignment_pct, 100)}%`,
                  background: health.alignment_pct >= 70 ? "var(--tone-good)" : health.alignment_pct >= 40 ? "var(--tone-warn)" : "var(--tone-bad)",
                  height: "100%", borderRadius: 6, transition: "width 0.6s ease",
                }} />
              </div>
            </div>
          )}
          {/* Stat row */}
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr 1fr", gap: 12 }}>
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: "1.3rem", fontWeight: 700, color: "var(--tone-good)" }}>{health.aligned_count ?? 0}</div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>Aligned</div>
            </div>
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: "1.3rem", fontWeight: 700, color: "var(--tone-warn)" }}>{health.misaligned_count ?? 0}</div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>Misaligned</div>
            </div>
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: "1.3rem", fontWeight: 700, color: "var(--muted)" }}>{health.uncovered_count ?? 0}</div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>Uncovered</div>
            </div>
            <div style={{ textAlign: "center" }}>
              <div style={{ fontSize: "1.3rem", fontWeight: 700, color: (health.forensic_flags ?? 0) > 0 ? "var(--tone-bad)" : "var(--muted)" }}>
                {health.forensic_flags ?? 0}
              </div>
              <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>Flags</div>
            </div>
          </div>
        </div>
      )}

      {/* ── 3. Performance Chart ── */}
      {perf && perf.dates && perf.dates.length > 0 && (
        <div style={sectionStyle}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 8 }}>
            <div style={labelStyle}>
              Performance
              <div style={subLabelStyle}>
                {returnType === "twr" ? "Time-Weighted" : "Money-Weighted"} Return:{" "}
                <span style={{ color: pnlColor(perfMetrics?.[returnType] ?? null), fontWeight: 700 }}>
                  {perfMetrics?.[returnType] != null ? fmtPct(perfMetrics[returnType]!) : "—"}
                </span>
              </div>
            </div>
            {/* TWR / MWR toggle */}
            <div className="pfChartControls" style={{ marginBottom: 0 }}>
              <div className="pfGroup">
                <button
                  className={`pfReturnToggle ${returnType === "twr" ? "active" : ""}`}
                  onClick={() => setReturnType("twr")}
                >TWR</button>
                <button
                  className={`pfReturnToggle ${returnType === "mwr" ? "active" : ""}`}
                  onClick={() => setReturnType("mwr")}
                >MWR</button>
              </div>
            </div>
          </div>

          {/* Time window + benchmark selectors */}
          <div className="pfChartControls">
            <div className="pfGroup">
              {["1m", "1y", "3y", "5y", "all"].map((w) => (
                <button
                  key={w}
                  className={`pfWindowBtn ${perfWindow === w ? "active" : ""}`}
                  onClick={() => handleWindowChange(w)}
                >{w === "1m" ? "1M" : w === "1y" ? "1Y" : w === "3y" ? "3Y" : w === "5y" ? "5Y" : "All"}</button>
              ))}
            </div>
            <div style={{ width: 1, height: 20, background: "var(--border)", margin: "0 4px" }} />
            {["SPY", "QQQ", "IWM"].map((bm) => (
              <button
                key={bm}
                className={`pfBenchmarkChip ${selectedBenchmarks.includes(bm) ? "active" : ""}`}
                onClick={() => handleBenchmarkToggle(bm)}
              >{bm}</button>
            ))}
          </div>

          {/* Chart */}
          <div style={{ position: "relative", opacity: perfLoading ? 0.5 : 1, transition: "opacity 0.2s" }}>
            <ResponsiveContainer width="100%" height={280}>
              <LineChart
                data={perf.dates.map((d, i) => {
                  const point: Record<string, string | number> = {
                    date: d,
                    portfolio: +(perf.portfolio_return_series[i] * 100).toFixed(2),
                  };
                  for (const [bm, series] of Object.entries(perf.benchmarks || {})) {
                    if (series[i] != null) {
                      point[bm] = +(series[i] * 100).toFixed(2);
                    }
                  }
                  return point;
                })}
                margin={{ top: 8, right: 8, left: -10, bottom: 0 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                <XAxis
                  dataKey="date"
                  tick={{ fontSize: 10, fill: "var(--muted)" }}
                  tickLine={false}
                  axisLine={{ stroke: "rgba(255,255,255,0.1)" }}
                  tickFormatter={(v: string) => {
                    const d = new Date(v);
                    return d.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
                  }}
                  interval="preserveStartEnd"
                  minTickGap={40}
                />
                <YAxis
                  tick={{ fontSize: 10, fill: "var(--muted)" }}
                  tickLine={false}
                  axisLine={false}
                  tickFormatter={(v: number) => `${v > 0 ? "+" : ""}${v.toFixed(0)}%`}
                  width={48}
                />
                <Tooltip
                  contentStyle={{
                    background: "var(--card)",
                    border: "1px solid var(--border)",
                    borderRadius: 8,
                    fontSize: "0.78rem",
                    color: "var(--text)",
                  }}
                  labelFormatter={(v: string) => {
                    const d = new Date(v);
                    return d.toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" });
                  }}
                  formatter={(value: number, name: string) => [
                    `${value > 0 ? "+" : ""}${value.toFixed(2)}%`,
                    name === "portfolio" ? "Portfolio" : name,
                  ]}
                />
                <Line
                  type="monotone"
                  dataKey="portfolio"
                  stroke="#5b8fb9"
                  strokeWidth={2}
                  dot={false}
                  activeDot={{ r: 4, strokeWidth: 0, fill: "#5b8fb9" }}
                />
                {selectedBenchmarks.map((bm) => {
                  const colors: Record<string, string> = { SPY: "#8884d8", QQQ: "#82ca9d", IWM: "#ffc658" };
                  return (
                    <Line
                      key={bm}
                      type="monotone"
                      dataKey={bm}
                      stroke={colors[bm] || "#888"}
                      strokeWidth={1.5}
                      strokeDasharray="4 3"
                      dot={false}
                      activeDot={{ r: 3, strokeWidth: 0, fill: colors[bm] || "#888" }}
                    />
                  );
                })}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* ── 4. Quick Wins (was 3) ── */}
      {topTrades.length > 0 && (
        <div style={sectionStyle}>
          <div style={labelStyle}>
            Quick Wins
            <div style={subLabelStyle}>Highest-priority adjustments to improve alignment</div>
          </div>
          {topTrades.map((t, i) => {
            const ac = actionColor(t.trade_action);
            return (
              <div
                key={t.symbol}
                onClick={() => setArtifact({ type: "stock_research", symbol: t.symbol })}
                style={{
                  display: "flex", alignItems: "center", gap: 12,
                  padding: "12px 8px", borderRadius: 10, cursor: "pointer",
                  borderBottom: i < topTrades.length - 1 ? "1px solid var(--border)" : "none",
                  transition: "background 0.15s",
                }}
                onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(255,255,255,0.03)"; }}
                onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = "transparent"; }}
              >
                {/* Symbol */}
                <div style={{ fontWeight: 700, fontSize: "0.92rem", color: "var(--text)", width: 52 }}>{t.symbol}</div>
                {/* Action badge */}
                <span style={{
                  background: ac.bg, color: ac.color, fontSize: "0.68rem", fontWeight: 700,
                  padding: "3px 8px", borderRadius: 6, letterSpacing: "0.04em",
                  textTransform: "uppercase", flexShrink: 0,
                }}>
                  {t.trade_action}
                </span>
                {/* Rationale */}
                <div style={{ flex: 1, fontSize: "0.82rem", color: "var(--muted)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", minWidth: 0 }}>
                  {t.rationale || "—"}
                </div>
                {/* Delta + Est $ */}
                <div style={{ textAlign: "right", flexShrink: 0 }}>
                  {t.delta_weight != null && (
                    <div style={{ fontSize: "0.82rem", fontWeight: 600, color: pnlColor(t.delta_weight) }}>
                      {t.delta_weight > 0 ? "+" : ""}{(t.delta_weight * 100).toFixed(1)}%
                    </div>
                  )}
                  {t.est_dollars != null && (
                    <div style={{ fontSize: "0.72rem", color: "var(--muted)" }}>{fmtDollars(Math.abs(t.est_dollars))}</div>
                  )}
                </div>
                {/* Forensic warning */}
                {t.forensic_flag && (
                  <span title="Forensic flag" style={{ color: "var(--tone-bad)", fontSize: "0.82rem", flexShrink: 0 }}>⚠</span>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* ── 4. Holdings ── */}
      {sortedHoldings.length > 0 && (
        <div style={sectionStyle}>
          <div style={labelStyle}>Holdings ({sortedHoldings.length})</div>
          {/* Header */}
          <div style={{ display: "grid", gridTemplateColumns: "64px 1fr 70px 64px 64px", gap: 8, padding: "0 8px 8px", fontSize: "0.68rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em" }}>
            <span>Symbol</span>
            <span>Action</span>
            <span style={{ textAlign: "right" }}>Value</span>
            <span style={{ textAlign: "right" }}>Weight</span>
            <span style={{ textAlign: "right" }}>Delta</span>
          </div>
          <div style={{ maxHeight: 400, overflowY: "auto" }}>
            {sortedHoldings.map((h, i) => {
              const ac = actionColor(h.analyst_action);
              return (
                <div
                  key={h.symbol}
                  onClick={() => setArtifact({ type: "stock_research", symbol: h.symbol })}
                  style={{
                    display: "grid", gridTemplateColumns: "64px 1fr 70px 64px 64px", gap: 8,
                    alignItems: "center", padding: "10px 8px", borderRadius: 8, cursor: "pointer",
                    borderBottom: i < sortedHoldings.length - 1 ? "1px solid var(--border)" : "none",
                    transition: "background 0.15s",
                  }}
                  onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(255,255,255,0.03)"; }}
                  onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = "transparent"; }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <span style={{ fontWeight: 700, fontSize: "0.88rem", color: "var(--text)" }}>{h.symbol}</span>
                    {h.forensic_flag && <span style={{ color: "var(--tone-bad)", fontSize: "0.72rem" }}>⚠</span>}
                  </div>
                  <div>
                    {h.analyst_action ? (
                      <span style={{ background: ac.bg, color: ac.color, fontSize: "0.66rem", fontWeight: 700, padding: "2px 7px", borderRadius: 5, textTransform: "uppercase" }}>
                        {h.analyst_action}
                      </span>
                    ) : (
                      <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>—</span>
                    )}
                  </div>
                  <div style={{ textAlign: "right", fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>{fmtDollars(h.mkt_value)}</div>
                  <div style={{ textAlign: "right", fontSize: "0.82rem", color: "var(--muted)" }}>
                    {h.current_weight != null ? `${(h.current_weight * 100).toFixed(1)}%` : "—"}
                  </div>
                  <div style={{ textAlign: "right", fontSize: "0.82rem", fontWeight: 600, color: pnlColor(h.delta_weight) }}>
                    {h.delta_weight != null ? `${h.delta_weight > 0 ? "+" : ""}${(h.delta_weight * 100).toFixed(1)}%` : "—"}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ── 5. Factor Profile ── */}
      {factors && Object.keys(tilts).length > 0 && (
        <div style={sectionStyle}>
          <div style={labelStyle}>
            Factor Profile
            <div style={subLabelStyle}>Portfolio factor tilts vs S&P 500</div>
          </div>
          {Object.entries(factorNames).map(([key, name]) => {
            const raw = (tilts as Record<string, number | string | null>)[key];
            if (raw == null) return null;
            const tilt = Number(raw);
            if (isNaN(tilt)) return null;
            const clamp = Math.min(Math.max(tilt, -0.5), 0.5);
            const pct = ((clamp + 0.5) / 1) * 100;
            const barColor = Math.abs(tilt) > 0.15 ? "var(--tone-warn)" : "var(--accent)";
            return (
              <div key={key} style={{ display: "flex", alignItems: "center", gap: 12, padding: "8px 0" }}>
                <div style={{ width: 80, fontSize: "0.82rem", color: "var(--muted)", flexShrink: 0 }}>{name}</div>
                <div style={{ flex: 1, height: 8, background: "rgba(255,255,255,0.06)", borderRadius: 4, position: "relative" }}>
                  {/* Center line */}
                  <div style={{ position: "absolute", left: "50%", top: 0, width: 1, height: "100%", background: "rgba(255,255,255,0.15)" }} />
                  {/* Tilt bar */}
                  <div style={{
                    position: "absolute",
                    top: 0, height: "100%", borderRadius: 4,
                    background: barColor,
                    left: tilt >= 0 ? "50%" : `${pct}%`,
                    width: `${Math.abs(tilt) / 1 * 100}%`,
                    maxWidth: "50%",
                    transition: "all 0.4s ease",
                  }} />
                </div>
                <div style={{ width: 55, textAlign: "right", fontSize: "0.78rem", fontWeight: 600, color: Math.abs(tilt) > 0.15 ? "var(--tone-warn)" : "var(--text)" }}>
                  {tilt > 0 ? "+" : ""}{tilt.toFixed(2)}
                </div>
              </div>
            );
          })}
          {factors.active_risk != null && (
            <div style={{ marginTop: 12, paddingTop: 12, borderTop: "1px solid var(--border)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>Active Risk (Tracking Error)</span>
              <span style={{ fontSize: "0.92rem", fontWeight: 700, color: Number(factors.active_risk) > 5 ? "var(--tone-warn)" : "var(--text)" }}>
                {Number(factors.active_risk).toFixed(1)}%
              </span>
            </div>
          )}
        </div>
      )}

      {/* ── 6. Risk Snapshot ── */}
      {perfMetrics && (
        <div style={sectionStyle}>
          <div style={labelStyle}>Risk Snapshot</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: 12 }}>
            {[
              { label: "Sharpe", val: perfMetrics.sharpe_ratio, fmt: (v: number) => v.toFixed(2), good: (v: number) => v > 0.5 },
              { label: "Max DD", val: perfMetrics.max_drawdown, fmt: (v: number) => `${(v * 100).toFixed(1)}%`, good: (v: number) => v > -0.15 },
              { label: "Beta", val: perfMetrics.beta, fmt: (v: number) => v.toFixed(2), good: () => true },
              { label: "Alpha", val: perfMetrics.alpha, fmt: (v: number) => `${(v * 100).toFixed(1)}%`, good: (v: number) => v > 0 },
              { label: "Volatility", val: perfMetrics.volatility, fmt: (v: number) => `${(v * 100).toFixed(1)}%`, good: (v: number) => v < 0.2 },
            ].map((m) => (
              <div key={m.label} style={{ textAlign: "center" }}>
                <div style={{
                  fontSize: "1.2rem", fontWeight: 700,
                  color: m.val == null ? "var(--muted)" : m.good(m.val) ? "var(--tone-good)" : "var(--tone-bad)",
                }}>
                  {m.val != null ? m.fmt(m.val) : "—"}
                </div>
                <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4, textTransform: "uppercase", letterSpacing: "0.06em" }}>{m.label}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── 7. Forensic Alerts ── */}
      {flaggedHoldings.length > 0 && (
        <div style={{ ...sectionStyle, background: "rgba(248,113,113,0.04)", border: "1px solid rgba(248,113,113,0.15)" }}>
          <div style={{ ...labelStyle, color: "var(--tone-bad)" }}>
            Forensic Alerts ({flaggedHoldings.length})
          </div>
          {flaggedHoldings.map((h, i) => (
            <div
              key={h.symbol}
              onClick={() => setArtifact({ type: "stock_research", symbol: h.symbol })}
              style={{
                display: "flex", alignItems: "center", gap: 12,
                padding: "10px 8px", cursor: "pointer", borderRadius: 8,
                borderBottom: i < flaggedHoldings.length - 1 ? "1px solid rgba(248,113,113,0.1)" : "none",
                transition: "background 0.15s",
              }}
              onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = "rgba(248,113,113,0.06)"; }}
              onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = "transparent"; }}
            >
              <span style={{ color: "var(--tone-bad)", fontSize: "0.92rem" }}>⚠</span>
              <span style={{ fontWeight: 700, fontSize: "0.88rem", color: "var(--text)", width: 52 }}>{h.symbol}</span>
              <span style={{ flex: 1, fontSize: "0.82rem", color: "var(--muted)" }}>{h.forensic_detail || "Flagged for review"}</span>
            </div>
          ))}
        </div>
      )}

      {/* ── Footer ── */}
      <div style={{ fontSize: "0.72rem", color: "rgba(107,114,128,0.5)", padding: "16px 0", lineHeight: 1.5 }}>
        Portfolio data refreshed as of {(metrics as any).as_of || "today"}. Click any holding for detailed research.
      </div>
    </div>
  );
}
