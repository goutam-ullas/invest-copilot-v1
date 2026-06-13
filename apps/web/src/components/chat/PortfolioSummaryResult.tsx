"use client";

/**
 * PortfolioSummaryResult — rich inline renderer for the
 * `portfolio_summary` tool result.
 *
 * Phase 8.1 follow-up (2026-05-15). Replaces the raw-JSON fallback
 * users were seeing when they clicked "View" on a portfolio_summary
 * tool row. The card distills the dense payload into four scannable
 * sections:
 *
 *   1. Performance — 1Y return, Sharpe, Max DD, Volatility (toned)
 *   2. Concentration — HHI + sector count + biggest sector
 *   3. Sector mix — top 8 sectors as a horizontal weight bar
 *   4. Risk flags — color-coded list (red / yellow / green)
 *
 * Less is more: we don't surface every field — the LLM's narrative
 * covers the rest. The card backs up the narration with visual proof.
 */

import React from "react";

type Tone = "good" | "warn" | "bad" | "muted";

const TONE_COLOR: Record<Tone, string> = {
  good: "var(--text)",
  // Color = needs attention: caution → amber, risk → red; good stays neutral-bold.
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--muted)",
};

const FLAG_COLOR: Record<string, string> = {
  red: "var(--tone-bad, #f87171)",
  yellow: "var(--text-2)",
  green: "var(--muted)",
};

export type PortfolioSummaryData = {
  type?: string;
  concentration?: {
    hhi?: number;
    sector_hhi?: number;
    sector_count?: number;
    biggest_position?: { symbol?: string; weight?: number };
  };
  sector_weights?: Array<{ sector: string; weight: number }>;
  missing_sectors?: string[];
  risk_flags?: Array<{
    level?: string;
    category?: string;
    message?: string;
  }>;
  performance?: {
    window?: string;
    total_return?: number;
    annualized_return?: number;
    sharpe_ratio?: number;
    sortino_ratio?: number;
    max_drawdown?: number;
    volatility?: number;
    beta?: number;
    alpha?: number;
  };
  performance_summary?: string;
  risk_analytics?: {
    portfolio_var_95?: number;
    portfolio_cvar_95?: number;
    diversification_ratio?: number;
  };
  composition?: {
    etf_count?: number;
    asset_class_weights?: Array<{ asset_class: string; weight: number }>;
  };
};

type Props = { data: PortfolioSummaryData };

// ─── Tone thresholds (same as glossary / PerformanceChart) ──────────

function toneSharpe(s: number): Tone {
  if (s >= 1.0) return "good";
  if (s >= 0.5) return "warn";
  return "bad";
}
function toneMaxDD(dd: number): Tone {
  if (dd >= -0.1) return "good";
  if (dd >= -0.2) return "warn";
  return "bad";
}
function toneVolatility(v: number): Tone {
  const pct = Math.abs(v) <= 1.5 ? v * 100 : v;
  if (pct < 15) return "good";
  if (pct < 25) return "warn";
  return "bad";
}
function toneReturn(r: number): Tone {
  return r >= 0 ? "good" : "bad";
}
function toneHHI(h: number): Tone {
  // Position-level HHI (0-1). <0.10 well-diversified, 0.10-0.25 moderate, >0.25 concentrated
  if (h < 0.10) return "good";
  if (h < 0.25) return "warn";
  return "bad";
}

// ─── Formatters ─────────────────────────────────────────────────────

function fmtPct(x: number | undefined | null, digits = 1, fallback = "—"): string {
  if (typeof x !== "number" || !Number.isFinite(x)) return fallback;
  // Heuristic: <=1.5 means fraction; else already in percent units.
  const pct = Math.abs(x) <= 1.5 ? x * 100 : x;
  const sign = pct >= 0 ? "+" : "";
  return `${sign}${pct.toFixed(digits)}%`;
}
function fmtScore(x: number | undefined | null, digits = 2): string {
  if (typeof x !== "number" || !Number.isFinite(x)) return "—";
  return x.toFixed(digits);
}
function fmtHHI(h: number | undefined | null): string {
  if (typeof h !== "number") return "—";
  // Some HHI values are 0-1 (decimal), some are 0-10000 (basis-point convention).
  // Normalize to decimal for the display.
  const decimal = h > 1 ? h / 10000 : h;
  return decimal.toFixed(2);
}

