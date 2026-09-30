"use client";

/**
 * Shared pieces for the transition flow, built on the app's design tokens.
 *
 * These were originally hand-rolled with their own type scale — 24px section
 * headings, 22px stat values — which is why the flow read like a marketing
 * page dropped into a dense analyst tool. Everything now routes through
 * `ds/tokens` and `ds/Card`, so the flow inherits the same rhythm as the
 * symbol page and the portfolio screen and changes with them.
 *
 * The formatting helpers are the exception and stay local, because they
 * encode judgements specific to this surface: a percentage rendered to four
 * decimals implies precision the annual data does not have, and a drawdown
 * shown without its sign has been read as a gain.
 */

import React from "react";
import { Card as DsCard } from "@/components/ds/Card";
import { RADIUS, SPACE, TYPE } from "@/components/ds/tokens";

export const ASSET_LABELS: Record<string, string> = {
  equity: "Equity",
  bond_long: "Long government bond",
  bill: "Short government bill",
};

export function pct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

export function signedPct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const rendered = (value * 100).toFixed(digits);
  return value > 0 ? `+${rendered}%` : `${rendered}%`;
}

export function money(value: number | null | undefined, currency = "USD"): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const abs = Math.abs(value);
  const compact = abs >= 1_000_000
    ? `${(value / 1_000_000).toFixed(2)}M`
    : abs >= 1_000
      ? `${(value / 1_000).toFixed(1)}k`
      : value.toFixed(0);
  const symbol = currency === "GBP" ? "£" : currency === "EUR" ? "€" : "$";
  return `${value < 0 ? "−" : ""}${symbol}${compact.replace("-", "")}`;
}

/** Thin pass-through to the app's card so the flow cannot drift from it. */
export function Card({
  children,
  className,
  padding = "14px 16px",
  style,
}: {
  children: React.ReactNode;
  className?: string;
  padding?: string;
  as?: any;
  style?: React.CSSProperties;
}) {
  return (
    <DsCard className={className} padding={padding} style={{ width: "100%", minWidth: 0, maxWidth: "100%", boxSizing: "border-box", ...style }}>
      {children}
    </DsCard>
  );
}

export function SectionHeading({
  eyebrow,
  title,
  lede,
}: {
  eyebrow?: string;
  /**
   * Omit when the stage rail directly above already names this stage. A
   * heading that repeats its own tab spends a line of the workspace telling
   * somebody where they already knew they were; the lede then carries the
   * header on its own, which is what it was always doing the useful half of.
   */
  title?: string;
  lede?: string;
}) {
  // Title and lede sit side by side rather than stacked. Stacked, the two of
  // them plus an eyebrow pushed the actual workspace — the sliders and the
  // numbers — most of a screen down on every stage. Beside each other they
  // cost one line, and the lede reads as a caption on the title, which is
  // what it is. Wraps back to stacked under ~560px.
  return (
    <header
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "baseline",
        columnGap: SPACE.xl,
        rowGap: SPACE.sm,
        marginBottom: SPACE.lg,
      }}
    >
      {(eyebrow || title) && (
        <div style={{ display: "grid", gap: SPACE.xs }}>
          {eyebrow && <div style={TYPE.microLabel}>{eyebrow}</div>}
          {title && (
            <h2 style={{ ...TYPE.sectionTitle, margin: 0, textWrap: "balance" }}>{title}</h2>
          )}
        </div>
      )}
      {lede && (
        <p
          style={{
            ...TYPE.caption,
            color: "var(--text-2)",
            margin: 0,
            maxWidth: "56ch",
            flex: "1 1 300px",
          }}
        >
          {lede}
        </p>
      )}
    </header>
  );
}

/** A statement about how a number was measured — placed with the number,
 *  because it changes how the number should be read. */
export function Caveat({ children }: { children: React.ReactNode }) {
  return (
    <p
      style={{
        ...TYPE.caption,
        margin: 0,
        borderLeft: "2px solid var(--border)",
        paddingLeft: SPACE.md,
      }}
    >
      {children}
    </p>
  );
}

