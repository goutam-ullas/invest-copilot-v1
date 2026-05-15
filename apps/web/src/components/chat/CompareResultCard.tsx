"use client";

/**
 * CompareResultCard — symbol × dimension matrix produced by
 * `compare_symbols` fan-out.
 *
 * Phase 8.1 / Day 3 (2026-05-15). The backend tool runs per-symbol
 * research in parallel (one thread per symbol) and returns:
 *   {
 *     type: "compare_symbols",
 *     symbols: ["NVDA", "AMD", "AVGO"],
 *     dimensions: ["quality", "valuation"],
 *     per_symbol: {
 *       NVDA: { symbol: "NVDA", tools: { forensic_check: {...}, peer_comparison: {...} }},
 *       AMD:  { symbol: "AMD",  tools: { ... }},
 *       AVGO: { symbol: "AVGO", tools: { ... }}
 *     }
 *   }
 *
 * This card distills each (symbol, dimension) cell into 1-2 key
 * metrics + a good/warn/bad tone indicator, so the user can scan the
 * matrix and see at a glance which symbol leads on which dimension.
 */

import React from "react";

type Tone = "good" | "warn" | "bad" | "muted";

const TONE_COLOR: Record<Tone, string> = {
  good: "var(--tone-good, #4ade80)",
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--muted)",
};

type Dimension = "quality" | "valuation" | "momentum" | "risk";

const DIMENSION_LABEL: Record<Dimension, string> = {
  quality: "Quality",
  valuation: "Valuation",
  momentum: "Momentum",
  risk: "Risk",
};

export type CompareResult = {
  type?: string;
  symbols?: string[];
  dimensions?: string[];
  per_symbol?: Record<
    string,
    {
      symbol?: string;
      tools?: Record<string, any>;
      error?: string;
    }
  >;
  error?: string;
};

type Props = {
  data: CompareResult;
  onOpenResearch?: (symbol: string) => void;
};

// ─── Cell shape ─────────────────────────────────────────────────────

type CellMetric = { label: string; value: string; tone: Tone };

function fmtPct(x: number | null | undefined, digits = 1): string {
  if (typeof x !== "number" || !Number.isFinite(x)) return "—";
  const pct = Math.abs(x) <= 1.5 ? x * 100 : x;
  return `${pct.toFixed(digits)}%`;
}

function fmtMultiple(x: number | null | undefined, digits = 1): string {
  if (typeof x !== "number" || !Number.isFinite(x)) return "—";
  return `${x.toFixed(digits)}×`;
}

function fmtScore(x: number | null | undefined, digits = 1): string {
  if (typeof x !== "number" || !Number.isFinite(x)) return "—";
  return x.toFixed(digits);
}

