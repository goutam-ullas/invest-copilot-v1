"use client";

import { Treemap, ResponsiveContainer, Tooltip } from "recharts";
import { SECTOR_COLORS, CHART_COLORS, getTooltipStyle } from "./theme";

type HoldingEntry = {
  name: string;
  size: number;   // weight percentage
  sector?: string;
  value?: number;  // dollar value
};

type Props = {
  data: HoldingEntry[];
  height?: number;
};

function TreemapContent({ x, y, width, height, name, size }: any) {
  if (width < 40 || height < 24) return null;
  const fs = width < 50 ? 9 : width < 80 ? 10 : 12;
  const showPct = height > 32 && width > 50;
  // Truncate name if too long for cell
  const maxChars = Math.floor(width / (fs * 0.6));
  const displayName = name?.length > maxChars ? name.slice(0, maxChars) : name;
  return (
    <g>
      <text
        x={x + width / 2}
        y={y + height / 2 - (showPct ? 5 : 0)}
        fill={CHART_COLORS.axis}
        fontSize={fs}
        fontWeight={600}
        textAnchor="middle"
        dominantBaseline="middle"
      >
        {displayName}
      </text>
      {showPct && (
        <text
          x={x + width / 2}
          y={y + height / 2 + fs}
          fill={CHART_COLORS.muted}
          fontSize={fs - 1}
          textAnchor="middle"
          dominantBaseline="middle"
        >
          {size?.toFixed(1)}%
        </text>
      )}
    </g>
  );
}

export function ConcentrationTreemap({ data, height = 200 }: Props) {
  if (!data.length) return null;

  const treeData = data
    .filter((d) => d.size > 1.5)
    .map((d) => ({
      name: d.name,
      size: d.size,
      sector: d.sector || "Unknown",
      fill: SECTOR_COLORS[d.sector || "Unknown"] || "#4b5563",
    }));

  return (
    <ResponsiveContainer width="100%" height={height}>
      <Treemap
        data={treeData}
        dataKey="size"
        aspectRatio={4 / 3}
        stroke={CHART_COLORS.bg}
        content={<TreemapContent />}
      >
        <Tooltip
          {...getTooltipStyle()}
          formatter={(value: number, name: string, props: any) => [
            `${value.toFixed(1)}% · ${props.payload?.sector || ""}`,
            props.payload?.name || "",
          ]}
        />
      </Treemap>
    </ResponsiveContainer>
  );
}