export function Stat({
  label,
  value,
  tone,
  hint,
}: {
  label: string;
  value: React.ReactNode;
  tone?: "good" | "bad" | "warn" | "neutral";
  hint?: string;
}) {
  const color =
    tone === "good" ? "var(--tone-good)"
      : tone === "bad" ? "var(--tone-bad)"
        : tone === "warn" ? "var(--tone-warn)"
          : "var(--text)";
  return (
    <div style={{ display: "grid", gap: SPACE.xs }}>
      <div style={TYPE.microLabel}>{label}</div>
      <div style={{ fontSize: "1.05rem", fontWeight: 600, color, ...TYPE.numeric, letterSpacing: "-0.01em" }}>
        {value}
      </div>
      {hint && <div style={TYPE.caption}>{hint}</div>}
    </div>
  );
}

/** Pull a renderable string out of whatever the API or the fetch layer threw.
 *
 *  The previous version was `detail?.detail?.detail || detail?.detail || ...`,
 *  and every engine here returns structured failures — `{ok: false, error,
 *  detail}`. So `detail.detail` resolved to an OBJECT, React refused to render
 *  it, and a backend error took down the entire lab behind a generic "Something
 *  went wrong" boundary instead of showing the message the backend had gone to
 *  the trouble of writing.
 */
export function errorMessage(detail: any): string {
  if (typeof detail === "string") return detail;
  const direct = [detail?.detail, detail?.error, detail?.message];
  for (const candidate of direct) {
    if (typeof candidate === "string" && candidate.trim()) return candidate;
  }
  const nested = detail?.detail;
  if (nested && typeof nested === "object") {
    for (const key of ["detail", "error", "message", "reason"]) {
      const value = (nested as any)[key];
      if (typeof value === "string" && value.trim()) return value;
    }
  }
  return "Something went wrong.";
}

export function ErrorNote({ detail }: { detail: any }) {
  const message = errorMessage(detail);
  return (
    <div
      role="alert"
      style={{
        ...TYPE.body,
        background: "var(--tone-warn-bg)",
        border: "1px solid var(--tone-warn-border)",
        borderRadius: RADIUS.inner,
        padding: "10px 12px",
      }}
    >
      {message}
    </div>
  );
}

/** Horizontal weight bar, used for both the current mix and the chosen one so
 *  the eye can compare them without reading two tables. */
export function WeightBar({
  weights,
  height = 8,
}: {
  weights: Record<string, number>;
  height?: number;
}) {
  const colors: Record<string, string> = {
    equity: "var(--accent)",
    bond_long: "var(--tone-good)",
    bill: "var(--muted)",
  };
  // Canonical order, so the bar and every legend beside it agree. Object key
  // order is alphabetical, which would put bonds first in one and equity first
  // in the other.
  const order = ["equity", "bond_long", "bill"];
  const entries = Object.entries(weights)
    .filter(([, w]) => w > 0.0001)
    .sort(([a], [b]) => order.indexOf(a) - order.indexOf(b));

  return (
    <div
      style={{
        display: "flex",
        height,
        borderRadius: height / 2,
        overflow: "hidden",
        background: "var(--card2)",
      }}
      aria-hidden
    >
      {entries.map(([key, weight]) => (
        <div
          key={key}
          style={{ width: `${weight * 100}%`, background: colors[key] ?? "var(--border-strong)" }}
        />
      ))}
    </div>
  );
}


/** The stage-advance button. Lived in PositionStage until that stage was
 *  retired; it was always a shared style rather than that screen's. */
export const primaryButton: React.CSSProperties = {
  appearance: "none",
  minHeight: 42,
  background: "var(--workspace-primary, var(--text))",
  color: "var(--workspace-primary-text, var(--card))",
  border: "1px solid var(--workspace-primary, var(--text))",
  borderRadius: 7,
  padding: "9px 15px",
  fontSize: "var(--fs-app-small, 0.925rem)",
  fontWeight: 700,
  cursor: "pointer",
};