// Per-dimension distillation: pluck the 1-2 most decision-useful
// metrics from the tool results and apply standard thresholds.
function distillCell(
  dim: Dimension,
  tools: Record<string, any> | undefined,
): CellMetric[] {
  if (!tools || typeof tools !== "object") return [];

  if (dim === "quality") {
    const forensic = tools.forensic_check?.signals || {};
    const out: CellMetric[] = [];
    if (typeof forensic.piotroski_f === "number") {
      const f = forensic.piotroski_f;
      const tone: Tone = f >= 7 ? "good" : f >= 4 ? "warn" : "bad";
      out.push({ label: "Piotroski", value: `${f}/9`, tone });
    }
    if (typeof forensic.beneish_m === "number") {
      const flagged = forensic.beneish_flag === true;
      out.push({
        label: "Beneish",
        value: forensic.beneish_m.toFixed(2),
        tone: flagged ? "bad" : "good",
      });
    }
    return out.slice(0, 2);
  }

  if (dim === "valuation") {
    // valuation_deep_dive output shape varies — try common locations.
    const dd = tools.valuation_deep_dive || {};
    const summary = dd.summary || dd.valuation || {};
    const fwdPe = summary.pe_fwd ?? summary.forward_pe ?? dd.pe_fwd;
    const evEbitda = summary.ev_ebitda ?? dd.ev_ebitda;
    const out: CellMetric[] = [];
    if (typeof fwdPe === "number") {
      const tone: Tone = fwdPe < 15 ? "good" : fwdPe < 25 ? "warn" : "bad";
      out.push({ label: "Fwd P/E", value: fmtMultiple(fwdPe), tone });
    }
    if (typeof evEbitda === "number") {
      const tone: Tone = evEbitda < 12 ? "good" : evEbitda < 20 ? "warn" : "bad";
      out.push({ label: "EV/EBITDA", value: fmtMultiple(evEbitda), tone });
    }
    return out.slice(0, 2);
  }

  if (dim === "momentum") {
    const em = tools.estimate_momentum || {};
    const revisions = em.revisions ?? em.eps_revisions_pct ?? em.revision_pct;
    const ret6m = em.ret_6m ?? em.price_momentum_6m ?? em.return_6m;
    const out: CellMetric[] = [];
    if (typeof revisions === "number") {
      const tone: Tone = revisions > 2 ? "good" : revisions > -2 ? "muted" : "bad";
      out.push({ label: "EPS revs", value: fmtPct(revisions), tone });
    }
    if (typeof ret6m === "number") {
      const tone: Tone = ret6m > 10 ? "good" : ret6m > -5 ? "muted" : "bad";
      out.push({ label: "6m return", value: fmtPct(ret6m), tone });
    }
    return out.slice(0, 2);
  }

  if (dim === "risk") {
    const forensic = tools.forensic_check?.signals || {};
    const out: CellMetric[] = [];
    if (typeof forensic.altman_z === "number") {
      const z = forensic.altman_z;
      const tone: Tone = z >= 3 ? "good" : z >= 1.8 ? "warn" : "bad";
      out.push({ label: "Altman Z", value: fmtScore(z, 2), tone });
    }
    if (typeof forensic.beneish_m === "number") {
      const flagged = forensic.beneish_flag === true;
      out.push({ label: "Beneish", value: forensic.beneish_m.toFixed(2), tone: flagged ? "bad" : "good" });
    }
    return out.slice(0, 2);
  }

  return [];
}

// ─── Renderer ────────────────────────────────────────────────────────

