"use client";

/**
 * toolPrimitives — shared, composable building blocks for chat tool-result
 * cards (the "working surface" panels).
 *
 * Extracted (2026-06-30) from the proven sub-components inside
 * PortfolioSummaryResult so every tool card renders with ONE consistent
 * visual language instead of each card reinventing tiles/bars/sections.
 * These power the new portfolio-diagnostic / factor-tilt / concentration /
 * peer / momentum / sector cards and the upgraded GenericToolResult.
 *
 * Everything here is token-themed (works in light + dark), defensive (never
 * throws on unexpected shapes), and purely presentational.
 */

import React from "react";

// ─── Tone vocabulary ────────────────────────────────────────────────

export type Tone = "good" | "warn" | "bad" | "muted";

export const TONE_COLOR: Record<Tone, string> = {
  // "good" stays neutral-bold (color = needs attention, not reward).
  good: "var(--text)",
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--muted)",
};

export const FLAG_COLOR: Record<string, string> = {
  red: "var(--tone-bad, #f87171)",
  yellow: "var(--text-2)",
  green: "var(--muted)",
};

// ─── Formatters ─────────────────────────────────────────────────────

export function num(v: unknown): number | null {
  if (v == null || v === "") return null;
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : null;
}

export function fmtPct(x: number | undefined | null, digits = 1, fallback = "—"): string {
  const n = num(x);
  if (n == null) return fallback;
  // Heuristic: |x|<=1.5 means a fraction (0.12 → 12%); else already percent.
  const pct = Math.abs(n) <= 1.5 ? n * 100 : n;
  const sign = pct >= 0 ? "+" : "";
  return `${sign}${pct.toFixed(digits)}%`;
}

// Like fmtPct but no forced "+" sign — for magnitudes (weights, losses).
export function fmtPctPlain(x: number | undefined | null, digits = 1, fallback = "—"): string {
  const n = num(x);
  if (n == null) return fallback;
  const pct = Math.abs(n) <= 1.5 ? n * 100 : n;
  return `${pct.toFixed(digits)}%`;
}

export function fmtScore(x: number | undefined | null, digits = 2, fallback = "—"): string {
  const n = num(x);
  if (n == null) return fallback;
  return n.toFixed(digits);
}