// ─── Renderer ───────────────────────────────────────────────────────

export function PortfolioSummaryResult({ data }: Props) {
  if (!data || typeof data !== "object") return null;

  const perf = data.performance || {};
  const conc = data.concentration || {};
  const sectorWeights = Array.isArray(data.sector_weights) ? data.sector_weights : [];
  const riskFlags = Array.isArray(data.risk_flags) ? data.risk_flags : [];
  const missingSectors = Array.isArray(data.missing_sectors) ? data.missing_sectors : [];

  // Pre-derive overall card tone — anchor color reflects the worst-of risk flags.
  const worstLevel = riskFlags.reduce<string>((worst, f) => {
    const order: Record<string, number> = { red: 0, yellow: 1, green: 2 };
    const cur = order[f.level || ""] ?? 3;
    const cur2 = order[worst] ?? 3;
    return cur < cur2 ? f.level || worst : worst;
  }, "green");
  const accentColor = worstLevel === "red" ? "var(--tone-bad, #f87171)" : "var(--border-strong, var(--border))";

  return (
    <div
      style={{
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: `3px solid ${accentColor}`,
        borderRadius: 8,
        padding: "10px 12px",
        display: "flex",
        flexDirection: "column",
        gap: 10,
      }}
    >
      <div
        style={{
          fontSize: "0.62rem",
          fontWeight: 800,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}
      >
        Portfolio summary
      </div>

      {/* ── Performance tile row ───────────────────────────── */}
      {(perf.total_return != null ||
        perf.sharpe_ratio != null ||
        perf.max_drawdown != null ||
        perf.volatility != null) && (
        <Section label={`Performance · ${perf.window || "1Y"}`}>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(90px, 1fr))",
              gap: 6,
            }}
          >
            {perf.total_return != null && (
              <MetricTile
                label="Return"
                value={fmtPct(perf.total_return)}
                tone={toneReturn(perf.total_return)}
              />
            )}
            {perf.sharpe_ratio != null && (
              <MetricTile
                label="Sharpe"
                value={fmtScore(perf.sharpe_ratio)}
                tone={toneSharpe(perf.sharpe_ratio)}
              />
            )}
            {perf.max_drawdown != null && (
              <MetricTile
                label="Max DD"
                value={fmtPct(perf.max_drawdown)}
                tone={toneMaxDD(perf.max_drawdown)}
              />
            )}
            {perf.volatility != null && (
              <MetricTile
                label="Volatility"
                value={fmtPct(perf.volatility)}
                tone={toneVolatility(perf.volatility)}
              />
            )}
            {perf.beta != null && (
              <MetricTile
                label="Beta"
                value={fmtScore(perf.beta)}
                tone={Math.abs(perf.beta - 1) < 0.2 ? "muted" : perf.beta > 1.2 ? "warn" : "good"}
              />
            )}
            {perf.alpha != null && (
              <MetricTile
                label="Alpha"
                value={fmtPct(perf.alpha)}
                tone={toneReturn(perf.alpha)}
              />
            )}
          </div>
        </Section>
      )}

      {/* ── Concentration ──────────────────────────────────── */}
      {(typeof conc.hhi === "number" || conc.biggest_position?.symbol) && (
        <Section label="Concentration">
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(90px, 1fr))",
              gap: 6,
            }}
          >
            {typeof conc.hhi === "number" && (
              <MetricTile
                label="HHI"
                value={fmtHHI(conc.hhi)}
                tone={toneHHI(conc.hhi > 1 ? conc.hhi / 10000 : conc.hhi)}
              />
            )}
            {typeof conc.sector_count === "number" && (
              <MetricTile
                label="Sectors"
                value={`${conc.sector_count}`}
                tone={conc.sector_count >= 8 ? "good" : conc.sector_count >= 5 ? "warn" : "bad"}
              />
            )}
            {conc.biggest_position?.symbol && typeof conc.biggest_position.weight === "number" && (
              <MetricTile
                label="Biggest pos"
                value={`${conc.biggest_position.symbol} ${(conc.biggest_position.weight * 100).toFixed(1)}%`}
                tone={
                  conc.biggest_position.weight > 0.25
                    ? "bad"
                    : conc.biggest_position.weight > 0.15
                    ? "warn"
                    : "good"
                }
              />
            )}
          </div>
        </Section>
      )}

      {/* ── Sector weights bar ─────────────────────────────── */}
      {sectorWeights.length > 0 && (
        <Section label="Sector mix · top 8">
          <SectorBar weights={sectorWeights} />
        </Section>
      )}

      {/* ── Risk flags ─────────────────────────────────────── */}
      {riskFlags.length > 0 && (
        <Section label={`Risk flags · ${riskFlags.length}`}>
          <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 4 }}>
            {riskFlags.map((f, i) => (
              <li
                key={i}
                style={{
                  display: "flex",
                  gap: 6,
                  alignItems: "flex-start",
                  fontSize: "0.76rem",
                  color: "var(--text)",
                  lineHeight: 1.4,
                }}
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
                <span>{f.message || `${f.category || "flag"}: (no message)`}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {/* ── Missing sectors chips ──────────────────────────── */}
      {missingSectors.length > 0 && (
        <Section label="Missing sectors">
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {missingSectors.map((s) => (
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
        </Section>
      )}

      {/* ── Performance plain-English summary (when present) ── */}
      {typeof data.performance_summary === "string" && data.performance_summary.trim() && (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--muted)",
            lineHeight: 1.55,
            paddingTop: 6,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
          }}
        >
          {data.performance_summary}
        </div>
      )}
    </div>
  );
}

// ─── Sub-components ─────────────────────────────────────────────────

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <div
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
      {children}
    </div>
  );
}

