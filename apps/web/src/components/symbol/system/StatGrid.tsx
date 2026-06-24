"use client";

/**
 * StatGrid — the one key/value tile grid for the symbol page (2026-05-27).
 *
 * A lightweight, responsive label→value grid for compact factual rows
 * (scenario assumptions, key metrics). Standalone rather than wrapping
 * `shared/MetricTile` because MetricTile carries portfolio-screen status
 * semantics (status/statusLabel/explanation) that don't apply here — this
 * is the plain "Growth: 12% · Margin Y5: 28%" use case.
 *
 * Each item may carry an optional `jargon` glossary key so the label
 * renders a (?) explainer inline (reuses the existing <Jargon> primitive).
 *
 *   <StatGrid items={[
 *     { label: "Growth", value: "12.0%", jargon: "scenario_growth_cagr" },
 *     { label: "Margin Y5", value: "28.0%", jargon: "scenario_margin_y5" },
 *   ]} />
 */

import React from "react";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";
import { TYPE, RADIUS, SPACE, SURFACE } from "./tokens";

export type StatItem = {
  label: string;
  value: string;
  jargon?: GlossaryTerm;
};

export type StatGridProps = {
  items: StatItem[];
  /** Minimum tile width before wrapping. Default 140px. */
  minTile?: number;
};

export function StatGrid({ items, minTile = 140 }: StatGridProps) {
  if (!items.length) return null;
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: `repeat(auto-fit, minmax(${minTile}px, 1fr))`,
        gap: SPACE.sm,
      }}
    >
      {items.map((it, i) => (
        <div
          key={i}
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 2,
            padding: "8px 10px",
            background: SURFACE.card2,
            border: `1px solid ${SURFACE.borderSoft}`,
            borderRadius: RADIUS.inner,
          }}
        >
          <div style={{ ...TYPE.microLabel, display: "inline-flex", alignItems: "center", gap: 4 }}>
            {it.jargon ? <Jargon term={it.jargon} label={it.label} /> : it.label}
          </div>
          <div className="rd-num" style={{ ...TYPE.bodyStrong, ...TYPE.numeric }}>{it.value}</div>
        </div>
      ))}
    </div>
  );
}
