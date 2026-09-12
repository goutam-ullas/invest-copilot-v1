"use client";

/**
 * Charts for the lab.
 *
 * Two forms, each chosen for the question it answers.
 *
 * **Growth curve with the drawdown shaded.** The question is "what did
 * holding this feel like over time", which is change-over-time, so a line.
 * The deepest fall is shaded rather than annotated with a number, because the
 * point is the *duration* — how long the water was over your head — and a
 * label saying "-15%" hides that entirely.
 *
 * **Stress as bars, diverging around zero.** The question is "which of these
 * stretches hurt", which is polarity plus magnitude. Bars from a zero
 * baseline, gains one hue and losses another, with uncovered windows drawn as
 * an explicit absence rather than omitted — a missing bar reads as zero,
 * which is the opposite of "we have no data for this".
 *
 * Palette from the validated set: #1A8FD4 for the wealth line, and the
 * diverging pair used across the transition surfaces.
 */

import React from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceArea,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { getAxisStyle, getGridColors, getTooltipStyle } from "@/components/charts/theme";
import { TYPE, SPACE } from "@/components/ds/tokens";
import { Card, Caveat } from "./shared";

const WEALTH = "#1A8FD4";
const GAIN = "#16a34a";
const LOSS = "#c2410c";

export function GrowthCurve({
  path,
  drawdown,
}: {
  path: { month: string; return: number }[];
  drawdown: {
    max_drawdown: number;
    peak_month: string | null;
    trough_month: string | null;
    recovery_month: string | null;
    recovered: boolean;
  };
}) {
  const grid = getGridColors();
  const axis = getAxisStyle();
  const tooltip = getTooltipStyle();

  const data = React.useMemo(() => {
    let wealth = 1;
    return path.map((row) => {
      wealth *= 1 + row.return;
      return { month: row.month, wealth: Number(wealth.toFixed(6)) };
    });
  }, [path]);

  if (data.length < 2) return null;
  const shadeEnd = drawdown.recovery_month ?? data[data.length - 1].month;
  // Pass 3 (L3): the fall is labelled once, at its trough, with its depth and
  // how long the descent took. Months from two "YYYY-MM" strings.
  const trough = drawdown.trough_month ? data.find((d) => d.month === drawdown.trough_month) : undefined;
  const monthsDown = (() => {
    const a = drawdown.peak_month, b = drawdown.trough_month;
    if (!a || !b || a.length < 7 || b.length < 7) return null;
    const n = (Number(b.slice(0, 4)) - Number(a.slice(0, 4))) * 12 + (Number(b.slice(5, 7)) - Number(a.slice(5, 7)));
    return Number.isFinite(n) && n >= 0 ? n : null;
  })();
  const troughLabel = `${(drawdown.max_drawdown * 100).toFixed(0).replace("-", "−")}%${monthsDown != null ? `, ${monthsDown} month${monthsDown === 1 ? "" : "s"}` : ""}`;

  return (
    <Card padding="16px">
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 2 }}>
          <div style={TYPE.cardTitle}>What holding this looked like</div>
          <div style={TYPE.caption}>
            One unit invested at the start. The shaded stretch is the deepest fall and
            how long it lasted — the duration is the part that decides whether someone
            actually holds on.
          </div>
        </div>
        <div style={{ height: 250 }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data} margin={{ top: 10, right: 12, bottom: 4, left: 4 }}>
              <defs>
                <linearGradient id="labWealth" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={WEALTH} stopOpacity={0.22} />
                  <stop offset="100%" stopColor={WEALTH} stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke={grid.grid} strokeDasharray="2 4" vertical={false} />
              <XAxis
                dataKey="month"
                tick={axis as any}
                tickLine={false}
                axisLine={{ stroke: grid.gridStrong }}
                minTickGap={48}
                tickFormatter={(m: string) => m.slice(0, 4)}
              />
              <YAxis
                tick={axis as any}
                tickLine={false}
                axisLine={false}
                width={44}
                domain={["auto", "auto"]}
                tickFormatter={(v: number) => `${v.toFixed(1)}×`}
              />
              <Tooltip
                contentStyle={tooltip as any}
                cursor={{ stroke: grid.cursor, strokeWidth: 1 }}
                formatter={(v: any) => [`${Number(v).toFixed(2)}×`, "Value"]}
              />
              {drawdown.peak_month && drawdown.trough_month && (
                <ReferenceArea
                  x1={drawdown.peak_month}
                  x2={shadeEnd}
                  fill={LOSS}
                  fillOpacity={0.12}
                  stroke="none"
                />
              )}
              {trough && (
                <ReferenceDot
                  x={trough.month}
                  y={trough.wealth}
                  r={3}
                  fill={LOSS}
                  stroke="none"
                  label={{ value: troughLabel, position: "bottom", fill: (axis as any).fill, fontSize: 11 } as any}
                />
              )}
              <ReferenceLine y={1} stroke={grid.referenceLine} strokeDasharray="3 3" />
              <Area
                type="monotone"
                dataKey="wealth"
                stroke="none"
                fill="url(#labWealth)"
                isAnimationActive={false}
              />
              <Line
                type="monotone"
                dataKey="wealth"
                stroke={WEALTH}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <Caveat>
          {drawdown.recovered
            ? `Deepest fall ${(drawdown.max_drawdown * 100).toFixed(1)}%, from ${drawdown.peak_month} to ${drawdown.trough_month}, back to even by ${drawdown.recovery_month}.`
            : `Deepest fall ${(drawdown.max_drawdown * 100).toFixed(1)}%, from ${drawdown.peak_month}, and it has not recovered within this window.`}
        </Caveat>
      </div>
    </Card>
  );
}

