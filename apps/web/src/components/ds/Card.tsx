"use client";

/**
 * Card — the one card wrapper for the symbol page (2026-05-27).
 *
 * Replaces ~106 ad-hoc bordered divs that each re-declared background,
 * border, radius, and padding (often inconsistently — 8 vs 10 vs 12px
 * radius for the same visual level). Everything routes through tokens.ts.
 *
 *   <Card>…</Card>                       → standard panel
 *   <Card accent="bull">…</Card>         → 3px tone-colored left edge
 *   <Card padding="10px 12px">…</Card>   → override padding when needed
 *   <Card tint="caution">…</Card>        → faint tone-tinted background
 */

import React from "react";
import { RADIUS, SPACE, SURFACE, tone, toneTint, type Tone } from "./tokens";

export type CardProps = {
  children: React.ReactNode;
  className?: string;
  /** Tone for a 3px left border (bull/bear/good/bad/caution). */
  accent?: Tone;
  /** Faint tone-tinted background fill. */
  tint?: Tone;
  /** CSS padding shorthand. Default "14px 16px". */
  padding?: string;
  /** Internal flex-column gap. Default SPACE.md. */
  gap?: number;
  style?: React.CSSProperties;
};

export function Card({ children, className, accent, tint, padding = "14px 16px", gap = SPACE.md, style }: CardProps) {
  return (
    <div
      className={className}
      style={{
        display: "flex",
        flexDirection: "column",
        gap,
        background: tint ? toneTint(tint, 6) : SURFACE.card,
        border: `1px solid ${SURFACE.border}`,
        borderLeft: accent ? `3px solid ${tone(accent)}` : `1px solid ${SURFACE.border}`,
        borderRadius: RADIUS.card,
        padding,
        ...style,
      }}
    >
      {children}
    </div>
  );
}
