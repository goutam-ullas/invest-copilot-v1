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

import React, { useState, useCallback, useRef, useEffect } from "react";
import { RichText } from "@/components/shared/RichText";
import { Jargon } from "@/components/shared/Jargon";
import { humanizeConsistencyFlag } from "@/lib/format";
import { CitationPill } from "../shared/CitationPill";
import { CitedProse, type Citation } from "../thesis/CitedProse";
import { StatGrid } from "../system/StatGrid";
import { TYPE, RADIUS, SURFACE, tone as toneVar } from "../system/tokens";
import { prettifyEnum } from "../shared/labelFormat";
import type { BullBearCase } from "../thesis/bullBearTypes";
import type {
  ScenarioAssumptions,
  PerScenarioMethodPriceMap,
  ResolvedCitation,
} from "@/lib/symbolTypes";
import { EditableAssumption } from "./EditableAssumption";
import type { GlossaryTerm } from "@/lib/glossary";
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
  /** Symbol — scopes CitedProse anchor ids for inline [^E0xx] markers. */
  symbol?: string;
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
  defaultExpanded = true,
  symbol = "",
}: ScenarioCardProps) {
  const [expanded, setExpanded] = useState<boolean>(defaultExpanded);
  const [overrides, setOverrides] = useState<Record<string, number>>({});
  const [recalcPrice, setRecalcPrice] = useState<number | null>(null);
  const recalcTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Debounced DCF recalc when user edits assumptions
  useEffect(() => {
    if (Object.keys(overrides).length === 0) {
      setRecalcPrice(null);
      return;
    }
    if (recalcTimerRef.current) clearTimeout(recalcTimerRef.current);
    recalcTimerRef.current = setTimeout(async () => {
      try {
        const { recalcDCF } = await import("@/lib/client");
        const r = await recalcDCF(symbol, kind, overrides);
        if (r.ok && r.implied_price) setRecalcPrice(r.implied_price);
      } catch { /* silent */ }
    }, 300);
    return () => { if (recalcTimerRef.current) clearTimeout(recalcTimerRef.current); };
  }, [overrides, symbol, kind]);

  const handleAssumptionChange = useCallback((key: string, val: number) => {
    setOverrides(prev => ({ ...prev, [key]: val }));
  }, []);

  // Inline citation support for catalyst/rationale: map the scenario's
  // resolved evidence to CitedProse citations + remap [^E0xx] → [^n].
  const sc = buildScenarioCitations(assumptions?.evidence_resolved);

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
        background: SURFACE.card,
        border: `1px solid ${SURFACE.border}`,
        borderLeft: `3px solid ${tone}`,
        borderRadius: RADIUS.card,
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
          className="rd-num"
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
            className="rd-num"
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
            className="rd-num"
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
              flexShrink: 0,
              display: "inline-flex",
              alignItems: "center",
              gap: 4,
              fontSize: "0.72rem",
              fontWeight: 600,
              color: "var(--accent-text, var(--accent))",
              whiteSpace: "nowrap",
            }}
          >
            {expanded ? "Hide" : "Show the case"}
            <span
              style={{
                display: "inline-block",
                fontSize: "0.8rem",
                transition: "transform 0.15s",
                transform: expanded ? "rotate(180deg)" : "rotate(0deg)",
              }}
            >
              ▾
            </span>
          </span>
        )}
      </button>

      {/* ── Expanded body ───────────────────────────────────── */}
      {expanded && hasReasoning && (
        <div style={{ padding: "14px 16px", display: "flex", flexDirection: "column", gap: 14 }}>
          {/* Catalyst — pinned to body size (RichText itself sets no
              font-size, so without this it inherits the larger app base). */}
          {assumptions?.catalyst && (
            <ScenarioRow label="Catalyst">
              <div style={TYPE.body}>
                {sc.has(assumptions.catalyst) ? (
                  <CitedProse prose={sc.remap(assumptions.catalyst)} citations={sc.citations} symbol={symbol} hideBibliography />
                ) : (
                  <RichText text={assumptions.catalyst} />
                )}
              </div>
            </ScenarioRow>
          )}

          {/* Assumptions — interactive: click any value to adjust */}
          {assumptions && (
            <ScenarioRow label="Assumptions">
              <div style={{ display: "flex", flexWrap: "wrap", gap: "8px 16px", fontSize: "0.78rem" }}>
                {typeof assumptions.growth_cagr === "number" && (
                  <span style={{ display: "flex", alignItems: "baseline", gap: 4 }}>
                    <span style={{ color: "var(--muted)", fontSize: "0.68rem", fontWeight: 500 }}>Growth</span>
                    <EditableAssumption
                      label="Revenue Growth"
                      value={overrides.revenue_growth_cagr ?? assumptions.growth_cagr}
                      originalValue={assumptions.growth_cagr}
                      format={(v) => `${(v * 100).toFixed(1)}%`}
                      min={-0.10} max={0.40} step={0.005}
                      onChange={(v) => handleAssumptionChange("revenue_growth_cagr", v)}
                      hint="What if revenue grows faster or slower?"
                    />
                  </span>
                )}
                {typeof assumptions.margin_y5 === "number" && (
                  <span style={{ display: "flex", alignItems: "baseline", gap: 4 }}>
                    <span style={{ color: "var(--muted)", fontSize: "0.68rem", fontWeight: 500 }}>Margin Y5</span>
                    <EditableAssumption
                      label="EBITDA Margin Y5"
                      value={overrides.margin_y5 ?? assumptions.margin_y5}
                      originalValue={assumptions.margin_y5}
                      format={(v) => `${(v * 100).toFixed(0)}%`}
                      min={0.05} max={0.60} step={0.01}
                      onChange={(v) => handleAssumptionChange("margin_y5", v)}
                      hint="What if margins expand or compress?"
                    />
                  </span>
                )}
                {typeof assumptions.wacc_risk_premium_bps === "number" && (
                  <span style={{ display: "flex", alignItems: "baseline", gap: 4 }}>
                    <span style={{ color: "var(--muted)", fontSize: "0.68rem", fontWeight: 500 }}>WACC +</span>
                    <EditableAssumption
                      label="WACC Premium"
                      value={overrides.wacc_override ?? (0.09 + assumptions.wacc_risk_premium_bps / 10000)}
                      originalValue={0.09 + assumptions.wacc_risk_premium_bps / 10000}
                      format={(v) => `${(v * 100).toFixed(1)}%`}
                      min={0.05} max={0.18} step={0.0025}
                      onChange={(v) => handleAssumptionChange("wacc_override", v)}
                      hint="Higher WACC = higher risk = lower fair value"
                    />
                  </span>
                )}
                {typeof assumptions.terminal_growth === "number" && (
                  <span style={{ display: "flex", alignItems: "baseline", gap: 4 }}>
                    <span style={{ color: "var(--muted)", fontSize: "0.68rem", fontWeight: 500 }}>Terminal g</span>
                    <EditableAssumption
                      label="Terminal Growth"
                      value={overrides.terminal_growth ?? assumptions.terminal_growth}
                      originalValue={assumptions.terminal_growth}
                      format={(v) => `${(v * 100).toFixed(1)}%`}
                      min={0} max={0.05} step={0.0025}
                      onChange={(v) => handleAssumptionChange("terminal_growth", v)}
                      hint="Long-term perpetual growth rate"
                    />
                  </span>
                )}
                {assumptions.forward_pe && typeof assumptions.forward_pe.multiple === "number" && (
                  <span style={{ display: "flex", alignItems: "baseline", gap: 4 }}>
                    <span style={{ color: "var(--muted)", fontSize: "0.68rem", fontWeight: 500 }}>Fwd P/E</span>
                    <EditableAssumption
                      label="Exit Multiple"
                      value={overrides.exit_multiple ?? assumptions.forward_pe.multiple}
                      originalValue={assumptions.forward_pe.multiple}
                      format={(v) => `${v.toFixed(1)}×`}
                      min={8} max={50} step={0.5}
                      onChange={(v) => handleAssumptionChange("exit_multiple", v)}
                      hint="What multiple will the market pay?"
                    />
                  </span>
                )}
              </div>
              {/* Recalc delta display */}
              {recalcPrice !== null && blendedPrice !== null && (
                <div style={{
                  marginTop: 6,
                  fontSize: "0.74rem",
                  fontVariantNumeric: "tabular-nums",
                  color: "var(--text-2)",
                }}>
                  Fair value: <span className="rd-num" style={{
                    fontWeight: 600,
                    color: recalcPrice > (blendedPrice || 0) ? "var(--tone-good)" : "var(--tone-bad)",
                  }}>
                    ${recalcPrice.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                  </span>
                  <span style={{ color: "var(--muted)", marginLeft: 6 }}>
                    was <span className="rd-num">${(blendedPrice || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                  </span>
                  <button
                    type="button"
                    onClick={() => { setOverrides({}); setRecalcPrice(null); }}
                    style={{
                      marginLeft: 8,
                      background: "transparent",
                      border: "none",
                      fontSize: "0.64rem",
                      color: "var(--muted)",
                      cursor: "pointer",
                      fontFamily: "inherit",
                      textDecoration: "underline",
                    }}
                  >
                    Reset all
                  </button>
                </div>
              )}
            </ScenarioRow>
          )}

          {/* Rationale (when present and not redundant with catalyst).
              LLM sometimes emits "+"-joined shorthand ("X + Y + Z drive
              growth"); render that as bullets so it scans, else as prose. */}
          {assumptions?.rationale && assumptions.rationale !== assumptions?.catalyst && (
            <ScenarioRow label="Why these assumptions">
              {sc.has(assumptions.rationale) ? (
                <div style={TYPE.body}>
                  <CitedProse prose={sc.remap(assumptions.rationale)} citations={sc.citations} symbol={symbol} hideBibliography />
                </div>
              ) : (
                <RationaleText text={assumptions.rationale} />
              )}
            </ScenarioRow>
          )}

          {/* Evidence & independence — where this scenario's assumptions come
              from + whether they rest on independent (not just company-
              reported) sources. Degrades gracefully on pre-Phase-2 rows. */}
          <ScenarioEvidence assumptions={assumptions} />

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
                            label={c.category ? prettifyEnum(c.category) : "SEC filing"}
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
                    <span className="rd-num" style={methodValueStyle}>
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

// ─── Evidence & independence ───────────────────────────────────────

// Plain-English vocabulary for each provenance class. The `jargon` key
// resolves against lib/glossary.ts so a (?) icon next to each group
// header explains the class exactly at the point of read — no need to
// hunt for the legend at the bottom of the tab. `edge` tints the group
// so the trust gradient (independent = green, company = amber) is
// glanceable. Order is fixed: strongest support first.
const PROVENANCE_GROUPS: {
  cls: string;
  header: string;
  jargon?: GlossaryTerm;
  edge?: string;
}[] = [
  { cls: "independent", header: "Independent checks", jargon: "evidence_independent", edge: toneVar("good") },
  { cls: "market_derived", header: "What the market says", jargon: "evidence_market_derived" },
  { cls: "self_reported", header: "What the company reports", jargon: "evidence_company_reported", edge: toneVar("caution") },
  { cls: "derived", header: "Dawo's own models", jargon: "evidence_model_derived" },
  { cls: "unclassified", header: "The analyst's own read" },
];

/**
 * ScenarioEvidence — the evidence trail for one scenario, rewritten
 * 2026-05-27 for plain-English legibility:
 *   1. A one-line independence read ("67% of the support … comes from
 *      independent or market sources") with an inline (?) glossary icon.
 *   2. Evidence grouped BY SOURCE TYPE under plain-English headers, each
 *      with a (?) explaining the class. This is the honest binding —
 *      backend citations carry no per-assumption linkage, so we group by
 *      provenance rather than fake a claim→source footnote.
 *   3. Advisory valuation-consistency stated as a sentence, not a raw flag.
 * Degrades gracefully (renders nothing) on pre-Phase-2 rows / ETFs.
 */
function ScenarioEvidence({ assumptions }: { assumptions: ScenarioAssumptions | null }) {
  const resolved = assumptions?.evidence_resolved ?? [];
  const indep = assumptions?.independence;
  const classified = indep?.classified ?? 0;
  const consistency = assumptions?.numeric_consistency;

  const hasAnything =
    resolved.length > 0 ||
    classified > 0 ||
    consistency?.status === "consistent" ||
    (consistency?.status === "review" && (consistency.flags?.length ?? 0) > 0);
  if (!hasAnything) return null;

  // Bucket the resolved citations by provenance class, deduping repeats
  // that share the same visible label within a class (the LA frequently
  // cites the same source twice — e.g. two "Sell-side PT / ratings").
  const byClass = new Map<string, ResolvedCitation[]>();
  const seenInClass = new Map<string, Set<string>>();
  for (const ev of resolved) {
    const cls = ev.provenance || "unclassified";
    const key = citationPillLabel(ev).toLowerCase();
    if (!byClass.has(cls)) { byClass.set(cls, []); seenInClass.set(cls, new Set()); }
    const seen = seenInClass.get(cls)!;
    if (seen.has(key)) continue;
    seen.add(key);
    byClass.get(cls)!.push(ev);
  }

  const ratioPct = Math.round((indep?.independence_ratio || 0) * 100);

  return (
    <ScenarioRow label="Evidence & independence">
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {/* 1. Plain-English independence read */}
        {classified > 0 && (
          <div style={{ ...TYPE.body, display: "flex", alignItems: "center", gap: 4, flexWrap: "wrap" }}>
            {indep?.has_independent ? (
              <span style={{ color: "var(--text)" }}>
                <strong className="rd-num">{ratioPct}%</strong> of the support for this scenario comes from
                independent or market sources
              </span>
            ) : (
              <span style={{ color: toneVar("caution") }}>
                Not yet corroborated by outside sources — this scenario rests on the company&apos;s
                own figures and Dawo&apos;s models
              </span>
            )}
            <Jargon term="independence_ratio" iconOnly />
          </div>
        )}

        {/* 2. Advisory valuation-consistency, in plain English */}
        {consistency?.status === "review" && (consistency.flags?.length ?? 0) > 0 && (
          <div style={{ ...TYPE.caption, color: toneVar("caution") }}>
            {consistency.flags!.map((f, i) => (
              <div key={i}>Worth a look: {humanizeConsistencyFlag(f)}</div>
            ))}
          </div>
        )}
        {consistency?.status === "consistent" && (
          <div style={{ ...TYPE.caption, color: toneVar("good") }}>
            ✓ The valuation methods agree for this scenario
          </div>
        )}

        {/* 3. Evidence grouped by source type */}
        {resolved.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {PROVENANCE_GROUPS.map((g) => {
              const items = byClass.get(g.cls);
              if (!items || items.length === 0) return null;
              return (
                <div
                  key={g.cls}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: 5,
                    paddingLeft: g.edge ? 9 : 0,
                    borderLeft: g.edge ? `2px solid ${g.edge}` : undefined,
                  }}
                >
                  <div style={{ ...TYPE.microLabel, display: "inline-flex", alignItems: "center", gap: 4 }}>
                    {g.header}
                    {g.jargon && <Jargon term={g.jargon} iconOnly />}
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {items.map((ev, i) => (
                      <CitationPill
                        key={i}
                        label={citationPillLabel(ev)}
                        tooltip={citationTooltip(ev)}
                        url={ev.source_url || null}
                        compact
                      />
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </ScenarioRow>
  );
}

// Strip a leading evidence-id ("E008: ", "E12 - ") — an internal pointer
// that's gibberish to a reader.
function stripEid(text: string | null | undefined): string {
  return String(text || "").replace(/^\s*E\d{1,4}\s*[:\-–]\s*/i, "").trim();
}

// Visible pill label: the descriptive source name (source_line stripped of
// the verbose "· Accession … · filed …" suffix). Unclassified citations are
// the analyst's own read — show the cleaned claim, never the raw "E0xx:".
function citationPillLabel(ev: ResolvedCitation): string {
  if (ev.provenance === "unclassified") {
    return (stripEid(ev.citation) || "Analytical note").slice(0, 56);
  }
  const named = (ev.source_line || "").split(" · ")[0].trim();
  return named || ev.provenance_label || "source";
}

// Plain-English explanation of WHAT a piece of evidence is, in lay terms,
// + the as-of date. We deliberately do NOT name the raw market-data vendor
// (Stooq / Polygon / Finnhub / etc.) — that is data plumbing, not an
// analytical source. No tiers, no enums, no homepage links — a sentence a
// non-expert follows.
function explainEvidence(ev: ResolvedCitation): string {
  const lab = (ev.source_line || "").toLowerCase();
  const via = "";
  const asof = ev.as_of ? `, as of ${ev.as_of}` : "";
  if (ev.provenance === "unclassified") {
    return "Dawo's own analytical read — a reasoning point, not an external source.";
  }
  if (lab.includes("consensus")) {
    return `Consensus forecast from Wall Street analysts${via}${asof}.`;
  }
  if (lab.includes("sell-side") || lab.includes("price target") || lab.includes("rating")) {
    return `Wall Street analysts' price targets and ratings${via}${asof}.`;
  }
  if (lab.includes("news")) {
    const pub = ev.provider ? `${ev.provider} ` : "";
    return `Independent ${pub}news coverage${ev.as_of ? `, published ${ev.as_of}` : ""}.`;
  }
  if (/(10-k|10-q|8-k|md&a|item 1a|item 7|segment|guidance|transcript|fundamentals|forensic|filing)/.test(lab)) {
    const named = (ev.source_line || "").split(" · ")[0].trim() || "an SEC filing";
    return `The company's own disclosure — ${named}.`;
  }
  if (ev.provenance === "market_derived") {
    return `Derived from market trading data${via}${asof}.`;
  }
  if (ev.provenance === "derived") {
    return "Output of one of Dawo's own valuation models (DCF, peer regression, stress test).";
  }
  return ((ev.source_line || "").split(" · ")[0].trim() || "Source") + ".";
}

// Tooltip: the plain-English explainer, then the analyst's cited claim.
function citationTooltip(ev: ResolvedCitation): string {
  const lines: string[] = [explainEvidence(ev)];
  const claim = stripEid(ev.citation);
  if (claim && ev.provenance !== "unclassified") lines.push(`Cited: ${claim}`);
  return lines.join("\n");
}

// Adapter: turn a scenario's resolved evidence into CitedProse citations and
// remap inline ledger-id markers ([^E008]) into the numeric [^n] CitedProse
// expects. The catalyst/rationale text the LA authors carries [^E0xx]; the
// hover card then previews the plain-English source. Degrades gracefully:
// `has(text)` is false when the text has no resolvable markers, so callers
// fall back to plain rendering.
function buildScenarioCitations(resolved: ResolvedCitation[] | undefined): {
  citations: Citation[];
  remap: (s: string) => string;
  has: (s: string) => boolean;
} {
  const citations: Citation[] = [];
  const idMap = new Map<string, number>();
  let n = 0;
  for (const ev of resolved || []) {
    const eid = (ev.evidence_id || "").trim().toUpperCase();
    if (!eid || idMap.has(eid)) continue;
    n += 1;
    idMap.set(eid, n);
    citations.push({
      id: n,
      kind: ev.provenance,
      label: explainEvidence(ev),
      source_line: ev.source_line,
      source_url: ev.source_url || null,
    });
  }
  const MARKER = /\[\^(E\d{1,4})\]/gi;
  const remap = (s: string) =>
    String(s || "").replace(MARKER, (_m, eid) => {
      const num = idMap.get(String(eid).toUpperCase());
      return num ? `[^${num}]` : ""; // drop markers we can't resolve
    });
  const has = (s: string) => {
    if (!idMap.size) return false;
    MARKER.lastIndex = 0;
    let m: RegExpExecArray | null;
    while ((m = MARKER.exec(String(s || ""))) !== null) {
      if (idMap.has(m[1].toUpperCase())) return true;
    }
    return false;
  };
  return { citations, remap, has };
}

// RationaleText — the LLM's `rationale` is sometimes terse "+"-joined
// shorthand ("Inference expansion + sovereign AI + Vera CPU TAM drive
// growth; margins +300bps") rather than prose. When we detect ≥2 "+"
// separators we split into scannable bullets; otherwise render as prose.
// (Forward-only prompt fix authors full sentences; this is the safety net.)
function RationaleText({ text }: { text: string }) {
  const parts = splitShorthand(text);
  if (!parts) {
    return (
      <div style={TYPE.body}>
        <RichText text={text} />
      </div>
    );
  }
  return (
    <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: 4 }}>
      {parts.map((p, i) => (
        <li key={i} style={{ ...TYPE.body, display: "flex", gap: 8 }}>
          <span aria-hidden="true" style={{ color: "var(--muted)", flexShrink: 0 }}>•</span>
          <span><RichText text={p} /></span>
        </li>
      ))}
    </ul>
  );
}

// Split "+"-delimited shorthand into clauses. Returns null when the text
// reads as normal prose (fewer than 2 " + " joins) so we leave it alone.
function splitShorthand(text: string): string[] | null {
  const t = (text || "").trim();
  if ((t.match(/\s\+\s/g) || []).length < 2) return null;
  return t
    .split(/\s*\+\s*|\s*;\s*/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
}

// ─── Layout primitives ─────────────────────────────────────────────

function ScenarioRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={TYPE.microLabel}>{label}</div>
      {children}
    </div>
  );
}

const methodCellStyle: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 2,
  padding: "6px 8px",
  background: SURFACE.card2,
  border: `1px solid ${SURFACE.borderSoft}`,
  borderRadius: RADIUS.inner,
  alignItems: "center",
};
const methodLabelStyle: React.CSSProperties = TYPE.microLabel;
const methodValueStyle: React.CSSProperties = { ...TYPE.bodyStrong, ...TYPE.numeric };

const peerAnalogStyle: React.CSSProperties = {
  display: "inline-block",
  padding: "2px 7px",
  ...TYPE.caption,
  background: SURFACE.borderSoft,
  border: `1px solid ${SURFACE.border}`,
  borderRadius: RADIUS.pill,
};

// ─── Data shaping helpers ──────────────────────────────────────────

// 2026-05-15 — each assumption item now carries an optional `jargon`
// key (resolved against lib/glossary.ts) so the card can render a
// hoverable (?) icon next to every label. Users no longer need to
// guess what "Margin Y5" or "Terminal g" means.
type AssumptionItem = { label: string; value: string; jargon?: GlossaryTerm };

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