export function StressBars({
  episodes,
  absent,
}: {
  episodes: {
    key: string; label: string; what: string; first: string; last: string;
    covered: boolean; return: number | null; partial_note: string | null;
  }[];
  absent: string;
}) {
  const covered = episodes.filter((e) => e.return !== null);
  const uncovered = episodes.filter((e) => e.return === null);
  const bound = Math.max(0.01, ...covered.map((e) => Math.abs(e.return as number)));

  return (
    <Card padding="16px">
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 2 }}>
          <div style={TYPE.cardTitle}>Through the stretches that happened</div>
          <div style={TYPE.caption}>
            Dated windows, not a regime model. Compounded across each.
          </div>
        </div>

        <div style={{ display: "grid", gap: SPACE.md }}>
          {covered.map((episode) => {
            const value = episode.return as number;
            const width = (Math.abs(value) / bound) * 50;
            return (
              <div key={episode.key} style={{ display: "grid", gap: 3 }}>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "baseline" }}>
                  <span style={{ ...TYPE.body, fontWeight: 500 }}>
                    {episode.label}
                    <span style={{ ...TYPE.caption, marginLeft: 7 }}>
                      {episode.first}–{episode.last}
                    </span>
                  </span>
                  <span
                    style={{
                      ...TYPE.bodyStrong, ...TYPE.numeric,
                      color: value >= 0 ? GAIN : LOSS,
                    }}
                  >
                    {value >= 0 ? "+" : ""}{(value * 100).toFixed(1)}%
                  </span>
                </div>
                {/* Zero baseline down the middle; bars grow either side of it. */}
                <div style={{ position: "relative", height: 9, background: "var(--card2)", borderRadius: 4 }}>
                  <div
                    style={{
                      position: "absolute", top: 0, bottom: 0, left: "50%",
                      width: 1, background: "var(--border-strong)",
                    }}
                  />
                  <div
                    style={{
                      position: "absolute", top: 0, bottom: 0,
                      left: value >= 0 ? "50%" : `${50 - width}%`,
                      width: `${width}%`,
                      background: value >= 0 ? GAIN : LOSS,
                      opacity: 0.75,
                      borderRadius: 3,
                    }}
                  />
                </div>
                <div style={TYPE.caption}>
                  {episode.what}
                  {episode.partial_note ? ` ${episode.partial_note}` : ""}
                </div>
              </div>
            );
          })}
        </div>

        {uncovered.length > 0 && (
          <div style={{ display: "grid", gap: 4 }}>
            <div style={TYPE.microLabel}>Outside this mix's history</div>
            <div style={TYPE.caption}>
              {uncovered.map((e) => e.label).join(" · ")} — no data, which is not the
              same as no effect.
            </div>
          </div>
        )}

        <Caveat>{absent}</Caveat>
      </div>
    </Card>
  );
}


