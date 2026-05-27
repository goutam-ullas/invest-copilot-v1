"use client";

/**
 * ScenarioCard — 2026-05-15.
 *
 * Single bull/base/bear card for the Scenarios tab walkthrough. Owns
 * everything the user needs to mentally complete that scenario's
 * story in one place:
 *
 *   1. Header   — kind label + blended price + probability + delta vs current
 *   2. Catalyst — what triggers this scenario (from per_scenario_assumptions)
 *   3. Assumptions — growth + multiple + WACC + margin (compact key/value)
 *   4. Supporting cases — bull/bear narrative bullets filtered to this
 *      scenario (titles + bodies + optional filing citations)
 *   5. Method prices — DCF / Forward P/E / Peer / Consensus per-scenario
 *      prices in a 4-cell grid (when scenario_detail provides them)
 *   6. "What changes this" — for bull: "strengthens if"; for bear:
 *      "triggers if"; for base: "holds while" (uses catalyst + variant
 *      perception / caveats as context)
 *
 * Each non-header section degrades gracefully when its source data is
 * missing (pre-Phase-7.5 rows, ETFs, low-coverage names). Header always
 * renders so the user sees the price + probability even when reasoning
 * is sparse.
 *
 * Composes existing primitives: RichText (URL/markdown linkification),
 * CitationPill (filing-evidence pills), Jargon (acronym tooltips).
 */

import React, { useState } from "react";
import { RichText } from "@/components/shared/RichText";
import { Jargon } from "@/components/shared/Jargon";
import { CitationPill } from "../shared/CitationPill";
import type { BullBearCase } from "../thesis/BullBearEvidence";
import type {
  ScenarioAssumptions,
  PerScenarioMethodPriceMap,
} from "@/lib/symbolTypes";
import {
  type ScenarioKind,
  SCENARIO_LABEL,
  SCENARIO_TONE,
  SCENARIO_TINT,
  SCENARIO_DOT,
} from "./scenarioFilters";

const METHOD_LABEL: Record<string, string> = {
  dcf: "DCF",
  forward_pe: "Fwd P/E",
  peer: "Peer",
  consensus_pt: "Sell-side",
  consensus: "Sell-side",
};

// 2026-05-15 — every method now has a Jargon entry so users can hover
// the (?) on any method label and learn what it does.
const METHOD_JARGON: Record<string, string> = {
  dcf: "dcf",
  forward_pe: "pe_fwd",
  peer: "peer_multiples_method",
  consensus_pt: "sell_side_target",
  consensus: "sell_side_target",
};

export type ScenarioCardProps = {
  kind: ScenarioKind;
  blendedPrice: number | null;
  probability: number | null;
  currentPrice: number | null;
  assumptions: ScenarioAssumptions | null;
  methodPrices: PerScenarioMethodPriceMap | null;
  supportingCases: BullBearCase[];
  /** "Holds while" / "Strengthens if" / "Triggers if" — derived
   *  upstream from catalyst + variant_perception + caveats. */
  conditionsLabel: string;
  conditionsText: string | null;
  /** Optional: caveats list relevant to this scenario (rendered only
   *  on the bear card under "Triggers if" so users see what would
   *  materially weaken the thesis). */
  caveatBullets?: string[];
  /** When true, the card starts expanded. The Base card is expanded
   *  by default; Bull + Bear start collapsed for fast scannability. */
  defaultExpanded?: boolean;
};

