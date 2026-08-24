"use client";

/**
 * The frontier, drawn.
 *
 * Three decisions shape these, and each is a refusal of the obvious thing.
 *
 * **The two evidence layers never share a pair of axes.** They are measured
 * over different periods, on different instruments, in different terms —
 * modern nominal returns on real sleeve instruments with real trading cost,
 * against real returns on a three-asset proxy over 150 years and sixteen
 * countries. Overlaying them on one plot would assert a comparability that
 * does not exist, so they are two panels with their own scales, side by side,
 * where the eye can compare shapes without the chart claiming the numbers are
 * the same kind of thing.
 *
 * **A custom mix appears only on the panel that can measure it.** It has
 * century figures, because the six sleeves collapse exactly onto the proxy.
 * It has no modern figures, because nobody ran it. So it plots on one panel
 * and is absent from the other, which is the honest picture.
 *
 * **The episode grid is diverging, not sequential.** These are gains and
 * losses either side of zero; a single-hue ramp would make a small loss and a
 * large gain look like neighbours.
 *
 * Palette validated with the dataviz checker in both themes: #1A8FD4 modern,
 * #c2410c century, #16a34a your mix — all six checks pass against both
 * surfaces, worst adjacent CVD ΔE 16.0.
 */

import React from "react";
import {
  CartesianGrid,
  Cell,
  ComposedChart,
  Bar,
  Line,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { getAxisStyle, getGridColors, getTooltipStyle } from "@/components/charts/theme";
import { TYPE, SPACE } from "@/components/ds/tokens";
import { Card } from "./shared";

export const LAYER_COLOUR = {
  modern: "#1A8FD4",
  deep: "#c2410c",
  custom: "#16a34a",
} as const;

type ScatterPoint = {
  point: string;
  volatility: number;
  annualised_return: number;
  max_drawdown: number | null;
  equity_share: number;
};

function pctTick(v: number) {
  return `${(v * 100).toFixed(0)}%`;
}

/** One panel of the frontier. Single series, so no legend — the title names it. */
function FrontierPanel({
  title,
  subtitle,
  data,
  colour,
  custom,
  height = 240,
}: {
  title: string;
  subtitle: string;
  data: ScatterPoint[];
  colour: string;
  custom?: { label: string; volatility: number; annualised_return: number } | null;
  height?: number;
}) {
  const grid = getGridColors();
  const axis = getAxisStyle();
  const tooltip = getTooltipStyle();
  if (!data.length) return null;

  const xs = data.map((d) => d.volatility).concat(custom ? [custom.volatility] : []);
  const ys = data.map((d) => d.annualised_return).concat(custom ? [custom.annualised_return] : []);
  const pad = 0.012;

  return (
    <div style={{ display: "grid", gap: SPACE.sm }}>
      <div style={{ display: "grid", gap: 2 }}>
        <div style={TYPE.cardTitle}>{title}</div>
        <div style={TYPE.caption}>{subtitle}</div>
      </div>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 14, right: 22, bottom: 26, left: 6 }}>
            <CartesianGrid stroke={grid.grid} strokeDasharray="2 4" />
            <XAxis
              type="number"
              dataKey="volatility"
              domain={[Math.min(...xs) - pad, Math.max(...xs) + pad]}
              tickFormatter={pctTick}
              tick={axis as any}
              tickLine={false}
              axisLine={{ stroke: grid.gridStrong }}
              label={{ value: "Year-to-year swing", position: "insideBottom", offset: -14, style: axis as any }}
            />
            <YAxis
              type="number"
              dataKey="annualised_return"
              domain={[Math.min(...ys) - pad, Math.max(...ys) + pad]}
              tickFormatter={pctTick}
              tick={axis as any}
              tickLine={false}
              axisLine={false}
              width={44}
              label={{ value: "Per year", angle: -90, position: "insideLeft", style: axis as any }}
            />
            <ZAxis range={[70, 70]} />
            <Tooltip
              cursor={{ stroke: grid.cursor, strokeWidth: 1 }}
              contentStyle={tooltip as any}
              formatter={(value: any, name: any) => [
                typeof value === "number" ? `${(value * 100).toFixed(2)}%` : value,
                name === "annualised_return" ? "Per year" : "Swing",
              ]}
              labelFormatter={(_, payload: any) => payload?.[0]?.payload?.point ?? ""}
            />
            {/* The frontier itself: a 2px line through the measured points. */}
            <Line
              type="monotone"
              dataKey="annualised_return"
              stroke={colour}
              strokeWidth={2}
              dot={{ r: 5, fill: colour, stroke: "var(--card)", strokeWidth: 2 }}
              activeDot={{ r: 7 }}
              isAnimationActive={false}
              label={({ x, y, index }: any) => (
                <text
                  x={x + 9}
                  y={y - 7}
                  fill="var(--muted)"
                  fontSize={10}
                  style={{ fontVariantNumeric: "tabular-nums" }}
                >
                  {data[index]?.point}
                </text>
              )}
            />
            {custom && (
              <Scatter
                data={[custom]}
                dataKey="annualised_return"
                fill={LAYER_COLOUR.custom}
                shape={(props: any) => (
                  <g>
                    <circle
                      cx={props.cx}
                      cy={props.cy}
                      r={7}
                      fill={LAYER_COLOUR.custom}
                      stroke="var(--card)"
                      strokeWidth={2}
                    />
                    <text
                      x={props.cx + 11}
                      y={props.cy + 4}
                      fill={LAYER_COLOUR.custom}
                      fontSize={10.5}
                      fontWeight={600}
                    >
                      {custom.label}
                    </text>
                  </g>
                )}
                isAnimationActive={false}
              />
            )}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function FrontierScatter({
  modern,
  deep,
  custom,
  note,
}: {
  modern: ScatterPoint[];
  deep: ScatterPoint[];
  custom?: { label: string; volatility: number; annualised_return: number } | null;
  note?: string;
}) {
  return (
    <Card padding="16px">
      <div style={{ display: "grid", gap: SPACE.xl }}>
        <div
          style={{
            display: "grid",
            gap: SPACE.xl,
            gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))",
          }}
        >
          <FrontierPanel
            title="Modern instruments"
            subtitle="Nominal, on the sleeves themselves, after turnover and trading cost."
            data={modern}
            colour={LAYER_COLOUR.modern}
          />
          <FrontierPanel
            title="Century history"
            subtitle="Real, on a three-asset proxy, 1870–2020 across sixteen countries."
            data={deep}
            colour={LAYER_COLOUR.deep}
            custom={custom}
          />
        </div>
        {note && <div style={{ ...TYPE.caption, borderLeft: "2px solid var(--border)", paddingLeft: SPACE.md }}>{note}</div>}
      </div>
    </Card>
  );
}

