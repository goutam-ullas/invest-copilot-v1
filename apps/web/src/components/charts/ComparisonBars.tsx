"use client";

import { useState, useEffect } from "react";
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Legend,
} from "recharts";
import { CHART_COLORS, getTooltipStyle, CHART_HEIGHTS, CHART_MARGIN } from "./theme";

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

type ComparisonEntry = {
  metric: string;
  before: number;
  after: number;
  unit?: string;
};

type Props = {
  data: ComparisonEntry[];
  height?: number;
};

export function ComparisonBars({ data, height = CHART_HEIGHTS.compact }: Props) {
  const isMobile = useIsMobile();
  if (!data.length) return null;

  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} layout="vertical" margin={{ ...CHART_MARGIN, left: isMobile ? 4 : 80 }}>
        <XAxis
          type="number"
          tick={{ fontSize: isMobile ? 10 : 11, fill: CHART_COLORS.axis }}
          axisLine={{ stroke: CHART_COLORS.grid }}
          tickLine={false}
        />
        <YAxis
          type="category"
          dataKey="metric"
          tick={{ fontSize: isMobile ? 10 : 12, fill: CHART_COLORS.axis }}
          axisLine={false}
          tickLine={false}
          width={isMobile ? 60 : 75}
        />
        <Tooltip
          {...getTooltipStyle()}
          formatter={(value: number, name: string) => [
            value.toLocaleString(undefined, { maximumFractionDigits: 1 }),
            name === "before" ? "Before" : "After",
          ]}
          cursor={{ fill: CHART_COLORS.cursor }}
        />
        <Legend
          verticalAlign="top"
          height={24}
          formatter={(v: string) => <span style={{ color: CHART_COLORS.axis, fontSize: 11 }}>{v === "before" ? "Before" : "After"}</span>}
        />
        <Bar dataKey="before" name="before" fill={CHART_COLORS.mutedBar} radius={[4, 4, 4, 4]} barSize={12}>
        </Bar>
        <Bar dataKey="after" name="after" fill={CHART_COLORS.accent} radius={[4, 4, 4, 4]} barSize={14} />
      </BarChart>
    </ResponsiveContainer>
  );
}