function MetricTile({ label, value, tone }: { label: string; value: string; tone: Tone }) {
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
        style={{
          fontSize: "0.88rem",
          fontWeight: 700,
          color: TONE_COLOR[tone],
          fontVariantNumeric: "tabular-nums",
        }}
      >
        {value}
      </div>
    </div>
  );
}

// Minimalist: a single neutral grayscale ramp (stepped opacity) instead of an
// 8-hue palette. --overlay-rgb flips per theme (light-on-dark / dark-on-light),
// so segments stay distinguishable in both modes without any standing color.
const SECTOR_COLORS = [
  "rgba(var(--overlay-rgb), 0.55)",
  "rgba(var(--overlay-rgb), 0.45)",
  "rgba(var(--overlay-rgb), 0.37)",
  "rgba(var(--overlay-rgb), 0.30)",
  "rgba(var(--overlay-rgb), 0.24)",
  "rgba(var(--overlay-rgb), 0.19)",
  "rgba(var(--overlay-rgb), 0.15)",
  "rgba(var(--overlay-rgb), 0.11)",
];

function SectorBar({ weights }: { weights: Array<{ sector: string; weight: number }> }) {
  const total = weights.reduce((s, w) => s + (w.weight || 0), 0) || 1;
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
        {weights.map((w, i) => {
          const pct = ((w.weight || 0) / total) * 100;
          if (pct < 0.5) return null;
          return (
            <div
              key={w.sector}
              title={`${w.sector} · ${pct.toFixed(1)}%`}
              style={{
                flexGrow: pct,
                flexBasis: 0,
                minWidth: 28,
                background: SECTOR_COLORS[i % SECTOR_COLORS.length],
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
              {pct >= 6 ? `${w.sector} ${pct.toFixed(0)}%` : ""}
            </div>
          );
        })}
      </div>
      {/* Legend: sectors that didn't fit a visible label */}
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
        {weights.map((w, i) => (
          <span key={w.sector} style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
            <span
              aria-hidden
              style={{
                width: 8,
                height: 8,
                borderRadius: 2,
                background: SECTOR_COLORS[i % SECTOR_COLORS.length],
              }}
            />
            {w.sector} {(((w.weight || 0) / total) * 100).toFixed(0)}%
          </span>
        ))}
      </div>
    </div>
  );
}