/** Deepest fall by risk point. Two panels again, for the same reason — and
 *  because the disagreement between them is the finding. */
export function DrawdownPanels({
  modern,
  deep,
}: {
  modern: { point: string; value: number | null }[];
  deep: { point: string; value: number | null }[];
}) {
  const grid = getGridColors();
  const axis = getAxisStyle();
  const tooltip = getTooltipStyle();

  const panel = (
    title: string,
    subtitle: string,
    data: { point: string; value: number | null }[],
    colour: string
  ) => (
    <div style={{ display: "grid", gap: SPACE.sm }}>
      <div style={{ display: "grid", gap: 2 }}>
        <div style={TYPE.cardTitle}>{title}</div>
        <div style={TYPE.caption}>{subtitle}</div>
      </div>
      <div style={{ height: 190 }}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 4 }}>
            <CartesianGrid stroke={grid.grid} strokeDasharray="2 4" vertical={false} />
            <XAxis dataKey="point" tick={axis as any} tickLine={false} axisLine={{ stroke: grid.gridStrong }} />
            <YAxis
              tickFormatter={(v: number) => `${(v * 100).toFixed(0)}%`}
              tick={axis as any}
              tickLine={false}
              axisLine={false}
              width={40}
            />
            <Tooltip
              cursor={{ fill: grid.cursor, fillOpacity: 0.08 }}
              contentStyle={tooltip as any}
              formatter={(v: any) => [`${(v * 100).toFixed(1)}%`, "Deepest fall"]}
            />
            <Bar dataKey="value" fill={colour} radius={[0, 0, 4, 4]} maxBarSize={26} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  );

  return (
    <Card padding="16px">
      <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))" }}>
        {panel("Modern instruments", "Behaves as intuition says.", modern, LAYER_COLOUR.modern)}
        {panel("Century history", "Barely moves across the axis.", deep, LAYER_COLOUR.deep)}
      </div>
    </Card>
  );
}

