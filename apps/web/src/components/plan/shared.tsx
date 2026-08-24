"use client";

/**
 * Small pieces shared across the stages.
 *
 * The formatting helpers matter more than they look. A percentage rendered
 * to four decimals reads as precision the underlying annual data does not
 * have, and a drawdown shown without its sign has been seen as a gain.
 */

import React from "react";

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

export function Card({
  children,
  className = "",
  as: Tag = "section",
}: {
  children: React.ReactNode;
  className?: string;
  as?: any;
}) {
  return (
    <Tag
      className={className}
      style={{
        background: "var(--card)",
        border: "1px solid var(--border)",
        borderRadius: 12,
        boxShadow: "var(--elev-1)",
      }}
    >
      {children}
    </Tag>
  );
}

export function SectionHeading({
  eyebrow,
  title,
  lede,
}: {
  eyebrow?: string;
  title: string;
  lede?: string;
}) {
  return (
    <header style={{ display: "grid", gap: 8, marginBottom: 20 }}>
      {eyebrow && (
        <div
          style={{
            fontSize: 11,
            letterSpacing: "0.12em",
            textTransform: "uppercase",
            color: "var(--muted)",
            fontWeight: 600,
          }}
        >
          {eyebrow}
        </div>
      )}
      <h2
        style={{
          fontSize: 24,
          fontWeight: 650,
          margin: 0,
          color: "var(--text)",
          letterSpacing: "-0.01em",
          textWrap: "balance",
        }}
      >
        {title}
      </h2>
      {lede && (
        <p style={{ margin: 0, color: "var(--text-2)", fontSize: 14, maxWidth: "62ch", lineHeight: 1.6 }}>
          {lede}
        </p>
      )}
    </header>
  );
}

/** A statement about how a number was measured. Not decoration — it changes
 *  how the number should be read, so it is placed with the number. */
export function Caveat({ children }: { children: React.ReactNode }) {
  return (
    <p
      style={{
        margin: 0,
        fontSize: 12.5,
        lineHeight: 1.6,
        color: "var(--muted)",
        borderLeft: "2px solid var(--border)",
        paddingLeft: 12,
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
    <div style={{ display: "grid", gap: 4 }}>
      <div style={{ fontSize: 11.5, color: "var(--muted)", letterSpacing: "0.02em" }}>{label}</div>
      <div
        style={{
          fontSize: 22,
          fontWeight: 600,
          color,
          fontVariantNumeric: "tabular-nums",
          letterSpacing: "-0.01em",
        }}
      >
        {value}
      </div>
      {hint && <div style={{ fontSize: 11.5, color: "var(--muted)" }}>{hint}</div>}
    </div>
  );
}

export function ErrorNote({ detail }: { detail: any }) {
  const message =
    detail?.detail?.detail || detail?.detail || detail?.message || String(detail ?? "Something went wrong.");
  return (
    <div
      role="alert"
      style={{
        background: "var(--tone-warn-bg)",
        border: "1px solid var(--tone-warn-border)",
        borderRadius: 10,
        padding: "12px 14px",
        fontSize: 13.5,
        lineHeight: 1.6,
        color: "var(--text)",
      }}
    >
      {message}
    </div>
  );
}

/** Horizontal weight bar. Used for both the current mix and the chosen one so
 *  the eye can compare them without reading two tables. */
export function WeightBar({
  weights,
  height = 10,
}: {
  weights: Record<string, number>;
  height?: number;
}) {
  const colors: Record<string, string> = {
    equity: "var(--accent)",
    bond_long: "var(--tone-good)",
    bill: "var(--muted)",
  };
  // Canonical order, so the bar and every label list beside it agree. Object
  // key order is alphabetical here, which would put bonds before equity in the
  // bar and equity before bonds in the legend.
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
