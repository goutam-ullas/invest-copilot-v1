"use client";

import { useState, useEffect } from "react";
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell, ReferenceLine,
} from "recharts";
import { CHART_COLORS, getTooltipStyle, CHART_HEIGHTS, CHART_MARGIN } from "./theme";

type ScenarioData = {
  name: string;
  portfolio: number;   // negative percentage, e.g. -42
  benchmark: number;   // negative percentage, e.g. -30
};

type Props = {
  data: ScenarioData[];
  height?: number;
};

function useIsMobile(breakpoint = 640) {
  const [mobile, setMobile] = useState(false);
  useEffect(() => {
    const check = () => setMobile(window.innerWidth < breakpoint);
    check();
    window.addEventListener("resize", check);
    return () => window.removeEventListener("resize", check);
  }, [breakpoint]);
  return mobile;
}

export function ScenarioWaterfall({ data, height = CHART_HEIGHTS.medium }: Props) {
  if (!data.length) return null;
  const isMobile = useIsMobile();

  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout="vertical" margin={{ ...CHART_MARGIN, left: isMobile ? 4 : 90 }}>
        <XAxis
          type="number"
          // Phase 7.47-followup — pin the right edge to 0 (no-loss baseline)
          // and round the left edge to a nice 5% below the worst data point.
          // The previous `["dataMin", 0]` form let recharts auto-tighten the
          // domain to the data range when no values reached 0, which made
          // bars look like "drawdown beyond -15%" instead of total drawdown
          // from zero. With this fix the axis always shows the full
          // [worst-loss, 0] band so a flat -15% bar still reads as a 15%
          // drawdown, not as zero-length at the right edge.
          domain={[
            (dataMin: number) => Math.floor(Math.min(dataMin, -5) / 5) * 5,
            0,
          ]}
          allowDataOverflow={false}
          tick={{ fontSize: isMobile ? 10 : 11, fill: CHART_COLORS.axis }}
          axisLine={{ stroke: CHART_COLORS.grid }}
          tickLine={false}
          tickFormatter={(v: number) => `${v}%`}
        />
        <YAxis
          type="category"
          dataKey="name"
          tick={{ fontSize: isMobile ? 10 : 12, fill: CHART_COLORS.axis }}
          axisLine={false}
          tickLine={false}
          width={isMobile ? 70 : 85}
        />
        <Tooltip
          {...getTooltipStyle()}
          formatter={(value: number, name: string) => [`${value.toFixed(1)}%`, name === "portfolio" ? "Your Portfolio" : "S&P 500"]}
          cursor={{ fill: CHART_COLORS.cursor }}
        />
        <ReferenceLine x={0} stroke={CHART_COLORS.grid} />
        <Bar dataKey="benchmark" name="benchmark" radius={[4, 4, 4, 4]} barSize={isMobile ? 8 : 10}>
          {data.map((_, i) => (
            <Cell key={i} fill={CHART_COLORS.mutedBar} />
          ))}
        </Bar>
        <Bar dataKey="portfolio" name="portfolio" radius={[4, 4, 4, 4]} barSize={isMobile ? 10 : 14}>
          {data.map((entry, i) => (
            <Cell key={i} fill={entry.portfolio < -35 ? "#dc2626" : CHART_COLORS.negative} />
          ))}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}