export function CompareResultCard({ data, onOpenResearch }: Props) {
  if (!data || data.error) {
    return (
      <div style={errorStyle}>
        Compare failed{data?.error ? `: ${data.error}` : ""}.
      </div>
    );
  }
  const symbols = Array.isArray(data.symbols) ? data.symbols : [];
  const dimensions = (Array.isArray(data.dimensions)
    ? data.dimensions.filter((d): d is Dimension =>
        ["quality", "valuation", "momentum", "risk"].includes(d as string),
      )
    : []) as Dimension[];
  const perSymbol = data.per_symbol || {};

  if (symbols.length < 2 || dimensions.length === 0) {
    return (
      <div style={errorStyle}>
        Compare needs ≥2 symbols and ≥1 dimension.
      </div>
    );
  }

  return (
    <div
      style={{
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: "3px solid var(--accent, #1A8FD4)",
        borderRadius: 8,
        padding: "12px 14px",
        display: "flex",
        flexDirection: "column",
        gap: 10,
        overflowX: "auto",
      }}
    >
      <div style={headerLabelStyle}>
        Comparison · {symbols.length} symbols × {dimensions.length} dimension
        {dimensions.length === 1 ? "" : "s"}
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: `minmax(80px, max-content) repeat(${dimensions.length}, minmax(140px, 1fr))`,
          gap: 6,
          fontSize: "0.78rem",
        }}
      >
        {/* Header row */}
        <div style={cornerStyle} />
        {dimensions.map((dim) => (
          <div key={dim} style={dimHeaderStyle}>
            {DIMENSION_LABEL[dim]}
          </div>
        ))}

        {/* Body rows: one per symbol */}
        {symbols.map((sym) => {
          const row = perSymbol[sym];
          const tools = row?.tools;
          const errored = !!row?.error;
          return (
            <React.Fragment key={sym}>
              <button
                type="button"
                onClick={onOpenResearch ? () => onOpenResearch(sym) : undefined}
                disabled={!onOpenResearch}
                style={{
                  ...symbolCellStyle,
                  cursor: onOpenResearch ? "pointer" : "default",
                  color: onOpenResearch ? "var(--accent, #1A8FD4)" : "var(--text)",
                  textDecoration: onOpenResearch ? "underline" : "none",
                  textUnderlineOffset: 2,
                  textDecorationColor: "rgba(26,143,212,0.4)",
                }}
              >
                {sym}
              </button>
              {dimensions.map((dim) => {
                if (errored) {
                  return (
                    <div key={dim} style={mutedCellStyle}>
                      —
                    </div>
                  );
                }
                const metrics = distillCell(dim, tools);
                if (metrics.length === 0) {
                  return (
                    <div key={dim} style={mutedCellStyle}>
                      <span style={{ fontSize: "0.7rem", fontStyle: "italic" }}>
                        no data
                      </span>
                    </div>
                  );
                }
                return (
                  <div key={dim} style={cellStyle}>
                    {metrics.map((m, i) => (
                      <div
                        key={i}
                        style={{
                          display: "flex",
                          alignItems: "baseline",
                          justifyContent: "space-between",
                          gap: 6,
                        }}
                      >
                        <span
                          style={{
                            fontSize: "0.66rem",
                            color: "var(--muted)",
                            textTransform: "uppercase",
                            letterSpacing: "0.04em",
                            fontWeight: 600,
                          }}
                        >
                          {m.label}
                        </span>
                        <span
                          style={{
                            fontSize: "0.84rem",
                            fontWeight: 700,
                            color: TONE_COLOR[m.tone],
                            fontVariantNumeric: "tabular-nums",
                          }}
                        >
                          {m.value}
                        </span>
                      </div>
                    ))}
                  </div>
                );
              })}
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
}

// ─── Styles ─────────────────────────────────────────────────────────

const headerLabelStyle: React.CSSProperties = {
  fontSize: "0.62rem",
  fontWeight: 800,
  letterSpacing: "0.08em",
  textTransform: "uppercase",
  color: "var(--muted)",
};

const cornerStyle: React.CSSProperties = {
  background: "transparent",
};

const dimHeaderStyle: React.CSSProperties = {
  fontSize: "0.66rem",
  fontWeight: 700,
  letterSpacing: "0.06em",
  textTransform: "uppercase",
  color: "var(--muted)",
  padding: "4px 6px",
};

const symbolCellStyle: React.CSSProperties = {
  background: "rgba(255,255,255,0.025)",
  border: "1px solid var(--border, rgba(255,255,255,0.06))",
  borderRadius: 6,
  padding: "6px 8px",
  fontSize: "0.86rem",
  fontWeight: 700,
  fontFamily: "inherit",
  textAlign: "left",
};

const cellStyle: React.CSSProperties = {
  background: "rgba(255,255,255,0.025)",
  border: "1px solid var(--border, rgba(255,255,255,0.06))",
  borderRadius: 6,
  padding: "6px 8px",
  display: "flex",
  flexDirection: "column",
  gap: 3,
};

const mutedCellStyle: React.CSSProperties = {
  ...cellStyle,
  color: "var(--muted)",
  alignItems: "center",
  justifyContent: "center",
};

const errorStyle: React.CSSProperties = {
  fontSize: "0.78rem",
  color: "var(--muted)",
  padding: "8px 10px",
  background: "rgba(255,255,255,0.02)",
  border: "1px solid var(--border, rgba(255,255,255,0.06))",
  borderRadius: 6,
  fontStyle: "italic",
};
