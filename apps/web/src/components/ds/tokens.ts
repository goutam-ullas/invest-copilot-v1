/**
 * Symbol-page design tokens — 2026-05-27.
 *
 * The single source of truth for type, spacing, radius, and tone on the
 * per-symbol research page. Before this module the ~40 components under
 * `components/symbol/` hand-rolled inline styles: 35 distinct font sizes,
 * border-radius mixing 6/8/10/12 at the same level, padding varying per
 * sibling card, and hardcoded hex (#f87171, #4ade80, #fbbf24, #c79a2e…)
 * that bypassed the CSS tone vars already defined in globals.css.
 *
 * This collapses all of that into a small SEMANTIC set. Everything maps
 * onto the existing CSS variables (--text, --muted, --tone-*) so theme
 * switching keeps working — no magic hex here.
 *
 * Usage:
 *   import { TYPE, SPACE, RADIUS, tone } from "../system/tokens";
 *   <div style={TYPE.sectionTitle}>How we set the odds</div>
 *   <div style={{ ...TYPE.body }}>…</div>
 *   <span style={{ color: tone("bull") }}>+12%</span>
 */

import type React from "react";

// ─── Type scale — 7 semantic roles (was 35 ad-hoc sizes) ────────────
//
// Pick by ROLE, not by size. If a new element doesn't fit one of these
// roles, it almost certainly belongs to one of them anyway — resist
// adding an eighth.
export const TYPE = {
  /** Section heading inside a tab (e.g. "Scenarios in depth"). */
  sectionTitle: {
    fontSize: "var(--fs-app-lead, 1.15rem)",
    fontWeight: 600,
    color: "var(--text)",
    lineHeight: 1.3,
  } as React.CSSProperties,

  /** Title inside a card / panel (one notch below a section). */
  cardTitle: {
    fontSize: "var(--fs-app-body, 0.95rem)",
    fontWeight: 600,
    color: "var(--text)",
    lineHeight: 1.35,
  } as React.CSSProperties,

  /** Default flowing body copy. */
  body: {
    fontSize: "var(--fs-app-body, 0.95rem)",
    fontWeight: 400,
    color: "var(--text)",
    lineHeight: 1.55,
  } as React.CSSProperties,

  /** Emphasized inline body (a strong clause, not a heading). */
  bodyStrong: {
    fontSize: "var(--fs-app-body, 0.95rem)",
    fontWeight: 600,
    color: "var(--text)",
    lineHeight: 1.55,
  } as React.CSSProperties,

  /** Secondary / supporting text. Muted by default. */
  caption: {
    // Legibility pass 0: small text is secondary ink, never muted; 0.8rem is
    // the floor for anything read.
    fontSize: "var(--fs-app-small, 0.85rem)",
    fontWeight: 400,
    color: "var(--text-2, var(--muted))",
    lineHeight: 1.5,
  } as React.CSSProperties,

  /** Tiny uppercase label above a value or group (the only "micro" size). */
  microLabel: {
    fontSize: "var(--fs-app-eyebrow, 0.7rem)",
    fontWeight: 700,
    color: "var(--text-2, var(--muted))",
    textTransform: "uppercase",
    letterSpacing: "0.06em",
  } as React.CSSProperties,

  /** Mixin for any number that should align in columns. Spread onto a value. */
  numeric: {
    fontVariantNumeric: "tabular-nums",
  } as React.CSSProperties,
} as const;

// ─── Spacing — one vertical rhythm ──────────────────────────────────
export const SPACE = {
  xs: 4,
  sm: 6,
  md: 10,
  lg: 10,
  /** Gap between top-level tab sections. */
  xl: 16,
} as const;

// ─── Radius — one card radius ───────────────────────────────────────
export const RADIUS = {
  card: 12,
  /** Inner elements (tiles, chips inside a card). */
  inner: 8,
  pill: 999,
} as const;

// ─── Tone — semantic color only ─────────────────────────────────────
export type Tone = "bull" | "bear" | "good" | "bad" | "caution" | "neutral";

/**
 * Resolve a semantic tone to a CSS variable. bull/good → green,
 * bear/bad → red, caution → amber (replaces the stray #c79a2e),
 * neutral → muted. Always returns a `var(--…)` so themes stay intact.
 */
export function tone(kind: Tone): string {
  switch (kind) {
    case "bull":
    case "good":
      return "var(--tone-good, #4ade80)";
    case "bear":
    case "bad":
      return "var(--tone-bad, #f87171)";
    case "caution":
      return "var(--tone-warn, #fbbf24)";
    case "neutral":
    default:
      return "var(--muted, #9ca3af)";
  }
}

/** A faint tinted background for a tone (e.g. callout fill). */
export function toneTint(kind: Tone, pct = 10): string {
  return `color-mix(in srgb, ${tone(kind)} ${pct}%, transparent)`;
}

// ─── Shared surface tokens ──────────────────────────────────────────
export const SURFACE = {
  card: "var(--card, #16181c)",
  card2: "var(--card2, #1a1c20)",
  border: "var(--border, rgba(255,255,255,0.08))",
  borderSoft: "var(--border-soft, rgba(255,255,255,0.04))",
} as const;