/** Episodes × risk points, diverging around zero.
 *
 *  Deliberately a grid rather than seven lines: the question is "which end of
 *  the axis did better in this particular episode", and a small-multiple line
 *  chart makes that a reading exercise where a coloured cell makes it a glance.
 */
export function EpisodeGrid({
  points,
  episodes,
  metric,
  caption,
}: {
  points: string[];
  episodes: { key: string; label: string; by_point: Record<string, Record<string, number | null>> }[];
  metric: string;
  caption: string;
}) {
  const values = episodes.flatMap((e) =>
    points.map((p) => e.by_point[p]?.[metric]).filter((v): v is number => typeof v === "number")
  );
  const bound = Math.max(0.0001, ...values.map(Math.abs));

  const fill = (v: number | null | undefined) => {
    if (typeof v !== "number") return "var(--card2)";
    const t = Math.min(1, Math.abs(v) / bound);
    // Diverging: two hues either side of a neutral midpoint, opacity carrying
    // magnitude. A single-hue ramp would make a small loss and a large gain
    // look like neighbours.
    const hue = v >= 0 ? "22, 163, 74" : "194, 65, 12";
    return `rgba(${hue}, ${(0.10 + t * 0.55).toFixed(3)})`;
  };

  return (
    <Card padding="16px">
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 2 }}>
          <div style={TYPE.cardTitle}>Through the named episodes</div>
          <div style={TYPE.caption}>{caption}</div>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "separate", borderSpacing: 2, minWidth: 560 }}>
            <thead>
              <tr>
                <th scope="col" style={{ ...TYPE.microLabel, textAlign: "left", padding: "4px 8px" }} />
                {points.map((p) => (
                  <th key={p} scope="col" style={{ ...TYPE.microLabel, padding: "4px 6px", textAlign: "center" }}>
                    {p}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {episodes.map((episode) => (
                <tr key={episode.key}>
                  <th
                    scope="row"
                    style={{ ...TYPE.caption, color: "var(--text-2)", textAlign: "left", padding: "4px 8px", whiteSpace: "nowrap" }}
                  >
                    {episode.label}
                  </th>
                  {points.map((p) => {
                    const v = episode.by_point[p]?.[metric];
                    return (
                      <td
                        key={p}
                        title={`${episode.label} · ${p}`}
                        style={{
                          background: fill(v),
                          borderRadius: 4,
                          padding: "7px 6px",
                          textAlign: "center",
                          ...TYPE.numeric,
                          fontSize: "0.7rem",
                          color: "var(--text)",
                          fontWeight: 500,
                        }}
                      >
                        {typeof v === "number" ? `${v > 0 ? "+" : ""}${(v * 100).toFixed(0)}%` : "—"}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div style={{ display: "flex", gap: SPACE.xl, alignItems: "center", ...TYPE.caption }}>
          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span style={{ width: 11, height: 11, borderRadius: 3, background: "rgba(194, 65, 12, 0.55)" }} />
            lost ground
          </span>
          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span style={{ width: 11, height: 11, borderRadius: 3, background: "rgba(22, 163, 74, 0.55)" }} />
            gained
          </span>
          <span>Depth of colour is size, not confidence.</span>
        </div>
      </div>
    </Card>
  );
}