export function ScenarioCard({
  kind,
  blendedPrice,
  probability,
  currentPrice,
  assumptions,
  methodPrices,
  supportingCases,
  conditionsLabel,
  conditionsText,
  caveatBullets,
  defaultExpanded = false,
}: ScenarioCardProps) {
  const [expanded, setExpanded] = useState<boolean>(defaultExpanded);

  const tone = SCENARIO_TONE[kind];
  const tint = SCENARIO_TINT[kind];
  const label = SCENARIO_LABEL[kind];
  const dot = SCENARIO_DOT[kind];

  // Delta vs current price for the header.
  const deltaPct: number | null =
    typeof blendedPrice === "number" && typeof currentPrice === "number" && currentPrice > 0
      ? ((blendedPrice - currentPrice) / currentPrice) * 100
      : null;

  // Compose the assumption KV pairs so the card stays declarative.
  const assumptionItems = assumptions ? buildAssumptionItems(assumptions) : [];
  const methodCells = methodPrices ? buildMethodCells(methodPrices) : [];
  const hasReasoning =
    !!assumptions?.catalyst ||
    !!assumptions?.rationale ||
    assumptionItems.length > 0 ||
    methodCells.length > 0 ||
    supportingCases.length > 0 ||
    !!conditionsText;

  return (
    <div
      style={{
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: `3px solid ${tone}`,
        borderRadius: 10,
        overflow: "hidden",
      }}
    >
      {/* ── Header ──────────────────────────────────────────── */}
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        style={{
          width: "100%",
          background: tint,
          border: "none",
          padding: "12px 16px",
          display: "flex",
          alignItems: "center",
          gap: 12,
          cursor: hasReasoning ? "pointer" : "default",
          fontFamily: "inherit",
          color: "var(--text)",
          textAlign: "left",
        }}
      >
        <span
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            fontSize: "0.72rem",
            fontWeight: 800,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            color: tone,
          }}
        >
          <span aria-hidden="true">{dot}</span>
          {label}
        </span>

        <span
          style={{
            fontSize: "1.1rem",
            fontWeight: 700,
            color: "var(--text)",
            fontVariantNumeric: "tabular-nums",
          }}
        >
          {typeof blendedPrice === "number" ? `$${blendedPrice.toFixed(2)}` : "—"}
        </span>

        {typeof probability === "number" && (
          <span
            style={{
              fontSize: "0.72rem",
              color: "var(--muted)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {Math.round(probability * 100)}% prob
          </span>
        )}

        {typeof deltaPct === "number" && (
          <span
            style={{
              marginLeft: "auto",
              fontSize: "0.76rem",
              fontWeight: 600,
              color: deltaPct >= 0 ? "var(--tone-good)" : "var(--tone-bad)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {deltaPct >= 0 ? "+" : ""}
            {deltaPct.toFixed(1)}%
          </span>
        )}

        {hasReasoning && (
          <span
            aria-hidden="true"
            style={{
              marginLeft: typeof deltaPct === "number" ? 8 : "auto",
              fontSize: "0.8rem",
              color: "var(--muted)",
              transition: "transform 0.15s",
              transform: expanded ? "rotate(180deg)" : "rotate(0deg)",
              display: "inline-block",
            }}
          >
            ▾
          </span>
        )}
      </button>

      {/* ── Expanded body ───────────────────────────────────── */}
      {expanded && hasReasoning && (
        <div style={{ padding: "14px 16px", display: "flex", flexDirection: "column", gap: 14 }}>
          {/* Catalyst */}
          {assumptions?.catalyst && (
            <ScenarioRow label="Catalyst">
              <RichText text={assumptions.catalyst} />
            </ScenarioRow>
          )}

          {/* Assumptions (compact key/value grid) */}
          {assumptionItems.length > 0 && (
            <ScenarioRow label="Assumptions">
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
                  gap: 8,
                }}
              >
                {assumptionItems.map((it, i) => (
                  <div key={i} style={kvCellStyle}>
                    <div style={{ ...kvLabelStyle, display: "inline-flex", alignItems: "center", gap: 4 }}>
                      {it.jargon ? (
                        <Jargon term={it.jargon as any} label={it.label} />
                      ) : (
                        it.label
                      )}
                    </div>
                    <div style={kvValueStyle}>{it.value}</div>
                  </div>
                ))}
              </div>
            </ScenarioRow>
          )}

          {/* Rationale (when present and not redundant with catalyst) */}
          {assumptions?.rationale && assumptions.rationale !== assumptions?.catalyst && (
            <ScenarioRow label="Why these assumptions">
              <div style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.55 }}>
                <RichText text={assumptions.rationale} />
              </div>
            </ScenarioRow>
          )}

          {/* Evidence & independence — where this scenario's assumptions come
              from + whether they rest on independent (not just company-
              reported) sources. Degrades gracefully on pre-Phase-2 rows. */}
          {(((assumptions?.evidence_resolved?.length ?? 0) > 0) ||
            ((assumptions?.independence?.classified ?? 0) > 0)) && (
            <ScenarioRow label="Evidence & independence">
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {(assumptions?.independence?.classified ?? 0) > 0 && (
                  <div style={{ fontSize: "0.78rem", lineHeight: 1.5 }}>
                    {assumptions?.independence?.has_independent ? (
                      <span style={{ color: "var(--text)" }}>
                        {Math.round((assumptions?.independence?.independence_ratio || 0) * 100)}%
                        {" "}independent / market-derived
                      </span>
                    ) : (
                      <span style={{ color: "#c79a2e" }}>
                        ⚠ No independent corroboration — rests on company-reported / model evidence
                      </span>
                    )}
                  </div>
                )}
                {/* Advisory valuation-consistency: flag wide method dispersion
                    or a sell-side PT that drifts from the scenario's own work. */}
                {assumptions?.numeric_consistency?.status === "review" &&
                  (assumptions.numeric_consistency.flags?.length ?? 0) > 0 && (
                    <div style={{ fontSize: "0.76rem", color: "#c79a2e", lineHeight: 1.45 }}>
                      {assumptions.numeric_consistency.flags!.map((f, i) => (
                        <div key={i}>⚠ {f}</div>
                      ))}
                    </div>
                  )}
                {assumptions?.numeric_consistency?.status === "consistent" && (
                  <div style={{ fontSize: "0.76rem", color: "var(--tone-good, #3fae6e)" }}>
                    ✓ Valuation methods agree for this scenario
                  </div>
                )}
                {(assumptions?.evidence_resolved?.length ?? 0) > 0 && (
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {assumptions!.evidence_resolved!.map((ev, i) => {
                      // Show the DESCRIPTIVE source name (source_line), stripped
                      // of the verbose "· Accession … · filed …" suffix — not the
                      // generic provenance class. Unclassified citations cite no
                      // named source, so show the raw figure/claim itself.
                      const isUnclassified = ev.provenance === "unclassified";
                      const named = (ev.source_line || "").split(" · ")[0].trim();
                      const label = isUnclassified
                        ? (ev.citation || "note").slice(0, 56)
                        : (named || ev.provenance_label || "source");
                      return (
                        <CitationPill
                          key={i}
                          label={label}
                          tooltip={`${ev.provenance_label ? ev.provenance_label + " · " : ""}${ev.source_line}${ev.source_tier ? ` · ${String(ev.source_tier).replace(/_/g, " ")}` : ""}${ev.citation ? ` — cited: ${ev.citation}` : ""}`}
                          url={ev.source_url || null}
                          compact
                        />
                      );
                    })}
                  </div>
                )}
              </div>
            </ScenarioRow>
          )}

          {/* Supporting cases */}
          {supportingCases.length > 0 && (
            <ScenarioRow label={`Supporting · ${supportingCases.length}`}>
              <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: 10 }}>
                {supportingCases.map((c, i) => (
                  <li key={i} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                    {c.title && (
                      <div style={{ fontSize: "0.86rem", fontWeight: 600, color: "var(--text)" }}>
                        <RichText text={c.title} />
                      </div>
                    )}
                    {c.body && (
                      <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.5 }}>
                        <RichText text={c.body} />
                      </div>
                    )}
                    {(c.peer_analog || c.source_line) && (
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 2 }}>
                        {c.peer_analog && (
                          <span style={peerAnalogStyle}>peer: {c.peer_analog}</span>
                        )}
                        {c.source_line && (
                          <CitationPill
                            label={c.category ? c.category.replace(/_/g, " ") : "filing"}
                            tooltip={c.source_line}
                            url={c.source_url || null}
                            tone={kind === "bull" ? "bull" : kind === "bear" ? "bear" : "default"}
                            compact
                          />
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </ScenarioRow>
          )}

          {/* Method prices grid */}
          {methodCells.length > 0 && (
            <ScenarioRow label="Method prices">
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: `repeat(${Math.min(methodCells.length, 4)}, minmax(0, 1fr))`,
                  gap: 6,
                }}
              >
                {methodCells.map((m) => (
                  <div key={m.key} style={methodCellStyle}>
                    <span style={methodLabelStyle}>
                      {METHOD_JARGON[m.key] ? (
                        <Jargon term={METHOD_JARGON[m.key] as any} label={m.label} />
                      ) : (
                        m.label
                      )}
                    </span>
                    <span style={methodValueStyle}>
                      {typeof m.price === "number" ? `$${m.price.toFixed(2)}` : "—"}
                    </span>
                  </div>
                ))}
              </div>
            </ScenarioRow>
          )}

          {/* What changes this scenario */}
          {(conditionsText || (caveatBullets && caveatBullets.length > 0)) && (
            <ScenarioRow label={conditionsLabel}>
              {conditionsText && (
                <div style={{ fontSize: "0.84rem", color: "var(--text)", lineHeight: 1.55 }}>
                  <RichText text={conditionsText} />
                </div>
              )}
              {caveatBullets && caveatBullets.length > 0 && (
                <ul style={{ listStyle: "none", padding: 0, margin: "6px 0 0", display: "flex", flexDirection: "column", gap: 4 }}>
                  {caveatBullets.map((c, i) => (
                    <li
                      key={i}
                      style={{
                        fontSize: "0.78rem",
                        color: "var(--muted)",
                        lineHeight: 1.5,
                        paddingLeft: 12,
                        position: "relative",
                      }}
                    >
                      <span
                        aria-hidden="true"
                        style={{ position: "absolute", left: 0, top: 8, width: 4, height: 4, borderRadius: 2, background: tone }}
                      />
                      <RichText text={c} />
                    </li>
                  ))}
                </ul>
              )}
            </ScenarioRow>
          )}
        </div>
      )}
    </div>
  );
}

