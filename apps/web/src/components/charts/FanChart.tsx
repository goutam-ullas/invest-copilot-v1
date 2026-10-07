"use client";

import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine, Line,
} from "recharts";
import { CHART_COLORS, getTooltipStyle, CHART_HEIGHTS, CHART_MARGIN } from "./theme";
import { useFormat } from "@/lib/useFormat";

type FanPoint = {
  day: number;
  p5: number;
  p25: number;
  median: number;
  p75: number;
  p95: number;
};

type Props = {
  data: FanPoint[];
  currentValue?: number;
  height?: number;
};

export function FanChart({ data, currentValue, height = CHART_HEIGHTS.full }: Props) {
  const { fmtC, fmtCC } = useFormat();
  if (!data.length) return null;

  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data} margin={{ ...CHART_MARGIN, left: 20 }}>
        <defs>
          <linearGradient id="fanOuter" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={CHART_COLORS.accent} stopOpacity={0.06} />
            <stop offset="100%" stopColor={CHART_COLORS.accent} stopOpacity={0.02} />
          </linearGradient>
          <linearGradient id="fanInner" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={CHART_COLORS.accent} stopOpacity={0.18} />
            <stop offset="100%" stopColor={CHART_COLORS.accent} stopOpacity={0.08} />
          </linearGradient>
        </defs>
        <XAxis
          dataKey="day"
          tick={{ fontSize: 11, fill: CHART_COLORS.axis }}
          axisLine={{ stroke: CHART_COLORS.grid }}
          tickLine={false}
          tickFormatter={(d: number) => d === 0 ? "Today" : `${d}d`}
        />
        <YAxis
          tick={{ fontSize: 11, fill: CHART_COLORS.axis }}
          axisLine={false}
          tickLine={false}
          // Phase 7.48 (C1) — compact billions/millions for portfolio-scale
          // Monte Carlo fan charts (was $K-only, broke for >$1M portfolios).
          tickFormatter={(v: number) => fmtCC(v)}
          width={64}
        />
        <Tooltip
          {...getTooltipStyle()}
          formatter={(value: number, name: string) => {
            const label = name === "p5" ? "5th %ile" : name === "p25" ? "25th %ile"
              : name === "median" ? "Median" : name === "p75" ? "75th %ile" : "95th %ile";
            return [fmtC(value, undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 }), label];
          }}
          labelFormatter={(d: number) => d === 0 ? "Today" : `Day ${d}`}
        />

        {/* P5-P95 outer band */}
        <Area type="monotone" dataKey="p95" stroke="none" fill="url(#fanOuter)" stackId="outer-top" />
        <Area type="monotone" dataKey="p5" stroke="none" fill="transparent" stackId="outer-bottom" />

        {/* P25-P75 inner band */}
        <Area type="monotone" dataKey="p75" stroke="none" fill="url(#fanInner)" />
        <Area type="monotone" dataKey="p25" stroke="none" fill={CHART_COLORS.bg} />

        {/* Median line */}
        <Line type="monotone" dataKey="median" stroke={CHART_COLORS.accent} strokeWidth={2} dot={false} />

        {/* Current value reference */}
        {currentValue && (
          <ReferenceLine y={currentValue} stroke={CHART_COLORS.muted} strokeDasharray="4 4" label={{
            value: "Current", position: "right", fill: CHART_COLORS.muted, fontSize: 10,
          }} />
        )}
      </AreaChart>
    </ResponsiveContainer>
  );
}
