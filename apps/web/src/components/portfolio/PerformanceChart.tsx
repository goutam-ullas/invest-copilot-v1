"use client";

import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import {
  Area,
  ComposedChart,
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend,
} from "recharts";
import { portfolioPerformance } from "@/lib/client";
import { useFormat } from "@/lib/useFormat";
import { useAuth } from "@/providers/AuthProvider";
import { getTooltipStyle, getChartColors, getSeriesColors, getGridColors } from "../charts/theme";
import { isRedesignOn } from "@/lib/useRedesign";
import { Jargon } from "@/components/shared/Jargon";

const WINDOWS = [
  { key: "week", label: "1W" },
  { key: "month", label: "1M" },
  { key: "quarter", label: "3M" },
  { key: "ytd", label: "YTD" },
  { key: "year", label: "1Y" },
  { key: "5y", label: "5Y" },
  { key: "all", label: "All" },
] as const;

export type WindowKey = typeof WINDOWS[number]["key"];
type ChartMode = "value" | "growth";
type ReturnMode = "twr" | "mwr";

const AVAILABLE_BENCHMARKS = [
  { sym: "SPY", label: "S&P 500", color: "#6b7280" },
  { sym: "QQQ", label: "Nasdaq", color: "#a78bfa" },
  { sym: "IWM", label: "Russell 2K", color: "#f59e0b" },
  { sym: "AGG", label: "Bonds", color: "#34d399" },
];

// 2026-05-15 — color-coding helpers for the perf-chart metrics row.
// Thresholds match the ranges already documented in lib/glossary.ts so
// the in-page color matches what the Jargon tooltip reads. Three tones
// only: good / warn / bad — matches the rest of the app's pattern.
const TONE_GOOD = "var(--tone-good, #4ade80)";
const TONE_WARN = "var(--tone-warn, #fbbf24)";
const TONE_BAD = "var(--tone-bad, #f87171)";

function toneSharpe(s: number): string {
  // Sharpe >1.5 excellent · 1.0-1.5 strong · 0.5-1.0 ok · <0.5 weak
  if (!Number.isFinite(s)) return "var(--text)";
  if (s >= 1.0) return TONE_GOOD;
  if (s >= 0.5) return TONE_WARN;
  return TONE_BAD;
}
function sharpeTooltip(s: number): string {
  if (s >= 1.5) return `${s.toFixed(2)} — excellent risk-adjusted return`;
  if (s >= 1.0) return `${s.toFixed(2)} — strong risk-adjusted return`;
  if (s >= 0.5) return `${s.toFixed(2)} — moderate; volatility partly rewarded`;
  return `${s.toFixed(2)} — weak; volatility not adequately rewarded`;
}

function toneVolatility(v: number): string {
  // Volatility expressed as a decimal (0.15 = 15%). <15% low · 15-25% moderate · >25% high.
  const pct = Math.abs(v) <= 1.5 ? v * 100 : v;
  if (!Number.isFinite(pct)) return "var(--text)";
  if (pct < 15) return TONE_GOOD;
  if (pct < 25) return TONE_WARN;
  return TONE_BAD;
}
function volatilityTooltip(v: number): string {
  const pct = Math.abs(v) <= 1.5 ? v * 100 : v;
  if (pct < 15) return `${pct.toFixed(1)}% — low volatility (typical for diversified blue-chip portfolios)`;
  if (pct < 25) return `${pct.toFixed(1)}% — moderate volatility (typical broad-market range)`;
  return `${pct.toFixed(1)}% — high volatility (typical for growth-heavy or concentrated portfolios)`;
}

function toneMaxDrawdown(dd: number): string {
  // Max DD as decimal, always negative or zero. Better than -10% = good,
  // -10% to -20% = warn, worse than -20% = bad.
  if (!Number.isFinite(dd)) return "var(--text)";
  if (dd >= -0.1) return TONE_GOOD;
  if (dd >= -0.2) return TONE_WARN;
  return TONE_BAD;
}
function maxDrawdownTooltip(dd: number): string {
  const pct = dd * 100;
  if (dd >= -0.1) return `${pct.toFixed(1)}% — modest drawdown; well-contained`;
  if (dd >= -0.2) return `${pct.toFixed(1)}% — meaningful drawdown; check concentration`;
  return `${pct.toFixed(1)}% — heavy drawdown; expect material peak-to-trough swings`;
}

