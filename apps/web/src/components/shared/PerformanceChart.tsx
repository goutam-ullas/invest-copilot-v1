"use client";

import { useEffect, useState, useMemo } from "react";
import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, Line,
} from "recharts";
import { portfolioPerformance } from "@/lib/client";

const WINDOWS = [
  { key: "month", label: "1M" },
  { key: "3m", label: "3M" },
  { key: "6m", label: "6M" },
  { key: "ytd", label: "YTD" },
  { key: "year", label: "1Y" },
  { key: "all", label: "All" },
];

type Props = {
  accountId?: string;
  region?: string;
};

export function PerformanceChart({ accountId, region }: Props) {
  const [window, setWindow] = useState("year");
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    portfolioPerformance(window, accountId, region, ["SPY"])
      .then((r) => {
        if (!cancelled) setData(r);
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [window, accountId, region]);

  const chartData = useMemo(() => {
    if (!data?.dates?.length || !data?.portfolio_nav?.length) return [];
    const spyReturns = data.benchmarks?.SPY || data.benchmarks?.spy || [];
    return data.dates.map((d: string, i: number) => ({
      date: d,
      portfolio: data.portfolio_nav[i],
      spy: spyReturns[i] != null
        ? (data.portfolio_nav[0] || 100) * (1 + spyReturns[i])
        : undefined,
    }));
  }, [data]);

  const metrics = data?.metrics || {};
  const fmt = (v: number | null | undefined, pct = false, decimals = 2) => {
    if (v == null) return "—";
    return pct ? `${(v * 100).toFixed(decimals)}%` : v.toFixed(decimals);
  };

  return (
    <div className="perfChart">
      {/* Window selector */}
      <div className="perfWindowBar">
        {WINDOWS.map((w) => (
          <button
            key={w.key}
            className={`perfWindowBtn ${window === w.key ? "perfWindowBtnActive" : ""}`}
            onClick={() => setWindow(w.key)}
          >
            {w.label}
          </button>
        ))}
      </div>

      {/* Chart */}
      <div className="perfChartArea">
        {loading ? (
          <div className="perfChartLoading">Loading chart...</div>
        ) : chartData.length === 0 ? (
          <div className="perfChartEmpty">No performance data available for this period.</div>
        ) : (
          <ResponsiveContainer width="100%" height={280}>
            <AreaChart data={chartData} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="perfGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#3388CC" stopOpacity={0.3} />
                  <stop offset="95%" stopColor="#3388CC" stopOpacity={0} />
                </linearGradient>
              </defs>
              <XAxis
                dataKey="date"
                tick={{ fill: "#6b7280", fontSize: 11 }}
                tickLine={false}
                axisLine={false}
                tickFormatter={(d: string) => {
                  const dt = new Date(d);
                  return window === "month"
                    ? `${dt.getMonth() + 1}/${dt.getDate()}`
                    : `${dt.toLocaleString("default", { month: "short" })} ${dt.getFullYear().toString().slice(2)}`;
                }}
                interval="preserveStartEnd"
                minTickGap={50}
              />
              <YAxis
                tick={{ fill: "#6b7280", fontSize: 11 }}
                tickLine={false}
                axisLine={false}
                tickFormatter={(v: number) => v >= 1000 ? `$${(v / 1000).toFixed(0)}K` : `$${v.toFixed(0)}`}
                width={55}
                domain={["auto", "auto"]}
              />
              <Tooltip
                contentStyle={{
                  background: "#1a1b1e",
                  border: "1px solid rgba(255,255,255,0.1)",
                  borderRadius: 8,
                  fontSize: 12,
                  color: "#e8eaed",
                }}
                labelFormatter={(d: string) => new Date(d).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" })}
                formatter={(value: number, name: string) => [
                  `$${Math.round(value).toLocaleString("en-US")}`,
                  name === "portfolio" ? "Portfolio" : "S&P 500",
                ]}
              />
              <Area
                type="monotone"
                dataKey="portfolio"
                stroke="#3388CC"
                strokeWidth={2}
                fillOpacity={1}
                fill="url(#perfGradient)"
                dot={false}
                isAnimationActive={false}
              />
              {chartData.some((d: any) => d.spy != null) && (
                <Line
                  type="monotone"
                  dataKey="spy"
                  stroke="#6b7280"
                  strokeWidth={1.5}
                  strokeDasharray="5 5"
                  dot={false}
                  isAnimationActive={false}
                />
              )}
            </AreaChart>
          </ResponsiveContainer>
        )}
      </div>

      {/* Key metrics row */}
      {metrics && Object.keys(metrics).length > 0 && (
        <div className="perfMetrics">
          <div className="perfMetricItem">
            <span className="perfMetricLabel">Total Return</span>
            <span className={`perfMetricValue ${(metrics.total_return || 0) >= 0 ? "positive" : "negative"}`}>
              {fmt(metrics.total_return, true, 1)}
            </span>
          </div>
          <div className="perfMetricItem">
            <span className="perfMetricLabel">Sharpe</span>
            <span className="perfMetricValue">{fmt(metrics.sharpe_ratio)}</span>
          </div>
          <div className="perfMetricItem">
            <span className="perfMetricLabel">Max Drawdown</span>
            <span className="perfMetricValue negative">{fmt(metrics.max_drawdown, true, 1)}</span>
          </div>
          <div className="perfMetricItem">
            <span className="perfMetricLabel">Volatility</span>
            <span className="perfMetricValue">{fmt(metrics.volatility, true, 1)}</span>
          </div>
          <div className="perfMetricItem">
            <span className="perfMetricLabel">Beta</span>
            <span className="perfMetricValue">{fmt(metrics.beta)}</span>
          </div>
          {metrics.alpha != null && (
            <div className="perfMetricItem">
              <span className="perfMetricLabel">Alpha</span>
              <span className={`perfMetricValue ${(metrics.alpha || 0) >= 0 ? "positive" : "negative"}`}>
                {fmt(metrics.alpha, true, 1)}
              </span>
            </div>
          )}
        </div>
      )}

      {/* Legend */}
      <div className="perfLegend">
        <span className="perfLegendItem"><span className="perfLegendLine perfLegendSolid" /> Portfolio</span>
        <span className="perfLegendItem"><span className="perfLegendLine perfLegendDashed" /> S&P 500</span>
      </div>
    </div>
  );
}
