"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import {
  LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend,
} from "recharts";
import { portfolioPerformance } from "@/lib/client";

const WINDOWS = [
  { key: "week", label: "1W" },
  { key: "month", label: "1M" },
  { key: "quarter", label: "3M" },
  { key: "ytd", label: "YTD" },
  { key: "year", label: "1Y" },
  { key: "all", label: "All" },
] as const;

type WindowKey = typeof WINDOWS[number]["key"];
type ChartMode = "value" | "growth";

export function PerformanceChart() {
  const [window, setWindow] = useState<WindowKey>("ytd");
  const [chartMode, setChartMode] = useState<ChartMode>("value");
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async (w: WindowKey) => {
    setLoading(true);
    try {
      const resp = await portfolioPerformance(w);
      setData(resp);
    } catch {
      setData(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(window); }, [window, load]);

  const handleWindowChange = (w: WindowKey) => {
    setWindow(w);
  };

  // Build chart data based on mode
  const chartData = useMemo(() => {
    if (!data?.dates) return [];
    const dates: string[] = data.dates;

    if (chartMode === "value") {
      // Value mode: portfolio NAV + benchmark NAV (both in dollars)
      const nav: number[] = data.portfolio_nav || [];
      const benchNav = data.benchmark_nav?.SPY || data.benchmark_nav?.spy || [];
      return dates.map((d: string, i: number) => ({
        date: d,
        portfolio: nav[i] ?? null,
        spy: benchNav[i] ?? null,
      }));
    } else {
      // Growth mode: cumulative return series (both as %)
      const retSeries: number[] = data.portfolio_return_series || [];
      const benchRet = data.benchmarks?.SPY || data.benchmarks?.spy || [];
      return dates.map((d: string, i: number) => ({
        date: d,
        portfolio: retSeries[i] != null ? retSeries[i] * 100 : null,
        spy: benchRet[i] != null ? benchRet[i] * 100 : null,
      }));
    }
  }, [data, chartMode]);

  const hasSpy = chartData.length > 0 && chartData.some((d) => d.spy != null);

  const metrics = data?.metrics || {};
  const twr = data?.twr;
  const totalReturn = data?.portfolio_return_series;
  const lastReturn = Array.isArray(totalReturn) && totalReturn.length > 0
    ? totalReturn[totalReturn.length - 1]
    : null;

  // SPY benchmark return
  const benchReturnSeries = data?.benchmarks?.SPY || data?.benchmarks?.spy || [];
  const spyReturn = Array.isArray(benchReturnSeries) && benchReturnSeries.length > 0
    ? benchReturnSeries[benchReturnSeries.length - 1]
    : null;
  const spyIsReturnSeries = Array.isArray(benchReturnSeries) && benchReturnSeries.length > 1
    && Math.abs(benchReturnSeries[0]) < 0.5;
  const spyReturnPct = spyIsReturnSeries && spyReturn != null ? spyReturn : null;

  return (
    <section className="perfChartSection">
      {/* Header: title + mode toggle + window pills */}
      <div className="perfChartHeader">
        <h3 className="perfChartTitle">Performance</h3>
        <div className="perfChartControls">
          <div className="chartModeToggle">
            <button
              className={`chartModeBtn ${chartMode === "value" ? "chartModeBtnActive" : ""}`}
              onClick={() => setChartMode("value")}
              title="Show portfolio value ($)"
            >$</button>
            <button
              className={`chartModeBtn ${chartMode === "growth" ? "chartModeBtnActive" : ""}`}
              onClick={() => setChartMode("growth")}
              title="Show cumulative return (%)"
            >%</button>
          </div>
          <div className="perfChartWindows">
            {WINDOWS.map((w) => (
              <button
                key={w.key}
                className={`perfChartWindowBtn ${window === w.key ? "perfChartWindowActive" : ""}`}
                onClick={() => handleWindowChange(w.key)}
              >
                {w.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Key metrics row */}
      {!loading && (lastReturn != null || metrics.sharpe_ratio != null) && (
        <div className="perfChartMetrics">
          {twr != null && (
            <div className="perfChartMetric">
              <span className="perfChartMetricLabel" title="Time-weighted return — measures portfolio performance independent of cash flows">TWR</span>
              <span className={`perfChartMetricValue ${twr >= 0 ? "positive" : "negative"}`}>
                {twr >= 0 ? "+" : ""}{(twr * 100).toFixed(1)}%
              </span>
            </div>
          )}
          {twr == null && lastReturn != null && (
            <div className="perfChartMetric">
              <span className="perfChartMetricLabel" title="Total return over the selected period">Return</span>
              <span className={`perfChartMetricValue ${lastReturn >= 0 ? "positive" : "negative"}`}>
                {lastReturn >= 0 ? "+" : ""}{(lastReturn * 100).toFixed(1)}%
              </span>
            </div>
          )}
          {spyReturnPct != null && (
            <div className="perfChartMetric">
              <span className="perfChartMetricLabel" title="S&P 500 return over the same period">vs S&P 500</span>
              <span className={`perfChartMetricValue ${spyReturnPct >= 0 ? "positive" : "negative"}`}>
                {spyReturnPct >= 0 ? "+" : ""}{(spyReturnPct * 100).toFixed(1)}%
              </span>
            </div>
          )}
          {metrics.sharpe_ratio != null && (
            <div className="perfChartMetric">
              <span className="perfChartMetricLabel" title="Risk-adjusted return. Above 1.0 is good, above 2.0 is excellent">Sharpe</span>
              <span className="perfChartMetricValue">{Number(metrics.sharpe_ratio).toFixed(2)}</span>
            </div>
          )}
          {metrics.max_drawdown != null && (
            <div className="perfChartMetric">
              <span className="perfChartMetricLabel" title="Largest peak-to-trough decline. Measures worst-case loss">Max DD</span>
              <span className={`perfChartMetricValue ${metrics.max_drawdown < -0.1 ? "negative" : ""}`}>
                {(metrics.max_drawdown * 100).toFixed(1)}%
              </span>
            </div>
          )}
          {metrics.volatility != null && (
            <div className="perfChartMetric">
              <span className="perfChartMetricLabel" title="Annualized standard deviation of daily returns. Lower = smoother ride">Volatility</span>
              <span className="perfChartMetricValue">{(metrics.volatility * 100).toFixed(1)}%</span>
            </div>
          )}
        </div>
      )}

      {/* Chart */}
      <div className="perfChartContainer">
        {loading ? (
          <div className="perfChartLoading">Loading...</div>
        ) : chartData.length === 0 ? (
          <div className="perfChartEmpty">Not enough price history for this range</div>
        ) : (
          <ResponsiveContainer width="100%" height={220}>
            <LineChart data={chartData} margin={{ top: 8, right: 8, bottom: 0, left: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.04)" />
              <XAxis
                dataKey="date"
                tick={{ fontSize: 11, fill: "#6b7280" }}
                tickFormatter={(v: string) => {
                  const d = new Date(v);
                  return `${d.getMonth() + 1}/${d.getDate()}`;
                }}
                axisLine={false}
                tickLine={false}
                minTickGap={40}
              />
              <YAxis
                tick={{ fontSize: 11, fill: "#6b7280" }}
                tickFormatter={chartMode === "value"
                  ? (v: number) => `$${(v / 1000).toFixed(0)}k`
                  : (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`
                }
                axisLine={false}
                tickLine={false}
                width={55}
                domain={["auto", "auto"]}
              />
              <Tooltip
                contentStyle={{
                  background: "#111214",
                  border: "1px solid rgba(255,255,255,0.1)",
                  borderRadius: 8,
                  fontSize: 12,
                }}
                labelFormatter={(v: string) => new Date(v).toLocaleDateString()}
                formatter={(v: number, name: string) => [
                  chartMode === "value"
                    ? `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`
                    : `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`,
                  name === "portfolio" ? "Portfolio" : "S&P 500",
                ]}
              />
              <Line
                type="monotone"
                dataKey="portfolio"
                stroke="#3388CC"
                strokeWidth={2}
                dot={false}
                name="portfolio"
              />
              {hasSpy && (
                <Line
                  type="monotone"
                  dataKey="spy"
                  stroke="#6b7280"
                  strokeWidth={1}
                  strokeDasharray="4 4"
                  dot={false}
                  name="spy"
                />
              )}
              <Legend
                formatter={(value: string) => value === "portfolio" ? "Portfolio" : "S&P 500"}
                wrapperStyle={{ fontSize: 11, color: "#6b7280" }}
              />
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>
    </section>
  );
}