export function fmtMoney(x: number | undefined | null, fallback = "—"): string {
  const n = num(x);
  if (n == null) return fallback;
  const abs = Math.abs(n);
  if (abs >= 1e12) return `$${(n / 1e12).toFixed(1)}T`;
  if (abs >= 1e9) return `$${(n / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  return `$${n.toLocaleString(undefined, { maximumFractionDigits: abs < 10 ? 2 : 0 })}`;
}

export function fmtHHI(h: number | undefined | null): string {
  const n = num(h);
  if (n == null) return "—";
  // Some HHI values are 0-1 (decimal), some are 0-10000 (basis-point convention).
  const decimal = n > 1 ? n / 10000 : n;
  return decimal.toFixed(2);
}

// ─── Tone thresholds ────────────────────────────────────────────────

export function toneSharpe(s: number): Tone {
  if (s >= 1.0) return "good";
  if (s >= 0.5) return "warn";
  return "bad";
}
export function toneMaxDD(dd: number): Tone {
  if (dd >= -0.1) return "good";
  if (dd >= -0.2) return "warn";
  return "bad";
}
export function toneVolatility(v: number): Tone {
  const pct = Math.abs(v) <= 1.5 ? v * 100 : v;
  if (pct < 15) return "good";
  if (pct < 25) return "warn";
  return "bad";
}
export function toneReturn(r: number): Tone {
  return r >= 0 ? "good" : "bad";
}
export function toneHHI(h: number): Tone {
  // Position-level HHI (0-1). <0.10 well-diversified, 0.10-0.25 moderate, >0.25 concentrated.
  const decimal = h > 1 ? h / 10000 : h;
  if (decimal < 0.1) return "good";
  if (decimal < 0.25) return "warn";
  return "bad";
}
// A loss% (negative) → tone by magnitude.
export function toneLoss(pct: number): Tone {
  const mag = Math.abs(Math.abs(pct) <= 1.5 ? pct * 100 : pct);
  if (mag < 15) return "good";
  if (mag < 30) return "warn";
  return "bad";
}

// ─── Section wrapper ────────────────────────────────────────────────

export function Section({
  label,
  children,
  right,
}: {
  label: string;
  children: React.ReactNode;
  right?: React.ReactNode;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
        <div
          className="rd-sechead"
          style={{
            fontSize: "0.56rem",
            fontWeight: 700,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            color: "var(--muted)",
          }}
        >
          {label}
        </div>
        {right}
      </div>
      {children}
    </div>
  );
}

// ─── Metric tile + grid ─────────────────────────────────────────────

export function MetricTile({
  label,
  value,
  tone = "muted",
  sub,
}: {
  label: string;
  value: string;
  tone?: Tone;
  sub?: string;
}) {
  return (
    <div
      style={{
        background: "var(--bg-inset)",
        border: "1px solid var(--border, rgba(255,255,255,0.06))",
        borderRadius: 6,
        padding: "4px 8px",
        display: "flex",
        flexDirection: "column",
        gap: 1,
      }}
    >
      <div
        className="rd-sechead"
        style={{
          fontSize: "0.6rem",
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          fontWeight: 600,
        }}
      >
        {label}
      </div>
      <div
        className="rd-num"
        style={{
          fontSize: "0.88rem",
          fontWeight: 700,
          color: TONE_COLOR[tone],
          fontVariantNumeric: "tabular-nums",
        }}
      >
        {value}
      </div>
      {sub && (
        <div style={{ fontSize: "0.62rem", color: "var(--muted)" }}>{sub}</div>
      )}
    </div>
  );
}

export type Metric = { label: string; value: string; tone?: Tone; sub?: string };

export function MetricGrid({ items, minTile = 90 }: { items: Metric[]; minTile?: number }) {
  const valid = items.filter((m) => m && m.value != null);
  if (valid.length === 0) return null;
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: `repeat(auto-fit, minmax(${minTile}px, 1fr))`,
        gap: 6,
      }}
    >
      {valid.map((m, i) => (
        <MetricTile key={i} label={m.label} value={m.value} tone={m.tone ?? "muted"} sub={m.sub} />
      ))}
    </div>
  );
}

// ─── WeightBars — stacked horizontal allocation bar + legend ─────────

// Minimalist grayscale ramp (stepped opacity); --overlay-rgb flips per theme.
const RAMP = [
  "rgba(var(--overlay-rgb), 0.55)",
  "rgba(var(--overlay-rgb), 0.45)",
  "rgba(var(--overlay-rgb), 0.37)",
  "rgba(var(--overlay-rgb), 0.30)",
  "rgba(var(--overlay-rgb), 0.24)",
  "rgba(var(--overlay-rgb), 0.19)",
  "rgba(var(--overlay-rgb), 0.15)",
  "rgba(var(--overlay-rgb), 0.11)",
];

export type WeightItem = { label: string; weight: number };

export function WeightBars({
  items,
  max = 8,
  showLegend = true,
}: {
  items: WeightItem[];
  max?: number;
  showLegend?: boolean;
}) {
  const clean = (items || []).filter((w) => w && w.label && num(w.weight) != null).slice(0, max);
  if (clean.length === 0) return null;
  const total = clean.reduce((s, w) => s + (num(w.weight) || 0), 0) || 1;
  return (
    <div>
      <div
        style={{
          display: "flex",
          width: "100%",
          minHeight: 24,
          borderRadius: 6,
          overflow: "hidden",
          border: "1px solid var(--border, rgba(255,255,255,0.06))",
          background: "var(--bg-inset)",
        }}
      >
        {clean.map((w, i) => {
          const pct = ((num(w.weight) || 0) / total) * 100;
          if (pct < 0.5) return null;
          return (
            <div
              key={`${w.label}-${i}`}
              title={`${w.label} · ${pct.toFixed(1)}%`}
              style={{
                flexGrow: pct,
                flexBasis: 0,
                minWidth: 28,
                background: RAMP[i % RAMP.length],
                fontSize: "0.66rem",
                color: "var(--text)",
                fontWeight: 600,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                padding: "0 6px",
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
                borderRight: "1px solid var(--border)",
              }}
            >
              {pct >= 6 ? `${w.label} ${pct.toFixed(0)}%` : ""}
            </div>
          );
        })}
      </div>
      {showLegend && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 6,
            marginTop: 4,
            fontSize: "0.68rem",
            color: "var(--muted)",
          }}
        >
          {clean.map((w, i) => (
            <span key={`${w.label}-leg-${i}`} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
              <span
                aria-hidden
                style={{ width: 8, height: 8, borderRadius: 2, background: RAMP[i % RAMP.length] }}
              />
              {w.label} {(((num(w.weight) || 0) / total) * 100).toFixed(0)}%
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── TiltBars — diverging bars centered on the benchmark (factor tilts) ─

export type TiltItem = {
  label: string;        // factor name
  tilt: number;         // signed deviation from benchmark (z-score-ish)
  portfolio?: number;
  benchmark?: number;
  displayLabel?: string; // e.g. "significant overweight"
};

// Magnitude that maps to a full half-width bar (tilts are ~ -1..+1, clamp 1.5).
const TILT_FULL = 1.0;

export function TiltBars({ items }: { items: TiltItem[] }) {
  const clean = (items || []).filter((t) => t && t.label && num(t.tilt) != null);
  if (clean.length === 0) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      {clean.map((t, i) => {
        const tilt = num(t.tilt) || 0;
        const mag = Math.min(Math.abs(tilt) / TILT_FULL, 1) * 50; // % of half-width
        const over = tilt >= 0;
        return (
          <div key={`${t.label}-${i}`} style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span
              style={{
                width: 74,
                minWidth: 74,
                fontSize: "0.72rem",
                color: "var(--text)",
                textTransform: "capitalize",
                fontWeight: 600,
              }}
            >
              {t.label}
            </span>
            {/* Diverging track with a center line */}
            <div
              style={{
                position: "relative",
                flex: 1,
                height: 14,
                borderRadius: 4,
                background: "var(--bg-inset)",
                border: "1px solid var(--border, rgba(255,255,255,0.06))",
                overflow: "hidden",
              }}
            >
              <div
                aria-hidden
                style={{
                  position: "absolute",
                  left: "50%",
                  top: 0,
                  bottom: 0,
                  width: 1,
                  background: "var(--border-strong, var(--border))",
                }}
              />
              <div
                style={{
                  position: "absolute",
                  top: 2,
                  bottom: 2,
                  left: over ? "50%" : `${50 - mag}%`,
                  width: `${mag}%`,
                  background: over
                    ? "rgba(var(--overlay-rgb), 0.5)"
                    : "rgba(var(--overlay-rgb), 0.28)",
                  borderRadius: 2,
                }}
              />
            </div>
            <span
              className="rd-num"
              style={{
                width: 48,
                minWidth: 48,
                textAlign: "right",
                fontSize: "0.72rem",
                fontWeight: 700,
                color: "var(--text)",
                fontVariantNumeric: "tabular-nums",
              }}
            >
              {tilt >= 0 ? "+" : ""}
              {tilt.toFixed(2)}
            </span>
            {t.displayLabel && (
              <span
                style={{
                  width: 96,
                  minWidth: 96,
                  fontSize: "0.62rem",
                  color: "var(--muted)",
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                }}
                title={t.displayLabel}
              >
                {t.displayLabel}
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ─── RankedList — numbered rows (rankings, holders, opportunities) ────

export type RankedRow = {
  primary: string;       // e.g. ticker / name
  secondary?: string;    // e.g. sub-label
  value?: string;        // right-aligned value
  valueTone?: Tone;
  rank?: number;
  onClick?: () => void;
};

export function RankedList({ rows, max = 10 }: { rows: RankedRow[]; max?: number }) {
  const clean = (rows || []).filter((r) => r && r.primary).slice(0, max);
  if (clean.length === 0) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
      {clean.map((r, i) => (
        <div
          key={`${r.primary}-${i}`}
          role={r.onClick ? "button" : undefined}
          tabIndex={r.onClick ? 0 : undefined}
          onClick={r.onClick}
          onKeyDown={r.onClick ? (e) => { if (e.key === "Enter") r.onClick!(); } : undefined}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            padding: "4px 8px",
            borderRadius: 5,
            background: "var(--bg-inset)",
            border: "1px solid var(--border, rgba(255,255,255,0.05))",
            cursor: r.onClick ? "pointer" : "default",
          }}
        >
          {(r.rank ?? i + 1) != null && (
            <span
              className="rd-num"
              style={{ width: 18, minWidth: 18, fontSize: "0.66rem", color: "var(--muted)", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}
            >
              {r.rank ?? i + 1}
            </span>
          )}
          <span style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", gap: 0 }}>
            <span style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--text)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
              {r.primary}
            </span>
            {r.secondary && (
              <span style={{ fontSize: "0.66rem", color: "var(--muted)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                {r.secondary}
              </span>
            )}
          </span>
          {r.value != null && (
            <span
              className="rd-num"
              style={{ fontSize: "0.78rem", fontWeight: 700, color: TONE_COLOR[r.valueTone ?? "muted"], fontVariantNumeric: "tabular-nums" }}
            >
              {r.value}
            </span>
          )}
        </div>
      ))}
    </div>
  );
}

// ─── RiskFlagList — colored-dot bullet list ─────────────────────────

export type RiskFlag = { level?: string; category?: string; message?: string };

export function RiskFlagList({ flags }: { flags: RiskFlag[] }) {
  const clean = (flags || []).filter(Boolean);
  if (clean.length === 0) return null;
  return (
    <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 4 }}>
      {clean.map((f, i) => (
        <li
          key={i}
          style={{ display: "flex", gap: 6, alignItems: "flex-start", fontSize: "0.76rem", color: "var(--text)", lineHeight: 1.4 }}
        >
          <span
            aria-hidden
            style={{
              width: 8,
              minWidth: 8,
              height: 8,
              borderRadius: 4,
              background: FLAG_COLOR[f.level || ""] || TONE_COLOR.muted,
              marginTop: 6,
            }}
          />
          <span>{f.message || `${f.category || "flag"}`}</span>
        </li>
      ))}
    </ul>
  );
}

// ─── Chips — pill row (missing sectors, tags) ───────────────────────

export function Chips({ items }: { items: string[] }) {
  const clean = (items || []).filter(Boolean);
  if (clean.length === 0) return null;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
      {clean.map((s) => (
        <span
          key={s}
          style={{
            padding: "3px 10px",
            borderRadius: 16,
            fontSize: "0.74rem",
            color: "var(--muted)",
            border: "1px solid var(--border, rgba(255,255,255,0.10))",
            background: "var(--bg-inset)",
          }}
        >
          {s}
        </span>
      ))}
    </div>
  );
}

// ─── Humanize a snake_case label/value ──────────────────────────────

export function humanize(s: string): string {
  return String(s).replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

// ─── VerdictPill — view / rating / stance chip ──────────────────────

export function viewTone(v: string | null | undefined): Tone {
  const s = String(v || "").toUpperCase();
  if (/POSITIVE|BUY|BULL|STRONG|OUTPERFORM|OVERWEIGHT|KEEP|ATTRACTIVE|FAVORABLE/.test(s)) return "good";
  if (/NEGATIVE|SELL|BEAR|WEAK|UNDERPERFORM|UNDERWEIGHT|AVOID|EXIT|STRETCHED|UNFAVORABLE|PIVOT/.test(s)) return "bad";
  if (/REBALANCE|MIXED|NEUTRAL|HOLD/.test(s)) return "warn";
  return "muted";
}

export function VerdictPill({ label, tone }: { label: string; tone?: Tone }) {
  const t = tone ?? viewTone(label);
  const color = TONE_COLOR[t];
  return (
    <span
      style={{
        fontSize: "0.7rem",
        fontWeight: 700,
        letterSpacing: "0.04em",
        textTransform: "uppercase",
        color,
        border: `1px solid ${color === "var(--muted)" ? "var(--border)" : color}`,
        borderRadius: 5,
        padding: "2px 8px",
        whiteSpace: "nowrap",
      }}
    >
      {label}
    </span>
  );
}