// ─── Layout primitives ─────────────────────────────────────────────

function ScenarioRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div
        style={{
          fontSize: "0.58rem",
          fontWeight: 700,
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
        }}
      >
        {label}
      </div>
      {children}
    </div>
  );
}

const kvCellStyle: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 2,
  padding: "8px 10px",
  background: "rgba(255,255,255,0.025)",
  border: "1px solid var(--border, rgba(255,255,255,0.06))",
  borderRadius: 6,
};
const kvLabelStyle: React.CSSProperties = {
  fontSize: "0.6rem",
  color: "var(--muted)",
  textTransform: "uppercase",
  letterSpacing: "0.06em",
  fontWeight: 600,
};
const kvValueStyle: React.CSSProperties = {
  fontSize: "0.86rem",
  color: "var(--text)",
  fontWeight: 600,
  fontVariantNumeric: "tabular-nums",
};

const methodCellStyle: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 2,
  padding: "6px 8px",
  background: "rgba(255,255,255,0.02)",
  border: "1px solid var(--border, rgba(255,255,255,0.06))",
  borderRadius: 6,
  alignItems: "center",
};
const methodLabelStyle: React.CSSProperties = {
  fontSize: "0.62rem",
  color: "var(--muted)",
  textTransform: "uppercase",
  letterSpacing: "0.06em",
  fontWeight: 600,
};
const methodValueStyle: React.CSSProperties = {
  fontSize: "0.86rem",
  color: "var(--text)",
  fontWeight: 700,
  fontVariantNumeric: "tabular-nums",
};

