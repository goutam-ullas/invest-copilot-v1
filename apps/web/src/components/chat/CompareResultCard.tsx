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
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

type Tone = "good" | "warn" | "bad" | "muted";

const TONE_COLOR: Record<Tone, string> = {
  good: "var(--text)",
  // Color signals "needs attention": caution → amber, genuine risk → red.
  // A strong score stays neutral-bold (no green christmas-tree).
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

type CellMetric = { label: string; value: string; tone: Tone; term?: GlossaryTerm };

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

// valuation_deep_dive returns several multiples as numeric STRINGS
// (e.g. fundamentals.pe_fwd = "45.17"). Coerce string|number → finite
// number, else null — so a `typeof === "number"` gate doesn't reject them.
function numify(x: unknown): number | null {
  if (typeof x === "number") return Number.isFinite(x) ? x : null;
  if (typeof x === "string" && x.trim() !== "") {
    const n = Number(x);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function fmtSignedPct(x: number, digits = 0): string {
  return `${x > 0 ? "+" : ""}${x.toFixed(digits)}%`;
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
      out.push({ label: "Financial strength", value: `${f}/9`, tone, term: "piotroski_f" });
    }
    if (typeof forensic.beneish_m === "number") {
      const flagged = forensic.beneish_flag === true;
      out.push({
        label: "Accounting",
        value: flagged ? "Flagged" : "Clean",
        tone: flagged ? "bad" : "good",
        term: "beneish_m",
      });
    }
    return out.slice(0, 2);
  }

  if (dim === "valuation") {
    // valuation_deep_dive returns `fundamentals` (pe_fwd/ev_ebitda/ps_fwd as
    // numeric strings), `target_range` (analyst expected/base fair value), and
    // `price_snapshot` (live price). Lead with upside-to-fair-value — the
    // verdict-relevant number — then the multiples (neutral; absolute levels
    // are sector-relative, so we don't red-flag a high-growth P/E).
    const dd = tools.valuation_deep_dive || {};
    const fund = dd.fundamentals || {};
    const snap = dd.price_snapshot || {};
    const tr = dd.target_range || {};
    const summary = dd.summary || dd.valuation || {}; // legacy fallback
    const out: CellMetric[] = [];

    const price = numify(snap.price ?? fund.price);
    const fair = numify(tr.expected ?? tr.target_base);
    if (price && fair && price > 0) {
      const upside = (fair / price - 1) * 100;
      // Downside to Dawo's fair value is a genuine valuation caution.
      const tone: Tone = upside >= -5 ? "good" : upside >= -20 ? "warn" : "bad";
      out.push({ label: "Upside to fair value", value: fmtSignedPct(upside), tone });
    }

    const fwdPe = numify(fund.pe_fwd ?? summary.pe_fwd ?? summary.forward_pe ?? dd.pe_fwd);
    if (fwdPe && fwdPe > 0) {
      out.push({ label: "Fwd P/E", value: fmtMultiple(fwdPe), tone: "good", term: "pe_fwd" });
    }
    const evEbitda = numify(fund.ev_ebitda ?? summary.ev_ebitda ?? dd.ev_ebitda);
    if (evEbitda && evEbitda > 0) {
      out.push({ label: "EV/EBITDA", value: fmtMultiple(evEbitda), tone: "good", term: "ev_ebitda" });
    }
    return out.slice(0, 3);
  }

  if (dim === "momentum") {
    // estimate_momentum is a portfolio-level tool (returns `holdings`), so
    // per-symbol momentum is derived from valuation_deep_dive's price_snapshot
    // — where the price sits in its 52-week range, the cleanest per-symbol
    // momentum signal we have. Prefer real trailing-return fields if present.
    const em = tools.estimate_momentum || {};
    const dd = tools.valuation_deep_dive || {};
    const snap = dd.price_snapshot || {};
    const out: CellMetric[] = [];

    const ret6m = numify(em.ret_6m ?? em.price_momentum_6m ?? em.return_6m);
    if (ret6m != null) {
      const tone: Tone = ret6m > 10 ? "good" : ret6m > -5 ? "muted" : "bad";
      out.push({ label: "6-mo return", value: fmtPct(ret6m), tone });
    }

    const price = numify(snap.price);
    const lo = numify(snap["52w_low"]);
    const hi = numify(snap["52w_high"]);
    if (price != null && lo != null && hi != null && hi > lo) {
      const pos = ((price - lo) / (hi - lo)) * 100;
      // Near 52-wk highs = strong trend; near lows = weak. Caution, not risk.
      const tone: Tone = pos >= 50 ? "good" : pos >= 25 ? "muted" : "warn";
      out.push({ label: "52-wk range", value: `${pos.toFixed(0)}%`, tone });
      const offHigh = (price / hi - 1) * 100;
      out.push({ label: "Off 52-wk high", value: fmtSignedPct(offHigh), tone: "good" });
    }
    return out.slice(0, 3);
  }

  if (dim === "risk") {
    const forensic = tools.forensic_check?.signals || {};
    const out: CellMetric[] = [];
    if (typeof forensic.altman_z === "number") {
      const z = forensic.altman_z;
      const tone: Tone = z >= 3 ? "good" : z >= 1.8 ? "warn" : "bad";
      out.push({ label: "Bankruptcy risk", value: fmtScore(z, 2), tone, term: "altman_z" });
    }
    if (typeof forensic.beneish_m === "number") {
      const flagged = forensic.beneish_flag === true;
      out.push({ label: "Accounting", value: flagged ? "Flagged" : "Clean", tone: flagged ? "bad" : "good", term: "beneish_m" });
    }
    return out.slice(0, 2);
  }

  return [];
}

// ─── Verdict synthesis ──────────────────────────────────────────────
// Pick the leading symbol per dimension so the user gets a one-line
// "who wins what" before scanning the matrix. Higher is better on every
// dimension except valuation, where a lower forward P/E is cheaper.
const DIM_LEADER_PHRASE: Record<Dimension, string> = {
  quality: "quality",
  valuation: "value",
  momentum: "momentum",
  risk: "balance-sheet safety",
};

function dimScalar(dim: Dimension, tools: Record<string, any> | undefined): { value: number; lowerIsBetter: boolean } | null {
  if (!tools) return null;
  if (dim === "quality") {
    const f = tools.forensic_check?.signals?.piotroski_f;
    return typeof f === "number" ? { value: f, lowerIsBetter: false } : null;
  }
  if (dim === "valuation") {
    // Leads on value = most upside to fair value (higher is better). Fall
    // back to the cheapest forward P/E when no target range is available.
    const dd = tools.valuation_deep_dive || {};
    const snap = dd.price_snapshot || {};
    const tr = dd.target_range || {};
    const price = numify(snap.price ?? dd.fundamentals?.price);
    const fair = numify(tr.expected ?? tr.target_base);
    if (price != null && fair != null && price > 0) {
      return { value: fair / price - 1, lowerIsBetter: false };
    }
    const summary = dd.summary || dd.valuation || {};
    const pe = numify(dd.fundamentals?.pe_fwd ?? summary.pe_fwd ?? summary.forward_pe ?? dd.pe_fwd);
    return pe != null && pe > 0 ? { value: pe, lowerIsBetter: true } : null;
  }
  if (dim === "momentum") {
    const em = tools.estimate_momentum || {};
    const ret6m = numify(em.ret_6m ?? em.price_momentum_6m ?? em.return_6m);
    if (ret6m != null) return { value: ret6m, lowerIsBetter: false };
    const snap = (tools.valuation_deep_dive || {}).price_snapshot || {};
    const price = numify(snap.price), lo = numify(snap["52w_low"]), hi = numify(snap["52w_high"]);
    if (price != null && lo != null && hi != null && hi > lo) {
      return { value: (price - lo) / (hi - lo), lowerIsBetter: false };
    }
    return null;
  }
  if (dim === "risk") {
    const z = tools.forensic_check?.signals?.altman_z;
    return typeof z === "number" ? { value: z, lowerIsBetter: false } : null;
  }
  return null;
}

function buildCompareVerdict(
  symbols: string[],
  dimensions: Dimension[],
  perSymbol: Record<string, { tools?: Record<string, any>; error?: string }>,
): string | null {
  // For each dimension, find the leading symbol.
  const leaderByDim = new Map<Dimension, string>();
  for (const dim of dimensions) {
    let best: { sym: string; value: number; lowerIsBetter: boolean } | null = null;
    for (const sym of symbols) {
      const row = perSymbol[sym];
      if (row?.error) continue;
      const s = dimScalar(dim, row?.tools);
      if (!s) continue;
      if (
        !best ||
        (s.lowerIsBetter ? s.value < best.value : s.value > best.value)
      ) {
        best = { sym, value: s.value, lowerIsBetter: s.lowerIsBetter };
      }
    }
    if (best) leaderByDim.set(dim, best.sym);
  }
  if (leaderByDim.size === 0) return null;

  // Group dimensions by their leading symbol → "NVDA leads on quality & momentum".
  const dimsBySym = new Map<string, Dimension[]>();
  for (const [dim, sym] of leaderByDim) {
    const arr = dimsBySym.get(sym) || [];
    arr.push(dim);
    dimsBySym.set(sym, arr);
  }
  const fragments: string[] = [];
  for (const [sym, dims] of dimsBySym) {
    const phrases = dims.map((d) => DIM_LEADER_PHRASE[d]);
    const joined =
      phrases.length === 1 ? phrases[0]
      : phrases.length === 2 ? `${phrases[0]} & ${phrases[1]}`
      : `${phrases.slice(0, -1).join(", ")} & ${phrases[phrases.length - 1]}`;
    fragments.push(`${sym} leads on ${joined}`);
  }
  return fragments.join(" · ") + ".";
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

  const verdict = buildCompareVerdict(symbols, dimensions, perSymbol);

  return (
    <div
      style={{
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: "3px solid var(--border-strong, var(--border))",
        borderRadius: 8,
        padding: "10px 12px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
        overflowX: "auto",
      }}
    >
      <div style={headerLabelStyle}>
        Comparison · {symbols.length} symbols × {dimensions.length} dimension
        {dimensions.length === 1 ? "" : "s"}
      </div>

      {/* Verdict-first band — plain-English "who leads on what" before the
          metric matrix, so a non-expert gets the takeaway at a glance. */}
      {verdict && (
        <div
          style={{
            fontSize: "0.82rem",
            fontWeight: 600,
            color: "var(--text)",
            lineHeight: 1.4,
            padding: "6px 8px",
            background: "var(--bg-inset)",
            border: "1px solid var(--border-soft, var(--border))",
            borderRadius: 6,
          }}
        >
          {verdict}
        </div>
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: `minmax(60px, max-content) repeat(${dimensions.length}, minmax(105px, 1fr))`,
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
                  color: "var(--text)",
                  textDecoration: onOpenResearch ? "underline" : "none",
                  textUnderlineOffset: 2,
                  textDecorationColor: "var(--border-strong, var(--border))",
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
                            letterSpacing: "0.02em",
                            fontWeight: 600,
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 2,
                          }}
                        >
                          {m.label}
                          {m.term && <Jargon term={m.term} iconOnly />}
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
  background: "var(--bg-inset)",
  border: "1px solid var(--border, rgba(255,255,255,0.06))",
  borderRadius: 6,
  padding: "4px 6px",
  fontSize: "0.82rem",
  fontWeight: 700,
  fontFamily: "inherit",
  textAlign: "left",
};

const cellStyle: React.CSSProperties = {
  background: "var(--bg-inset)",
  border: "1px solid var(--border, rgba(255,255,255,0.06))",
  borderRadius: 6,
  padding: "4px 6px",
  display: "flex",
  flexDirection: "column",
  gap: 2,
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
  background: "var(--bg-inset)",
  border: "1px solid var(--border, rgba(255,255,255,0.06))",
  borderRadius: 6,
  fontStyle: "italic",
};
