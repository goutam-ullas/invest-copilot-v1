"use client";

import { useState, useEffect, useCallback } from "react";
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

export function PerformanceChart() {
  const [window, setWindow] = useState<WindowKey>("ytd");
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

  // Build chart data from response
  const chartData = (() => {
    if (!data?.dates || !data?.portfolio_nav) return [];
    const dates: string[] = data.dates;
    const nav: number[] = data.portfolio_nav;
    const bench = data.benchmarks?.SPY || data.benchmarks?.spy || [];
    return dates.map((d: string, i: number) => ({
      date: d,
      portfolio: nav[i],
      spy: bench[i] || null,
    }));
  })();

  const metrics = data?.metrics || {};
  const totalReturn = data?.portfolio_return_series;
  const lastReturn = Array.isArray(totalReturn) && totalReturn.length > 0
    ? totalReturn[totalReturn.length - 1]
    : null;

  return (
    <section className="perfChartSection">
      {/* Window selector pills */}
      <div className="perfChartHeader">
        <h3 className="perfChartTitle">Performance</h3>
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
                tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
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
                  `$${v.toLocaleString(undefined, { maximumFractionDigits: 0 })}`,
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
              {chartData[0]?.spy != null && (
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

      {/* Key metrics row */}
      {!loading && (lastReturn != null || metrics.sharpe_ratio != null) && (
        <div className="perfChartMetrics">
          {lastReturn != null && (
            <div className="perfChartMetric">
              <span className="perfChartMetricLabel" title="Total return over the selected period">Return</span>
              <span className={`perfChartMetricValue ${lastReturn >= 0 ? "positive" : "negative"}`}>
                {lastReturn >= 0 ? "+" : ""}{(lastReturn * 100).toFixed(1)}%
              </span>
            </div>
          )}
          {metrics.mwr != null && (
            <div className="perfChartMetric">
              <span className="perfChartMetricLabel" title="Money-weighted return accounts for the timing and size of your deposits/withdrawals">MWR</span>
              <span className={`perfChartMetricValue ${metrics.mwr >= 0 ? "positive" : "negative"}`}>
                {metrics.mwr >= 0 ? "+" : ""}{(metrics.mwr * 100).toFixed(1)}%
              </span>
            </div>
          )}
          {metrics.twr != null && (
            <div className="perfChartMetric">
              <span className="perfChartMetricLabel" title="Time-weighted return removes the effect of cash flows — measures pure investment performance">TWR</span>
              <span className={`perfChartMetricValue ${metrics.twr >= 0 ? "positive" : "negative"}`}>
                {metrics.twr >= 0 ? "+" : ""}{(metrics.twr * 100).toFixed(1)}%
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
              <span className="perfChartMetricLabel" title="Largest peak-to-trough decline. Measures worst-case loss">Max Drawdown</span>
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
      {/* MWR/TWR note when not available */}
      {!loading && metrics.mwr == null && metrics.twr == null && lastReturn != null && (
        <div className="perfChartMwrNote">MWR / TWR coming soon</div>
      )}
    </section>
  );
}