const peerAnalogStyle: React.CSSProperties = {
  display: "inline-block",
  padding: "2px 7px",
  fontSize: "0.66rem",
  color: "var(--muted)",
  background: "rgba(255,255,255,0.04)",
  border: "1px solid var(--border, rgba(255,255,255,0.08))",
  borderRadius: 999,
};

// ─── Data shaping helpers ──────────────────────────────────────────

// 2026-05-15 — each assumption item now carries an optional `jargon`
// key (resolved against lib/glossary.ts) so the card can render a
// hoverable (?) icon next to every label. Users no longer need to
// guess what "Margin Y5" or "Terminal g" means.
type AssumptionItem = { label: string; value: string; jargon?: string };

function buildAssumptionItems(a: ScenarioAssumptions): AssumptionItem[] {
  const items: AssumptionItem[] = [];
  if (typeof a.growth_cagr === "number") {
    items.push({ label: "Growth", value: fmtPct(a.growth_cagr), jargon: "scenario_growth_cagr" });
  }
  if (typeof a.margin_y5 === "number") {
    items.push({ label: "Margin Y5", value: fmtPct(a.margin_y5), jargon: "scenario_margin_y5" });
  }
  if (a.forward_pe && typeof a.forward_pe.multiple === "number") {
    items.push({
      label: "Fwd P/E",
      value: `${a.forward_pe.multiple.toFixed(1)}×${a.forward_pe.mode === "custom" ? " [c]" : ""}`,
      jargon: "pe_fwd",
    });
  }
  if (a.peer_multiples && typeof a.peer_multiples.ev_ebitda_multiple === "number") {
    items.push({
      label: "Peer EV/EBITDA",
      value: `${a.peer_multiples.ev_ebitda_multiple.toFixed(1)}×${a.peer_multiples.mode === "custom" ? " [c]" : ""}`,
      jargon: "ev_ebitda",
    });
  }
  if (typeof a.wacc_risk_premium_bps === "number") {
    const bps = a.wacc_risk_premium_bps;
    items.push({
      label: "WACC premium",
      value: `${bps >= 0 ? "+" : ""}${bps}bps`,
      jargon: "scenario_wacc_premium",
    });
  }
  if (typeof a.terminal_growth === "number") {
    items.push({ label: "Terminal g", value: fmtPct(a.terminal_growth), jargon: "scenario_terminal_growth" });
  }
  if (a.optionality && typeof a.optionality.value_per_share === "number") {
    items.push({
      label: "Optionality",
      value: `+$${a.optionality.value_per_share.toFixed(2)}/sh`,
      jargon: "scenario_optionality",
    });
  }
  return items;
}

function buildMethodCells(m: PerScenarioMethodPriceMap): { key: string; label: string; price: number | null }[] {
  const cells: { key: string; label: string; price: number | null }[] = [];
  // Render in canonical order; skip keys without a numeric price.
  const order = ["dcf", "forward_pe", "peer", "consensus_pt", "consensus"];
  for (const k of order) {
    const v = m[k];
    if (typeof v === "number") {
      cells.push({ key: k, label: METHOD_LABEL[k] || k, price: v });
    }
  }
  return cells;
}

function fmtPct(x: number): string {
  // Backend sometimes emits 0.18 (fraction), sometimes 18 (percentage).
  // Guess: |x| <= 1.5 → fraction; else already a percentage.
  const pct = Math.abs(x) <= 1.5 ? x * 100 : x;
  return `${pct.toFixed(1)}%`;
}
