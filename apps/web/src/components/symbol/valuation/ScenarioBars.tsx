"use client";

/**
 * ScenarioBars — bull/base/bear scenario price bars with current-price
 * and expected-price (probability-weighted) reference lines.
 */

import React from "react";
import {
  BarChart,
  Bar,
  Cell,
  XAxis,
  YAxis,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
} from "recharts";
import { DataGapBand } from "./DataGapBand";
import { useIsMobile } from "@/lib/useIsMobile";
import { getChartSize, getChartMargin, getYAxisWidth } from "@/components/charts/theme";

export type ScenarioBarsProps = {
  bullPrice?: number | null;
  basePrice?: number | null;
  bearPrice?: number | null;
  bullProb?: number | null;
  baseProb?: number | null;
  bearProb?: number | null;
  currentPrice?: number | null;
  expectedPrice?: number | null;
  bullTrigger?: string | null;
  baseTrigger?: string | null;
  bearTrigger?: string | null;
  onBarClick?: (scenario: "bear" | "base" | "bull") => void;
};

export function ScenarioBars(props: ScenarioBarsProps) {
  const isMobile = useIsMobile();
  const { height: chartHeight } = getChartSize("compact", isMobile);
  const yAxisWidth = getYAxisWidth("money", isMobile);
  const rows = [
    {
      name: "Bull",
      price: props.bullPrice ?? null,
      prob: props.bullProb ?? null,
      trigger: props.bullTrigger,
      color: "var(--tone-good, #4ade80)",
    },
    {
      name: "Base",
      price: props.basePrice ?? null,
      prob: props.baseProb ?? null,
      trigger: props.baseTrigger,
      color: "var(--accent, #1A8FD4)",
    },
    {
      name: "Bear",
      price: props.bearPrice ?? null,
      prob: props.bearProb ?? null,
      trigger: props.bearTrigger,
      color: "var(--tone-bad, #f87171)",
    },
  ].filter((r) => typeof r.price === "number") as Array<{
    name: string;
    price: number;
    prob: number | null;
    trigger: string | null | undefined;
    color: string;
  }>;

  if (rows.length === 0) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader
          title="Probability-weighted outcomes"
          hint="Bull/base/bear prices weighted by scenario odds"
        />
        <DataGapBand
          title="Probability-weighted outcomes"
          explains="Bar heights show bull/base/bear price targets scaled by the scenario probability Dawo assigned to each. The red dashed line marks the probability-weighted expected price — a single anchor for the entire scenario distribution."
          gap="Requires at least one bull/base/bear scenario with a price. Scenario analysis above carries the detail when this block is empty."
        />
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader
        title="Probability-weighted outcomes"
        hint="Bull/base/bear prices weighted by scenario odds"
      />
      <div style={{ width: "100%", height: chartHeight }}>
        <ResponsiveContainer>
          <BarChart
            data={rows}
            margin={{ top: isMobile ? 14 : 18, right: isMobile ? 8 : 16, bottom: 6, left: isMobile ? 0 : 8 }}
            barCategoryGap="22%"
          >
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.2)" horizontal vertical={false} />
            <XAxis
              dataKey="name"
              tick={{ fontSize: isMobile ? 10 : 11, fill: "#9ca3af" }}
              axisLine={false}
              tickLine={false}
              padding={{ left: isMobile ? 10 : 18, right: isMobile ? 10 : 18 }}
            />
            <YAxis
              tick={{ fontSize: isMobile ? 9 : 10, fill: "#9ca3af" }}
              tickLine={false}
              axisLine={false}
              width={yAxisWidth}
              tickFormatter={(v: number) => `$${Math.round(v)}`}
            />
            <Tooltip
              // Phase 7.7l — Recharts paints a translucent white rect
              // behind the hovered bar by default. On a dark theme it
              // read as a stark grey "ghost" bar obscuring the colored
              // scenario bar. Replace with a faint white tint that
              // matches the rest of the app's hover idiom.
              cursor={{ fill: "rgba(148,163,184,0.1)" }}
              contentStyle={{
                background: "var(--card2, #1a1c20)",
                border: "1px solid var(--border, rgba(255,255,255,0.1))",
                borderRadius: 8,
                fontSize: "0.72rem",
              }}
              labelStyle={{ color: "var(--muted)" }}
              formatter={(v: any) => [`$${Number(v).toFixed(2)}`, "Price"]}
            />
            <Bar
              dataKey="price"
              radius={[6, 6, 0, 0]}
              maxBarSize={64}
              cursor={props.onBarClick ? "pointer" : undefined}
              onClick={(_data: any, index: number) => {
                if (props.onBarClick && rows[index]) {
                  props.onBarClick(rows[index].name.toLowerCase() as "bear" | "base" | "bull");
                }
              }}
            >
              {rows.map((r, i) => (
                <Cell
                  key={i}
                  fill={r.color}
                  fillOpacity={r.prob !== null ? Math.max(0.4, Math.min(1.0, r.prob * 1.8)) : 0.7}
                />
              ))}
            </Bar>
            {typeof props.currentPrice === "number" && (
              <ReferenceLine
                y={props.currentPrice}
                stroke="var(--text, #e8eaed)"
                strokeDasharray="4 4"
                strokeWidth={1.2}
                label={{
                  value: `Now $${props.currentPrice.toFixed(0)}`,
                  position: "insideTopRight",
                  fill: "var(--text)",
                  fontSize: 10,
                }}
              />
            )}
            {typeof props.expectedPrice === "number" && (
              <ReferenceLine
                y={props.expectedPrice}
                stroke="var(--accent, #1A8FD4)"
                strokeWidth={1.6}
                label={{
                  value: `Blended $${props.expectedPrice.toFixed(0)}`,
                  position: "insideBottomRight",
                  fill: "var(--accent, #1A8FD4)",
                  fontSize: 10,
                }}
              />
            )}
          </BarChart>
        </ResponsiveContainer>
      </div>
      {/* Trigger captions */}
      {rows.some((r) => r.trigger) && (
        <div style={{ display: "grid", gridTemplateColumns: `repeat(${rows.length}, minmax(0, 1fr))`, gap: 8, fontSize: "0.66rem", color: "var(--muted)" }}>
          {rows.map((r) => (
            <div key={r.name} style={{ lineHeight: 1.4, minWidth: 0, overflowWrap: "anywhere" }}>
              <span style={{ color: r.color, fontWeight: 700 }}>{r.name}</span>
              {r.prob !== null ? <span> · <span className="rd-num">{(r.prob * 100).toFixed(0)}%</span></span> : null}
              {r.trigger ? <div>{r.trigger}</div> : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function SectionHeader({
  title,
  hint,
  caption,
}: {
  title: string;
  hint?: string;
  /** 2026-05-16 (Phase J) — 1-line data-derived interpretation of the
   *  chart below. Appears in muted body text on its own row beneath
   *  the title chip. Empty string / undefined renders nothing —
   *  backward-compatible with all existing SectionHeader callers. */
  caption?: string;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          gap: 8,
          flexWrap: "wrap",
          // Phase U follow-up — title must stay on one line. Without nowrap
          // a flex sibling (the hint span) can compete for width and force
          // an uppercase title like "CAPITAL ALLOCATION" to break across
          // two lines, which misaligns adjacent cards in a 2-col grid.
        }}
      >
        <span
          className="rd-sechead rd-display"
          style={{
            fontSize: "0.68rem",
            fontWeight: 700,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            color: "var(--muted)",
            whiteSpace: "nowrap",
          }}
        >
          {title}
        </span>
        {hint && (
          <span
            style={{
              fontSize: "0.66rem",
              color: "var(--muted)",
              opacity: 0.7,
            }}
          >
            · {hint}
          </span>
        )}
      </div>
      {caption && (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--muted)",
            lineHeight: 1.4,
            fontWeight: 400,
          }}
        >
          {caption}
        </div>
      )}
    </div>
  );
}

export function EmptyState({ label }: { label: string }) {
  return (
    <div
      style={{
        padding: "24px",
        textAlign: "center",
        fontSize: "0.78rem",
        color: "var(--muted)",
        border: "1px dashed var(--border, rgba(255,255,255,0.1))",
        borderRadius: 8,
      }}
    >
      {label}
    </div>
  );
}