/** The dispersion band.
 *
 *  Drawn as nested bands and *never* as a central line, because a line is the
 *  thing a reader remembers and a central path is precisely what this cannot
 *  give them. The median band is shown as a band too — a p25–p75 range rather
 *  than a p50 stroke — so there is no single number to mistake for a forecast.
 *
 *  The x axis is years and the y axis is a multiple of what you started with,
 *  which is the unit people actually think in.
 */
export function DispersionBand({ result }: { result: any }) {
  const grid = getGridColors();
  const axis = getAxisStyle();

  const horizon = result.horizon_years as number;
  const terminal = result.terminal_multiple as Record<string, number>;

  // Grow each percentile at its own constant rate to the terminal multiple.
  // The bands are terminal statistics, so anything in between is drawn as a
  // smooth path rather than claimed as the shape of a real one.
  const data = React.useMemo(() => {
    const rows: any[] = [];
    for (let year = 0; year <= horizon; year += 1) {
      const t = year / horizon;
      const at = (key: string) => Number((terminal[key] ** t).toFixed(4));
      rows.push({
        year,
        p05: at("p05"), p25: at("p25"), p75: at("p75"), p95: at("p95"),
        outerLow: at("p05"), outerSpan: at("p95") - at("p05"),
        innerLow: at("p25"), innerSpan: at("p75") - at("p25"),
      });
    }
    return rows;
  }, [horizon, terminal]);

  return (
    <Card padding="16px">
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 2 }}>
          <div style={TYPE.cardTitle}>
            The spread around {(result.assumed_annual_return * 100).toFixed(1)}% a year
          </div>
          <div style={TYPE.caption}>
            {result.paths.toLocaleString()} resampled paths over {horizon} years. Bands, not a
            line — there is no central path here, and the middle band is a range for
            the same reason.
          </div>
        </div>
        <div style={{ height: 260 }}>
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data} margin={{ top: 10, right: 14, bottom: 18, left: 4 }}>
              <CartesianGrid stroke={grid.grid} strokeDasharray="2 4" vertical={false} />
              <XAxis
                dataKey="year" tick={axis as any} tickLine={false}
                axisLine={{ stroke: grid.gridStrong }}
                label={{ value: "Years", position: "insideBottom", offset: -10, style: axis as any }}
              />
              <YAxis
                tick={axis as any} tickLine={false} axisLine={false} width={46}
                tickFormatter={(v: number) => `${v.toFixed(1)}×`}
                domain={["auto", "auto"]}
              />
              <Tooltip
                contentStyle={getTooltipStyle() as any}
                cursor={{ stroke: grid.cursor, strokeWidth: 1 }}
                formatter={(v: any, name: any) => [
                  `${Number(v).toFixed(2)}×`,
                  ({ p05: "1 in 20 worse", p25: "1 in 4 worse", p75: "1 in 4 better", p95: "1 in 20 better" } as any)[name] ?? name,
                ]}
                labelFormatter={(y: any) => `Year ${y}`}
              />
              <ReferenceLine y={1} stroke={grid.referenceLine} strokeDasharray="3 3" />
              {/* Stacked transparent base + span is how Recharts draws a band. */}
              <Area dataKey="outerLow" stackId="outer" stroke="none" fill="transparent" isAnimationActive={false} />
              <Area dataKey="outerSpan" stackId="outer" stroke="none" fill={WEALTH} fillOpacity={0.12} isAnimationActive={false} />
              <Area dataKey="innerLow" stackId="inner" stroke="none" fill="transparent" isAnimationActive={false} />
              <Area dataKey="innerSpan" stackId="inner" stroke="none" fill={WEALTH} fillOpacity={0.24} isAnimationActive={false} />
              <Line dataKey="p05" stroke={WEALTH} strokeWidth={1} strokeOpacity={0.5} dot={false} isAnimationActive={false} />
              <Line dataKey="p95" stroke={WEALTH} strokeWidth={1} strokeOpacity={0.5} dot={false} isAnimationActive={false} />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <div style={{ display: "flex", gap: SPACE.xl, flexWrap: "wrap", ...TYPE.caption }}>
          <span>
            After {horizon} years: {terminal.p05.toFixed(2)}× to {terminal.p95.toFixed(2)}×,
            with half the paths between {terminal.p25.toFixed(2)}× and {terminal.p75.toFixed(2)}×.
          </span>
        </div>
      </div>
    </Card>
  );
}