interface Props {
  onUploadCSV?: () => void;
  /**
   * 2026-05-19 — Fires after each successful load. PortfolioScreen
   * subscribes so PerformanceSection's metric tiles + monthly heatmap
   * stay in sync with the window the user picked here. Optional;
   * other call sites (e.g. PortfolioSummaryCard) ignore it.
   */
  onPerfDataLoaded?: (perfData: any) => void;
  /** Keeps chart-adjacent explanations on the same time period. */
  onWindowChange?: (window: WindowKey) => void;
}

export function PerformanceChart({ onUploadCSV, onPerfDataLoaded, onWindowChange }: Props) {
  const { currencySymbol, fmtC, fmtCC, fmtD, fmtDS } = useFormat();
  const { isDemoSession } = useAuth();
  const [window, setWindow] = useState<WindowKey>("ytd");
  const [chartMode, setChartMode] = useState<ChartMode>("value");
  const [returnMode, setReturnMode] = useState<ReturnMode>("twr");
  const [activeBenchmarks, setActiveBenchmarks] = useState<Set<string>>(new Set(["SPY"]));
  const [data, setData] = useState<any>(null);
  const [initialLoading, setInitialLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async (w: WindowKey, benchmarks: string[]) => {
    const isInitial = !data;
    if (isInitial) setInitialLoading(true);
    else setRefreshing(true);
    try {
      const resp = await portfolioPerformance(w, null, null, benchmarks);
      setData(resp);
      if (onPerfDataLoaded) onPerfDataLoaded(resp);
    } catch {
      // On error during refresh, keep old data; on initial load, leave null
      if (isInitial) setData(null);
    } finally {
      setInitialLoading(false);
      setRefreshing(false);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onPerfDataLoaded]);

  // Re-fetch when window or active benchmarks change
  const benchArray = useMemo(() => Array.from(activeBenchmarks), [activeBenchmarks]);
  useEffect(() => {
    load(window, benchArray);
  }, [window, benchArray, load]);

  const toggleBenchmark = (sym: string) => {
    setActiveBenchmarks((prev) => {
      const next = new Set(prev);
      if (next.has(sym)) next.delete(sym);
      else next.add(sym);
      return next;
    });
  };

  // Build chart data based on mode — dynamic benchmarks
  const chartData = useMemo(() => {
    if (!data?.dates) return [];
    const dates: string[] = data.dates;

    return dates.map((d: string, i: number) => {
      const point: Record<string, any> = { date: d };

      if (chartMode === "value") {
        const nav: number[] = data.portfolio_nav || [];
        point.portfolio = nav[i] ?? null;
        for (const sym of Array.from(activeBenchmarks)) {
          const benchNav = data.benchmark_nav?.[sym] || [];
          point[sym] = benchNav[i] ?? null;
        }
      } else {
        const retSeries: number[] = data.portfolio_return_series || [];
        point.portfolio = retSeries[i] != null ? retSeries[i] * 100 : null;
        for (const sym of Array.from(activeBenchmarks)) {
          const benchRet = data.benchmarks?.[sym] || [];
          point[sym] = benchRet[i] != null ? benchRet[i] * 100 : null;
        }
      }
      return point;
    });
  }, [data, chartMode, activeBenchmarks]);

  // Check which benchmarks have data
  const benchmarksWithData = useMemo(() => {
    if (!chartData.length) return new Set<string>();
    const result = new Set<string>();
    for (const sym of Array.from(activeBenchmarks)) {
      if (chartData.some((d) => d[sym] != null)) result.add(sym);
    }
    return result;
  }, [chartData, activeBenchmarks]);

  const metrics = data?.metrics || {};
  const twr = data?.twr ?? metrics.twr;
  const mwr = metrics.mwr;
  const mwrAnnualized = metrics.mwr_annualized;

  const totalReturn = data?.portfolio_return_series;
  const lastReturn = Array.isArray(totalReturn) && totalReturn.length > 0
    ? totalReturn[totalReturn.length - 1]
    : null;

  // Displayed return value based on toggle
  const displayReturn = returnMode === "twr" ? (twr ?? lastReturn) : mwr;

  // MWR mode with no data — show empty state instead of chart
  const showMwrEmpty = returnMode === "mwr" && mwr == null;
  // What the headline shows for the mode that is actually selected.
  const selectedReturn = returnMode === "mwr" ? mwr : twr;

  // Window-aware tick formatting
  const tickFormatter = useMemo(() => {
    switch (window) {
      case "week":
      case "month":
        return (v: string) => fmtDS(v);
      case "quarter":
      case "ytd":
        return (v: string) => fmtDS(v);
      default: // year, 5y, all
        return (v: string) => fmtDS(v);
    }
  }, [window]);

  const minTickGap = ["week", "month"].includes(window) ? 25
    : ["3y", "5y", "all"].includes(window) ? 60
    : 40;

  // Chart house-style — read at render time (not module scope) so the
  // Editorial-Terminal redesign flag + light/dark theme resolve live.
  // Gated on the redesign flag so flag-OFF stays byte-identical to the
  // original literals; flag-ON adopts the theme-aware Editorial-Terminal
  // grid/axis/primary-series tones. Benchmark line colors are categorical
  // identities (like SECTOR_COLORS) and stay as authored in both modes.
  const rdOn = isRedesignOn();
  const gridStroke = rdOn ? getGridColors().grid : "rgba(148,163,184,0.16)";
  const axisFill = rdOn ? getChartColors().axis : "#6b7280";
  const portfolioStroke = rdOn ? getSeriesColors().primary : "#1A8FD4";
  // Mobile review (C1): the SPY benchmark's authored grey (#6b7280) vanished on
  // the warm dark card. When the redesign palette is on, remap that one grey to
  // the theme-aware high-contrast muted tone so "vs S&P 500" stays visible; the
  // other benchmarks keep their distinct categorical identities.
  const benchStroke = (color: string) =>
    rdOn && color === "#6b7280" ? getSeriesColors().muted : color;

  return (
    <section className="perfChartSection">
      {/* Header: toggles + window pills (the title "Performance" was
          dropped 2026-05-19 — chart is now the first thing in the
          Overview section, so the uppercase label shouted at the same
          level as the jump-bar tab and added no information). */}
      <div className="perfChartHeader">
        {/* The number goes where the empty space was. The header was
            right-aligned, so the whole left half sat blank while the return —
            the single most important figure on this screen — was exiled to a
            full-width bar underneath. It reads better as the chart's headline,
            and it costs a row rather than owning one. */}
        <div className="perfChartHeadline">
          {/* Always renders something. When MWR is selected without transaction
              history `mwr` is null, and an empty headline collapsed the header
              back to right-aligned controls over a blank left half — which is
              precisely the layout this replaced. A slot that disappears when
              its value is missing is not a layout, it is two layouts. */}
          {selectedReturn != null ? (
            <>
              <span
                className="perfChartHeadlineValue"
                style={{ color: selectedReturn >= 0 ? TONE_GOOD : TONE_BAD }}
              >
                {selectedReturn >= 0 ? "+" : ""}{(selectedReturn * 100).toFixed(2)}%
              </span>
              <span className="perfChartHeadlineNote">
                {returnMode === "mwr" ? (
                  <>
                    Your return (MWR) includes your buy/sell timing
                    {mwrAnnualized != null && mwr != null
                      && Math.abs(mwrAnnualized - mwr) > 0.005
                      ? ` · ${mwrAnnualized >= 0 ? "+" : ""}${(mwrAnnualized * 100).toFixed(1)}% annualized` : ""}
                    {twr != null ? ` · Market return ${twr >= 0 ? "+" : ""}${(twr * 100).toFixed(1)}%` : ""}
                  </>
                ) : (
                  <>Market return (TWR) removes the effect of deposits and withdrawals</>
                )}
              </span>
            </>
          ) : (
            <span className="perfChartHeadlineNote">
              {returnMode === "mwr"
                ? "Your return needs transaction history. Import it to include the timing of your buys, sells, and deposits."
                : "Not enough price history to compute a return over this window."}
            </span>
          )}
        </div>

        {/* Pass 3 (P5): thirteen controls in one line was no hierarchy. Two rows:
            the period on top (what most people change), the measure and the
            overlay below it. */}
        <div className="perfChartControls">
          <div className="perfChartControlRow perfChartControlRow--period">
          <div className="perfChartWindows">
            {WINDOWS.map((w) => (
              <button
                key={w.key}
                className={`perfChartWindowBtn ${window === w.key ? "perfChartWindowActive" : ""}`}
                onClick={() => {
                  setWindow(w.key);
                  onWindowChange?.(w.key);
                }}
              >
                {w.label}
              </button>
            ))}
          </div>
          </div>
          <div className="perfChartControlRow perfChartControlRow--overlay">
          <div className="chartModeToggle">
            <button
              className={`chartModeBtn ${chartMode === "value" ? "chartModeBtnActive" : ""}`}
              onClick={() => setChartMode("value")}
              title={`Show portfolio value (${currencySymbol})`}
            >{currencySymbol}</button>
            <button
              className={`chartModeBtn ${chartMode === "growth" ? "chartModeBtnActive" : ""}`}
              onClick={() => setChartMode("growth")}
              title="Show cumulative return (%)"
            >%</button>
          </div>
          <div className="chartModeToggle" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <button
              className={`chartModeBtn ${returnMode === "twr" ? "chartModeBtnActive" : ""}`}
              onClick={() => setReturnMode("twr")}
              aria-label="Switch to Time-Weighted Return"
            >Market return</button>
            <Jargon term="twr" iconOnly />
            <button
              className={`chartModeBtn ${returnMode === "mwr" ? "chartModeBtnActive" : ""}`}
              onClick={() => setReturnMode("mwr")}
              aria-label="Switch to Money-Weighted Return"
            >My return</button>
            <Jargon term="mwr" iconOnly />
          </div>
          {/* 2026-05-19 — Benchmark pills moved up here from their own
              row below the chart header. One single controls row now
              flows left→right: $/%/TWR/MWR · window pills · benchmark
              pills. The old `perfChartMetricsRow` wrapper is retired. */}
          <div className="benchmarkPills">
            {AVAILABLE_BENCHMARKS.map((b) => (
              <button
                key={b.sym}
                className={`benchmarkPill ${activeBenchmarks.has(b.sym) ? "benchmarkPillActive" : ""}`}
                onClick={() => toggleBenchmark(b.sym)}
                title={b.label}
              >
                {b.sym}
              </button>
            ))}
          </div>
          </div>
        </div>
      </div>

      {twr != null && mwr != null && Math.abs((mwr - twr) * 100) > 10 && (
        <div style={{ padding: "6px 12px", margin: "0 0 4px", background: "rgba(51,136,204,0.08)", borderRadius: 8, fontSize: "0.75rem", color: "var(--muted)", lineHeight: 1.4 }}>
          <strong style={{ color: "var(--text)" }}>Why the gap?</strong>{" "}
          Market return ({(twr * 100).toFixed(1)}%) removes deposits and withdrawals.
          Your return ({(mwr * 100).toFixed(1)}%) includes when your money entered or left the portfolio.
          A large gap means the timing of deposits or withdrawals significantly affected your returns.
        </div>
      )}

      {/* Limited data note */}
      {data?.data_limited && data?.data_start && !initialLoading && (
        <div style={{ padding: "4px 10px", margin: "0 0 4px", fontSize: "0.7rem", color: "var(--muted)", opacity: 0.8 }}>
          Price history starts {new Date(data.data_start + "T00:00:00").toLocaleDateString("en-US", { month: "short", year: "numeric" })} — longer windows may show similar results
        </div>
      )}

      {/* Chart */}
      <div className={`perfChartContainer ${refreshing ? "perfChartRefreshing" : ""}`}>
        {initialLoading ? (
          <div className="perfChartSkeleton">
            <div className="perfChartSkeletonYAxis">
              {[1, 2, 3, 4].map((i) => (
                <div key={i} className="skeletonLine" style={{ width: 36, height: 10 }} />
              ))}
            </div>
            <div className="perfChartSkeletonArea">
              <svg viewBox="0 0 400 180" preserveAspectRatio="none" className="perfChartSkeletonWave">
                <path
                  d="M0,140 C30,130 60,100 100,90 C140,80 170,110 200,100 C230,90 260,60 300,70 C340,80 370,50 400,40 L400,180 L0,180 Z"
                  fill="rgba(51,136,204,0.06)"
                />
                <path
                  d="M0,140 C30,130 60,100 100,90 C140,80 170,110 200,100 C230,90 260,60 300,70 C340,80 370,50 400,40"
                  fill="none"
                  stroke="rgba(51,136,204,0.15)"
                  strokeWidth="2"
                />
              </svg>
            </div>
          </div>
        ) : showMwrEmpty ? (
          <div className="perfChartEmpty">
            <div>Import transaction history to calculate your return</div>
            {onUploadCSV && (
              <button className="mwrUploadBtn perfChartUploadLink" onClick={onUploadCSV}>
                Upload transaction history
              </button>
            )}
          </div>
        ) : chartData.length <= 1 ? (
          <div className="perfChartEmpty">{isDemoSession ? "This chart tracks portfolio value over time. Sign up and import your holdings to see live performance." : "Not enough price history for this window"}</div>
        ) : (
          <ResponsiveContainer width="100%" height={220}>
            <ComposedChart data={chartData} margin={{ top: 8, right: 8, bottom: 0, left: 8 }}>
              <defs>
                <linearGradient id="perfChartFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={portfolioStroke} stopOpacity={0.22} />
                  <stop offset="100%" stopColor={portfolioStroke} stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
              <XAxis
                dataKey="date"
                tick={{ fontSize: 11, fill: axisFill }}
                tickFormatter={tickFormatter}
                axisLine={false}
                tickLine={false}
                minTickGap={minTickGap}
              />
              <YAxis
                tick={{ fontSize: 11, fill: axisFill }}
                // Phase 7.48 (C1) — use compact currency on the value-mode
                // axis so $276B doesn't render as "$276,000,000,000"
                // (which got truncated in the 55px-wide axis to "$0,000,000"
                // for large 13F-style portfolios). fmtCC produces $276.0B.
                // Tooltip still shows full precision for the hover state.
                tickFormatter={chartMode === "value"
                  ? (v: number) => fmtCC(v)
                  : (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`
                }
                axisLine={false}
                tickLine={false}
                width={64}
                domain={["auto", "auto"]}
              />
              <Tooltip
                {...getTooltipStyle()}
                labelFormatter={(v: string) => fmtD(v)}
                formatter={(v: number, name: string) => {
                  const formatted = chartMode === "value"
                    ? fmtC(v, undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 })
                    : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`;
                  const label = name === "portfolio"
                    ? "Portfolio"
                    : AVAILABLE_BENCHMARKS.find((b) => b.sym === name)?.label || name;
                  return [formatted, label];
                }}
              />
              {/* Pass 3 (P5): an area fill under the portfolio line so the
                  chart reads as a shape, not a hairline on an empty grid.
                  The fill carries no legend or tooltip entry of its own. */}
              <Area
                type="monotone"
                dataKey="portfolio"
                stroke="none"
                fill="url(#perfChartFill)"
                legendType="none"
                tooltipType="none"
                isAnimationActive={false}
              />
              <Line
                type="monotone"
                dataKey="portfolio"
                stroke={portfolioStroke}
                strokeWidth={2}
                dot={false}
                name="portfolio"
              />
              {AVAILABLE_BENCHMARKS.map((b) =>
                benchmarksWithData.has(b.sym) ? (
                  <Line
                    key={b.sym}
                    type="monotone"
                    dataKey={b.sym}
                    stroke={benchStroke(b.color)}
                    strokeWidth={1}
                    strokeDasharray="4 4"
                    dot={false}
                    name={b.sym}
                  />
                ) : null
              )}
              <Legend
                formatter={(value: string) =>
                  value === "portfolio"
                    ? "Portfolio"
                    : AVAILABLE_BENCHMARKS.find((b) => b.sym === value)?.label || value
                }
                wrapperStyle={{ fontSize: 11, color: axisFill }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        )}
      </div>
    </section>
  );
}
