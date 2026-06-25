"use client";

/**
 * IndicatorTile — one tile in the Macro panel grid.
 *
 * Shows the indicator label, current value, 90d sparkline, and 90d
 * % change with a direction arrow. Tap/click opens the detail
 * drawer with the full 5y history.
 */

import React from "react";
import { LineChart, Line, ResponsiveContainer, YAxis } from "recharts";
import type { MacroIndicator } from "@/lib/types";
import { Jargon } from "@/components/shared/Jargon";
import { glossaryTermForIndicator } from "@/lib/macroGlossaryMap";
import { getChartColors } from "@/components/charts/theme";
import { isRedesignOn } from "@/lib/useRedesign";

type Props = {
  indicator: MacroIndicator;
  onClick?: (indicator: string) => void;
};

function changeColor(direction: string | null | undefined, isInverted = false): string {
  if (!direction) return "var(--muted)";
  // For inverted indicators (where higher = worse, e.g. recession_prob)
  // we'd flip semantics; left as a hook for the future. Today: rising
  // = amber (caution), falling = green, stable = muted.
  if (direction === "rising") return isInverted ? "#f87171" : "#fbbf24";
  if (direction === "falling") return "#4ade80";
  return "var(--muted)";
}

function changeArrow(direction: string | null | undefined): string {
  if (direction === "rising") return "↑";
  if (direction === "falling") return "↓";
  return "→";
}

export function IndicatorTile({ indicator, onClick }: Props) {
  const trend = indicator.trend_90d;
  const sparkData = (indicator.sparkline || []).filter((p) => typeof p.value === "number");
  const isInverted =
    indicator.indicator === "recproba" ||
    indicator.indicator === "unrate" ||
    indicator.indicator === "icsa_4wma" ||
    indicator.indicator === "vixcls" ||
    indicator.indicator === "gpr_index";
  const cColor = changeColor(trend?.direction, isInverted);
  const glossaryTerm = glossaryTermForIndicator(indicator.indicator);

  // Sparkline stroke for the SVG <Line>. Recharts SVG attrs can't resolve
  // var(), so under the redesign flag we map the direction to a house-style
  // tone; flag-OFF returns the exact original literal `changeColor()` produced.
  const rd = isRedesignOn();
  const sparkStroke = (() => {
    if (!rd) return cColor;
    const tones = getChartColors();
    const dir = trend?.direction;
    if (dir === "rising") return isInverted ? tones.negative : tones.warning;
    if (dir === "falling") return tones.positive;
    return tones.muted;
  })();

  return (
    <div
      role={onClick ? "button" : undefined}
      tabIndex={onClick ? 0 : undefined}
      onClick={() => onClick?.(indicator.indicator)}
      onKeyDown={(e) => {
        if (onClick && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          onClick(indicator.indicator);
        }
      }}
      title={indicator.description}
      style={{
        background: "var(--card2, rgba(255,255,255,0.02))",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
        padding: "12px 14px",
        minHeight: 84,
        display: "flex",
        flexDirection: "column",
        gap: 6,
        cursor: onClick ? "pointer" : "default",
        textAlign: "left",
        fontFamily: "inherit",
        color: "var(--text)",
        transition: "border-color 0.15s ease, outline 0.1s ease",
        outlineOffset: 2,
      }}
      onMouseEnter={(e) => {
        if (onClick) e.currentTarget.style.borderColor = "var(--accent, #1A8FD4)";
      }}
      onMouseLeave={(e) => {
        e.currentTarget.style.borderColor = "var(--border, rgba(255,255,255,0.08))";
      }}
      onFocus={(e) => { if (onClick) e.currentTarget.style.outline = "2px solid var(--accent, #1A8FD4)"; }}
      onBlur={(e) => { e.currentTarget.style.outline = "none"; }}
    >
      <div
        className="rd-sechead"
        style={{
          fontSize: "0.62rem",
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.05em",
          fontWeight: 600,
          display: "flex",
          alignItems: "center",
          gap: 4,
          minWidth: 0,
        }}
      >
        <span
          style={{
            whiteSpace: "nowrap",
            overflow: "hidden",
            textOverflow: "ellipsis",
            minWidth: 0,
          }}
        >
          {indicator.label}
        </span>
        {glossaryTerm && (
          <span onClick={(e) => e.stopPropagation()} style={{ flexShrink: 0 }}>
            <Jargon term={glossaryTerm} iconOnly />
          </span>
        )}
      </div>
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          justifyContent: "space-between",
          gap: 4,
        }}
      >
        <span
          className="rd-num"
          style={{
            fontSize: "1.05rem",
            fontWeight: 700,
            fontVariantNumeric: "tabular-nums",
            color: "var(--text)",
          }}
        >
          {indicator.value_fmt}
        </span>
        {trend?.direction && trend.change_pct != null && (
          <span
            className="rd-num"
            style={{
              fontSize: "0.7rem",
              fontWeight: 600,
              color: cColor,
              whiteSpace: "nowrap",
            }}
          >
            {changeArrow(trend.direction)}{" "}
            {trend.change_pct >= 0 ? "+" : ""}
            {trend.change_pct.toFixed(1)}%
          </span>
        )}
      </div>
      {sparkData.length >= 2 && (
        <div style={{ width: "100%", height: 24, marginTop: 2 }}>
          <ResponsiveContainer>
            <LineChart data={sparkData}>
              <YAxis hide domain={["dataMin", "dataMax"]} />
              <Line
                type="monotone"
                dataKey="value"
                stroke={sparkStroke}
                strokeWidth={1.4}
                dot={false}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
