/**
 * Design tokens for the Macro tab. Consolidates 12 ad-hoc font sizes,
 * 3 card paddings, and 2 border-rgba colors into a single source so
 * future polish changes propagate everywhere.
 *
 * Kept as plain TS constants (not CSS vars) because every macro
 * component uses inline `style={{...}}` rather than CSS classes.
 */

export const FONT = {
  // Tiny uppercase labels (category labels, tile column tags).
  xs: "0.66rem",
  // Secondary labels, footer/disclosure copy.
  sm: "0.74rem",
  // Body text, stat labels.
  base: "0.82rem",
  // Card section titles + stat values.
  md: "0.94rem",
  // Hero numbers (tile main value, drawer headline).
  lg: "1.1rem",
  // Drawer titles, page-level headings.
  xl: "1.4rem",
} as const;

export const SPACE = {
  // Standard card inner padding. ONE choice everywhere.
  cardPad: "16px 20px",
  // Tighter card padding for chrome strips (news strip, region selector).
  stripPad: "12px 16px",
} as const;

export const RADIUS = {
  card: 12,
  badge: 4,
  pill: 999,
  cell: 6,
} as const;

export const BORDER = {
  // Standard card border. Honour CSS var when available.
  card: "1px solid var(--border, rgba(255,255,255,0.08))",
  // Faint internal border (cells, secondary rows).
  faint: "1px solid rgba(255,255,255,0.06)",
} as const;

// Severity palette — used in NewsEventStrip, RegimeHeaderStrip,
// PolicyStanceCard, RegionalRotationMatrix.
export const TONE = {
  bear: "#f87171",   // red — recession, severe events, hawkish-of-the-cycle
  caution: "#fbbf24", // amber — late_cycle, high severity, hawkish bias
  bull: "#4ade80",    // green — expansion, dovish
  recovery: "#22d3ee", // cyan — recovery regime only (rare)
  muted: "var(--muted)",
} as const;

// Standard "section header" text style. Use via spread into a style prop.
export const HEADER_STYLE: React.CSSProperties = {
  fontSize: FONT.sm,
  textTransform: "uppercase",
  letterSpacing: "0.08em",
  fontWeight: 700,
  color: "var(--text)",
};

import type React from "react";
