"use client";

/**
 * ScenarioAnalysisPanel — Phase 7.7c.
 *
 * Surfaces the Phase 7.5 + 7.6 per-scenario reasoning that the Lead
 * Analyst produces but no UI surface previously rendered:
 *
 *   - modeling_frame: business_model classification, primary value
 *     drivers, per-method weights, method_limits + reasons, modeling
 *     rationale.
 *   - per_scenario_assumptions: bear/base/bull bundles with named
 *     catalyst, growth, margin, WACC premium, forward_pe + peer_multiples
 *     mode declarations (auto_approved vs custom + evidence), optionality.
 *   - per_scenario_method_prices: DCF / Forward P/E / peer / consensus_pt
 *     prices per scenario.
 *   - per_scenario_blended_prices: weighted final per scenario.
 *   - reconciliation_insights: free-form bullets explaining method
 *     disagreements + how they were handled.
 *
 * Renders as a single section in ValuationTab (above sensitivity / segments
 * / comps). Graceful: when `scenarioDetail` is null/empty, renders nothing
 * (pre-Phase-7.5 rows + ETFs).
 */

import React from "react";
import type {
  ScenarioDetail,
  ScenarioAssumptions,
  PerScenarioMethodPriceMap,
  ModelingFrame,
} from "@/lib/symbolTypes";
import { SectionHeader } from "./ScenarioBars";
import { JargonTerm } from "../shared/JargonTerm";
import { prettifyEnum, businessModelGloss, fmtPrice } from "../shared/labelFormat";

export type ScenarioAnalysisPanelProps = {
  scenarioDetail?: ScenarioDetail | null;
};

const SCEN_KEYS: Array<"bear" | "base" | "bull"> = ["bear", "base", "bull"];

const SCEN_TONE: Record<string, string> = {
  bear: "var(--tone-bad, #f87171)",
  base: "var(--tone-warn, #fbbf24)",
  bull: "var(--tone-good, #4ade80)",
};

export type ScenarioAnalysisPanelExtraProps = {
  /**
   * Phase 7.7f — consensus NTM growth rate (0-1 fraction) from
   * `ck.reverse_dcf.consensus_growth_ntm`. When present, each
   * ScenarioCard's Growth row appends "(Street: X%)" with red/amber/
   * green tone showing whether Dawo's per-scenario growth assumption
   * is above/below the Street anchor. Omit when unknown — the chip
   * just hides.
   */
  consensusGrowthNtm?: number | null;
};

export function ScenarioAnalysisPanel({
  scenarioDetail,
  consensusGrowthNtm,
}: ScenarioAnalysisPanelProps & ScenarioAnalysisPanelExtraProps) {
  // Graceful: when no data, render nothing. Pre-Phase-7.5 rows and ETFs
  // never had this payload; we don't show an empty placeholder.
  if (!scenarioDetail) return null;
  const {
    modeling_frame,
    per_scenario_assumptions,
    per_scenario_method_prices,
    per_scenario_blended_prices,
    reconciliation_insights,
  } = scenarioDetail;

  const hasAny =
    modeling_frame || per_scenario_assumptions || per_scenario_method_prices ||
    per_scenario_blended_prices || (reconciliation_insights && reconciliation_insights.length);
  if (!hasAny) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <SectionHeader
        title="Scenario analysis"
        hint="How the Lead Analyst built bear/base/bull for this symbol"
      />

      {modeling_frame && <FrameHeader frame={modeling_frame} />}

      {(per_scenario_assumptions || per_scenario_method_prices || per_scenario_blended_prices) && (
        <>
          {/* Phase K2 — legend moved ABOVE the grid (was after) so users
              know what [a]/[c] mean on first read instead of having to
              scroll past three feature-dense cards to find the key. */}
          <ModeTagLegend />
          <div className="scen-grid"
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(3, minmax(0, 1fr))",
              gap: 12,
            }}
          >
            {SCEN_KEYS.map((scen) => {
              const bundle = per_scenario_assumptions?.[scen];
              const methods = per_scenario_method_prices?.[scen];
              const blended = per_scenario_blended_prices?.[scen];
              return (
                <ScenarioCard
                  key={scen}
                  scen={scen}
                  bundle={bundle}
                  methods={methods}
                  blendedPrice={blended ?? null}
                  methodWeights={modeling_frame?.valuation_method_weights}
                  consensusGrowthNtm={consensusGrowthNtm}
                />
              );
            })}
          </div>
        </>
      )}

      {reconciliation_insights && reconciliation_insights.length > 0 && (
        <div
          style={{
            padding: "14px 16px",
            background: "var(--card, #15171a)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderLeft: "3px solid var(--accent, #1A8FD4)",
            borderRadius: 10,
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            <div
              style={{
                fontSize: "0.62rem",
                fontWeight: 700,
                color: "var(--muted)",
                textTransform: "uppercase",
                letterSpacing: "0.08em",
              }}
            >
              How methods disagreed · {reconciliation_insights.length}
            </div>
            <div
              style={{
                fontSize: "0.74rem",
                color: "var(--muted)",
                lineHeight: 1.5,
              }}
            >
              When DCF, Forward P/E, peer multiples, and sell-side targets
              produce different per-scenario prices, the Lead Analyst documents
              the disagreement and the reconciliation choice here — accept the
              spread as informative or down-weight a method that's misbehaving
              on this name.
            </div>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {reconciliation_insights.map((ins, i) => (
              <ReconciliationInsightCard
                key={i}
                text={typeof ins === "string" ? ins : JSON.stringify(ins)}
              />
            ))}
          </div>
        </div>
      )}

      {/* Responsive: collapse to single column on narrow viewports */}
      <style>{`
        @media (max-width: 720px) {
          .scen-grid {
            grid-template-columns: 1fr !important;
          }
        }
      `}</style>
    </div>
  );
}

// --------------------------------------------------------------------------
// Frame header — modeling_frame summary (Phase K1 redesign)
// --------------------------------------------------------------------------

// Per-method tint for the segmented weights bar. Soft, low-saturation so
// the bar reads as data-vis rather than competing UI chrome. Methods not
// in the map fall back to muted grey.
const METHOD_BAR_COLORS: Record<string, string> = {
  dcf: "rgba(26, 143, 212, 0.55)",         // accent blue
  forward_pe: "rgba(74, 222, 128, 0.5)",    // tone-good green
  peer: "rgba(251, 191, 36, 0.5)",          // tone-warn amber
  consensus_pt: "rgba(168, 139, 250, 0.5)", // violet
  consensus: "rgba(168, 139, 250, 0.5)",
  peg: "rgba(156, 163, 175, 0.45)",         // muted grey
};
function methodBarColor(k: string): string {
  return METHOD_BAR_COLORS[k.toLowerCase()] || "rgba(156, 163, 175, 0.4)";
}

function FrameSubHead({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        fontSize: "0.6rem",
        fontWeight: 700,
        color: "var(--muted)",
        textTransform: "uppercase",
        letterSpacing: "0.08em",
        marginBottom: 6,
      }}
    >
      {children}
    </div>
  );
}

function FrameHeader({ frame }: { frame: ModelingFrame }) {
  const weights = frame.valuation_method_weights || {};
  const weightEntries = Object.entries(weights).filter(
    ([, v]) => typeof v === "number" && (v as number) > 0,
  );
  // Sort by weight desc so the dominant method anchors the bar's left edge.
  weightEntries.sort((a, b) => (b[1] as number) - (a[1] as number));
  const limits = frame.method_limits || [];
  const drivers = frame.primary_value_drivers || [];
  const gloss = frame.business_model ? businessModelGloss(frame.business_model) : null;

  return (
    <div
      style={{
        padding: "16px 18px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: "3px solid var(--accent, #1A8FD4)",
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 16,
      }}
    >
      {/* ── Hero: label + gloss ─────────────────────────────────── */}
      {frame.business_model && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <div
            style={{
              fontSize: "0.6rem",
              fontWeight: 700,
              color: "var(--muted)",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
            }}
          >
            Modeling frame
          </div>
          <div
            style={{
              fontSize: "1.05rem",
              fontWeight: 700,
              color: "var(--text)",
              lineHeight: 1.25,
            }}
          >
            {prettifyEnum(frame.business_model)}
          </div>
          {gloss && (
            <div
              style={{
                fontSize: "0.78rem",
                color: "var(--muted)",
                lineHeight: 1.5,
              }}
            >
              {gloss}
            </div>
          )}
        </div>
      )}

      {/* ── Why this frame: rationale promoted out of <details> ─── */}
      {frame.modeling_rationale && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 6,
            paddingTop: 12,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
          }}
        >
          <FrameSubHead>Why this frame · per-symbol logic</FrameSubHead>
          <div
            style={{
              fontSize: "0.8rem",
              color: "var(--text)",
              lineHeight: 1.55,
              padding: "10px 12px",
              background: "rgba(255,255,255,0.025)",
              borderLeft: "2px solid var(--border, rgba(255,255,255,0.15))",
              borderRadius: "0 6px 6px 0",
            }}
          >
            {frame.modeling_rationale}
          </div>
        </div>
      )}

      {/* ── Primary drivers: pills ──────────────────────────────── */}
      {drivers.length > 0 && (
        <div>
          <FrameSubHead>Primary drivers</FrameSubHead>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {drivers.map((d) => (
              <span
                key={d}
                style={{
                  display: "inline-block",
                  padding: "4px 10px",
                  fontSize: "0.72rem",
                  color: "var(--text)",
                  background: "rgba(255,255,255,0.04)",
                  border: "1px solid var(--border, rgba(255,255,255,0.1))",
                  borderRadius: 999,
                  lineHeight: 1.3,
                  whiteSpace: "nowrap",
                }}
              >
                {prettifyEnum(d)}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* ── Method weights: segmented horizontal bar ────────────── */}
      {weightEntries.length > 0 && (
        <div>
          <FrameSubHead>Method weights</FrameSubHead>
          <div
            style={{
              display: "flex",
              flexWrap: "wrap",
              width: "100%",
              minHeight: 30,
              borderRadius: 6,
              overflow: "hidden",
              border: "1px solid var(--border, rgba(255,255,255,0.08))",
              background: "rgba(255,255,255,0.015)",
            }}
          >
            {weightEntries.map(([k, v]) => {
              const pct = (v as number) * 100;
              const isFlagged = limits.some(
                (l) => (l.method || "").toLowerCase() === k.toLowerCase(),
              );
              const baseColor = methodBarColor(k);
              const bg = isFlagged
                ? `repeating-linear-gradient(45deg, ${baseColor} 0 4px, rgba(255,255,255,0.02) 4px 8px)`
                : baseColor;
              return (
                <div
                  key={k}
                  title={
                    isFlagged
                      ? `${prettyMethod(k)} ${pct.toFixed(0)}% — flagged in method_limits`
                      : `${prettyMethod(k)} ${pct.toFixed(0)}%`
                  }
                  style={{
                    flexGrow: pct,
                    flexBasis: 0,
                    minWidth: 80,
                    height: 30,
                    background: bg,
                    borderRight: "1px solid rgba(255,255,255,0.06)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    gap: 6,
                    padding: "0 8px",
                    fontSize: "0.7rem",
                    fontWeight: 600,
                    color: isFlagged ? "var(--muted)" : "var(--text)",
                    textDecoration: isFlagged ? "line-through" : "none",
                    whiteSpace: "nowrap",
                    boxSizing: "border-box",
                  }}
                >
                  <span>{prettyMethod(k)}</span>
                  <span
                    style={{
                      fontVariantNumeric: "tabular-nums",
                      color: "var(--muted)",
                      fontSize: "0.66rem",
                      fontWeight: 700,
                    }}
                  >
                    {Math.round(pct)}%
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ── Method limits: alert pills ──────────────────────────── */}
      {limits.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {limits.map((l, i) => (
            <div
              key={i}
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 8,
                fontSize: "0.74rem",
                color: "var(--muted)",
                lineHeight: 1.4,
              }}
            >
              <span
                style={{
                  flex: "0 0 auto",
                  padding: "2px 8px",
                  fontSize: "0.62rem",
                  fontWeight: 700,
                  color: "var(--tone-bad, #f87171)",
                  background: "rgba(248,113,113,0.08)",
                  border: "1px solid rgba(248,113,113,0.25)",
                  borderRadius: 4,
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                  whiteSpace: "nowrap",
                }}
              >
                {prettyMethod(l.method || "")} flagged
              </span>
              {l.why && (
                <span style={{ color: "var(--muted)", lineHeight: 1.5 }}>{l.why}</span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------
// Per-scenario card
// --------------------------------------------------------------------------

function ScenarioCard({
  scen,
  bundle,
  methods,
  blendedPrice,
  methodWeights,
  consensusGrowthNtm,
}: {
  scen: "bear" | "base" | "bull";
  bundle?: ScenarioAssumptions;
  methods?: PerScenarioMethodPriceMap;
  blendedPrice?: number | null;
  methodWeights?: ModelingFrame["valuation_method_weights"];
  consensusGrowthNtm?: number | null;
}) {
  const tone = SCEN_TONE[scen];
  const headPrice = blendedPrice ?? null;
  const opt = bundle?.optionality;
  const optAdded = typeof opt?.value_per_share === "number" ? opt.value_per_share : 0;

  return (
    <div
      style={{
        padding: "12px 14px",
        background: "var(--card, #15171a)",
        border: `1px solid ${tone}40`,
        borderTop: `3px solid ${tone}`,
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 10,
        minWidth: 0,
      }}
    >
      <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 6 }}>
        <span
          style={{
            fontSize: "0.7rem",
            fontWeight: 700,
            color: tone,
            textTransform: "uppercase",
            letterSpacing: "0.08em",
          }}
        >
          {scen}
        </span>
        <span
          style={{
            fontSize: "1.05rem",
            fontWeight: 700,
            color: "var(--text)",
            fontVariantNumeric: "tabular-nums",
          }}
        >
          {formatPrice(headPrice)}
        </span>
      </div>

      {bundle?.catalyst && (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--text)",
            lineHeight: 1.4,
            display: "flex",
            gap: 4,
          }}
        >
          {/* "If:" framing makes the catalyst read as a falsifiable test
              the reader can track ("If AV partnerships scale to 20%+
              of Mobility by 2027…") rather than a standalone statement.
              Lowers the bar for a non-professional reader to use the
              scenario matrix as a watchlist. */}
          <span style={{ color: tone, fontWeight: 700, flexShrink: 0 }}>If:</span>
          <span>{bundle.catalyst}</span>
        </div>
      )}

      {methods && Object.keys(methods).length > 0 && (
        <Section title="Per method">
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {Object.entries(methods)
              .filter(([, p]) => typeof p === "number")
              .map(([m, p]) => {
                const w = methodWeights?.[m as keyof typeof methodWeights];
                const isZero = typeof w === "number" && w === 0;
                // Phase 7.7f — weighted contribution bar. Each method
                // contributes `weight × price` dollars to the blended
                // target. A thin bar under the row shows the
                // contribution share relative to the full blended
                // price so readers can SEE which method dominates the
                // verdict without doing the math.
                const contribution =
                  typeof w === "number" && typeof p === "number" && !isZero
                    ? w * (p as number)
                    : null;
                const contributionSharePct =
                  contribution !== null && typeof blendedPrice === "number" && blendedPrice > 0
                    ? Math.min(100, Math.max(0, (contribution / blendedPrice) * 100))
                    : null;
                return (
                  <div key={m} style={{ display: "flex", flexDirection: "column", gap: 2 }}>
                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "1fr auto auto",
                        gap: 6,
                        fontSize: "0.74rem",
                        color: isZero ? "var(--muted)" : "var(--text)",
                        textDecoration: isZero ? "line-through" : "none",
                        fontVariantNumeric: "tabular-nums",
                      }}
                      title={
                        contribution !== null
                          ? `Contributes ~$${contribution.toFixed(2)} (${Math.round(w! * 100)}% weight) to the blended $${(blendedPrice ?? 0).toFixed(2)} target.`
                          : undefined
                      }
                    >
                      <span><JargonTerm term={prettyMethod(m)} /></span>
                      <span>{formatPrice(p as number)}</span>
                      <span style={{ color: "var(--muted)", minWidth: 30, textAlign: "right" }}>
                        {typeof w === "number" ? `${Math.round(w * 100)}%` : ""}
                      </span>
                    </div>
                    {contributionSharePct !== null && (
                      <div
                        style={{
                          position: "relative",
                          height: 2,
                          background: "var(--border, rgba(255,255,255,0.08))",
                          borderRadius: 1,
                          overflow: "hidden",
                        }}
                      >
                        <div
                          style={{
                            position: "absolute",
                            inset: 0,
                            width: `${contributionSharePct}%`,
                            background: tone,
                            opacity: 0.45,
                          }}
                        />
                      </div>
                    )}
                  </div>
                );
              })}
          </div>
        </Section>
      )}

      {bundle && (
        <Section title="Assumptions">
          <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
            <AssumptionRow
              label="Growth"
              glossary="CAGR"
              value={typeof bundle.growth_cagr === "number" ? `${(bundle.growth_cagr * 100).toFixed(0)}%` : "—"}
              consensus={
                typeof bundle.growth_cagr === "number" && typeof consensusGrowthNtm === "number"
                  ? { label: "Street", pct: consensusGrowthNtm * 100, dawoPct: bundle.growth_cagr * 100 }
                  : undefined
              }
            />
            <AssumptionRow
              label="Margin y5"
              glossary="Margin y5"
              value={typeof bundle.margin_y5 === "number" ? `${(bundle.margin_y5 * 100).toFixed(0)}%` : "—"}
            />
            <AssumptionRow
              label="WACC prem"
              glossary="WACC prem"
              value={
                typeof bundle.wacc_risk_premium_bps === "number"
                  ? `${bundle.wacc_risk_premium_bps >= 0 ? "+" : ""}${bundle.wacc_risk_premium_bps}bps`
                  : "—"
              }
            />
            {bundle.forward_pe?.multiple !== undefined && (
              <AssumptionRow
                label="Fwd P/E"
                glossary="Fwd P/E"
                value={`${bundle.forward_pe.multiple}x`}
                modeTag={bundle.forward_pe.mode === "custom" ? "c" : "a"}
                tooltip={bundle.forward_pe.rationale}
              />
            )}
            {bundle.forward_pe?.mode === "auto_approved" && bundle.forward_pe.multiple === undefined && (
              <AssumptionRow
                label="Fwd P/E"
                glossary="Fwd P/E"
                value="sector default"
                modeTag="a"
                tooltip={bundle.forward_pe.rationale}
              />
            )}
            {bundle.peer_multiples?.ev_ebitda_multiple !== undefined && (
              <AssumptionRow
                label="Peer EBITDA"
                glossary="Peer EBITDA"
                value={`${bundle.peer_multiples.ev_ebitda_multiple}x`}
                modeTag={bundle.peer_multiples.mode === "custom" ? "c" : "a"}
                tooltip={bundle.peer_multiples.rationale}
              />
            )}
            {bundle.peer_multiples?.mode === "auto_approved" && bundle.peer_multiples.ev_ebitda_multiple === undefined && (
              <AssumptionRow
                label="Peer EBITDA"
                glossary="Peer EBITDA"
                value="peer default"
                modeTag="a"
                tooltip={bundle.peer_multiples.rationale}
              />
            )}
          </div>
        </Section>
      )}

      {/* Phase K2 — optionality empty-state. Render a faint placeholder
          line when no optionality value was priced into this scenario,
          so the card height stays predictable across symbols and the
          reader can tell "we considered, didn't price any" vs the
          previous behavior of just leaving a hole. */}
      {!(optAdded > 0 && opt?.evidence && opt.evidence.length > 0) && (
        <div
          style={{
            fontSize: "0.7rem",
            color: "var(--muted)",
            lineHeight: 1.4,
            paddingTop: 6,
            opacity: 0.6,
            fontStyle: "italic",
          }}
        >
          Optionality · none priced into this scenario
        </div>
      )}
      {optAdded > 0 && opt?.evidence && opt.evidence.length > 0 && (
        <Section title={`Optionality +$${optAdded.toFixed(0)}`}>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {opt.evidence.map((ev, i) => {
              // Phase 7.25/B7 — magnitude_source enum tells WHERE the
              // option value came from: a TAM study, an analog-deal
              // comparison, option-pricing math, or a direct consensus
              // citation. Surface it as a small provenance pill next to
              // each mechanism + dollar so readers can assess the logic
              // chain instead of just seeing a number.
              const srcLabel = magnitudeSourceLabel(ev.magnitude_source);
              const tooltipLines: string[] = [];
              if (ev.conditional_on) tooltipLines.push(`If: ${ev.conditional_on}`);
              if (ev.probability_caveat)
                tooltipLines.push(`Caveat: ${ev.probability_caveat}`);
              const tooltip =
                tooltipLines.length > 0 ? tooltipLines.join("\n") : undefined;
              return (
                <div
                  key={i}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: 2,
                    paddingLeft: 8,
                    borderLeft: "2px solid var(--border, rgba(255,255,255,0.12))",
                  }}
                  title={tooltip}
                >
                  <div
                    style={{
                      fontSize: "0.72rem",
                      color: "var(--text)",
                      lineHeight: 1.4,
                    }}
                  >
                    {ev.mechanism ? truncate(ev.mechanism, 90) : "—"}
                    {typeof ev.value_per_share === "number" && (
                      <span
                        style={{
                          color: tone,
                          marginLeft: 6,
                          fontVariantNumeric: "tabular-nums",
                          fontWeight: 700,
                        }}
                      >
                        +${ev.value_per_share.toFixed(0)}
                      </span>
                    )}
                  </div>
                  {srcLabel && (
                    <span
                      style={{
                        fontSize: "0.58rem",
                        color: "var(--muted)",
                        textTransform: "uppercase",
                        letterSpacing: "0.06em",
                        padding: "1px 6px",
                        background: "var(--card2, #1a1c20)",
                        border: "1px dashed var(--border, rgba(255,255,255,0.12))",
                        borderRadius: 999,
                        alignSelf: "flex-start",
                        fontWeight: 600,
                      }}
                    >
                      {srcLabel}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        </Section>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------
// Small helpers
// --------------------------------------------------------------------------

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <div
        style={{
          fontSize: "0.58rem",
          fontWeight: 700,
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
        }}
      >
        {title}
      </div>
      {children}
    </div>
  );
}

function AssumptionRow({
  label,
  glossary,
  value,
  modeTag,
  tooltip,
  consensus,
}: {
  label: string;
  /** GLOSSARY key for hover definition; falls back to raw `label`. */
  glossary?: string;
  value: string;
  modeTag?: "a" | "c";
  tooltip?: string;
  /**
   * Phase 7.7f — optional consensus anchor. Renders "(Street: X%)"
   * inline with red/green tone based on Dawo vs consensus delta. When
   * omitted, no consensus annotation appears.
   */
  consensus?: { label: string; pct: number; dawoPct: number };
}) {
  const labelNode = glossary ? (
    <JargonTerm term={glossary}>{label}</JargonTerm>
  ) : (
    label
  );

  // Consensus-delta tone — Dawo above consensus = green, below = red,
  // within 1 pp = muted. Threshold is narrow on purpose; any bigger
  // delta is worth flagging visually.
  const consensusDelta = consensus ? consensus.dawoPct - consensus.pct : null;
  const consensusTone =
    consensusDelta === null
      ? "var(--muted)"
      : Math.abs(consensusDelta) <= 1
      ? "var(--muted)"
      : consensusDelta > 0
      ? "var(--tone-good, #4ade80)"
      : "var(--tone-bad, #f87171)";

  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "1fr auto auto",
        gap: 6,
        fontSize: "0.74rem",
        color: "var(--text)",
        fontVariantNumeric: "tabular-nums",
      }}
      title={tooltip}
    >
      <span style={{ color: "var(--muted)", display: "flex", alignItems: "baseline", gap: 6, flexWrap: "wrap" }}>
        {labelNode}
        {consensus && (
          <span
            style={{ color: consensusTone, fontSize: "0.66rem", fontWeight: 500 }}
            title={`Dawo ${consensus.dawoPct.toFixed(1)}% vs ${consensus.label} ${consensus.pct.toFixed(1)}% (Δ ${consensusDelta! >= 0 ? "+" : ""}${consensusDelta!.toFixed(1)} pp)`}
          >
            ({consensus.label}: {consensus.pct.toFixed(1)}%)
          </span>
        )}
      </span>
      <span>{value}</span>
      <span
        style={{
          color: modeTag === "c" ? "var(--accent-text, #1A8FD4)" : "var(--muted)",
          minWidth: 14,
          textAlign: "right",
          fontWeight: 600,
        }}
      >
        {modeTag ? `[${modeTag}]` : ""}
      </span>
    </div>
  );
}

function ModeTagLegend() {
  // Tiny legend explaining the [a] / [c] tags in the per-scenario
  // assumption rows. Without this the tags read as typos — even a
  // finance-literate user wouldn't know "c" meant "custom override
  // with evidence" on first glance.
  return (
    <div
      style={{
        display: "flex",
        gap: 16,
        fontSize: "0.66rem",
        color: "var(--muted)",
        lineHeight: 1.4,
        flexWrap: "wrap",
      }}
    >
      <span>
        <span style={{ color: "var(--muted)", fontWeight: 700, marginRight: 4 }}>[a]</span>
        auto-approved — sector default
      </span>
      <span>
        <span style={{ color: "var(--accent-text, #1A8FD4)", fontWeight: 700, marginRight: 4 }}>[c]</span>
        custom — analyst override with evidence
      </span>
    </div>
  );
}

function prettyMethod(m: string): string {
  const k = String(m || "").toLowerCase();
  if (k === "dcf") return "DCF";
  if (k === "forward_pe") return "Fwd P/E";
  if (k === "peer") return "Peer";
  if (k === "consensus") return "Cons EPS";
  if (k === "consensus_pt") return "Cons PT";
  if (k === "peg") return "PEG";
  return m;
}

// Phase 7.7f — delegate to the canonical fmtPrice so the panel's
// price display matches TargetStrip + KeyMetricsGrid + CoverageFooter.
function formatPrice(p: number | null | undefined): string {
  return fmtPrice(p);
}

function truncate(s: string, n: number): string {
  if (s.length <= n) return s;
  return s.slice(0, n - 1) + "…";
}

/**
 * Phase 7.25/B7 — map the magnitude_source enum onto a readable label.
 * Falls back to the raw string when a new enum value ships before the
 * frontend is updated.
 */
function magnitudeSourceLabel(s: string | null | undefined): string | null {
  if (!s) return null;
  const map: Record<string, string> = {
    tam_study: "TAM study",
    analog_deal: "analog deal",
    option_pricing: "option pricing",
    consensus_cite: "consensus cite",
  };
  return map[s] || s.replace(/_/g, " ");
}

// ===========================================================================
// Reconciliation insight rendering — Phase Q
// ===========================================================================

// Highlight regex for reconciliation prose:
//   • Dollar amounts ($359, $1,234.56, $782)
//   • Signed percentages (+5%, -3%, ~7%) with range-hyphen guard
//   • Basis points (100bps)
//   • Multipliers (32x, 5.5x — common in valuation context)
//   • Action verbs (Accept as-is, down-weight, override, re-weight, etc.)
//
// Single regex, alternation, case-insensitive flag — covers all token
// types in one pass. Numbers + multipliers tone-color; action verbs
// signal whether the LA accepted the disagreement (muted) or actively
// re-weighted (warn).
const RECON_HIGHLIGHT_RE =
  /(?:\$[\d,]+(?:\.\d+)?[KMB]?|(?<![0-9–—])[+−-]?\d+(?:\.\d+)?\s*%(?:\+)?|\d+(?:\.\d+)?\s*bps|\d+(?:\.\d+)?x\b|\b(?:accept[\s-]as[\s-]is|down-?weight|up-?weight|over-?weight|under-?weight|override|re-?weight)\b)/gi;

function reconTokenStyle(token: string): { color: string; weight: number } {
  const lc = token.toLowerCase();
  // Action verbs first — case-insensitive match.
  if (/accept[\s-]as[\s-]is/.test(lc)) {
    return { color: "var(--muted)", weight: 600 };
  }
  if (
    /down-?weight|up-?weight|over-?weight|under-?weight|override|re-?weight/.test(
      lc,
    )
  ) {
    return { color: "var(--tone-warn, #fbbf24)", weight: 700 };
  }
  // Percentages — sign-driven tone.
  if (token.includes("%")) {
    if (/^\+/.test(token) || /\+$/.test(token))
      return { color: "var(--tone-good, #4ade80)", weight: 700 };
    if (/^[−-]/.test(token))
      return { color: "var(--tone-bad, #f87171)", weight: 700 };
  }
  // Default: dollars / bps / multipliers / unsigned percentages — bright text.
  return { color: "var(--text)", weight: 700 };
}

function renderReconHighlights(text: string, keyPrefix: string): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let last = 0;
  let n = 0;
  RECON_HIGHLIGHT_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = RECON_HIGHLIGHT_RE.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const token = m[0];
    const { color, weight } = reconTokenStyle(token);
    out.push(
      <strong
        key={`${keyPrefix}-h${n++}`}
        style={{ color, fontWeight: weight }}
      >
        {token}
      </strong>,
    );
    last = m.index + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const SCENARIO_PREFIX_RE = /^(Bear|Base|Bull)\b/;
const SCEN_TONE_BG: Record<string, string> = {
  Bear: "rgba(248, 113, 113, 0.05)",
  Base: "rgba(251, 191, 36, 0.05)",
  Bull: "rgba(74, 222, 128, 0.05)",
};
const SCEN_TONE_BORDER: Record<string, string> = {
  Bear: "var(--tone-bad, #f87171)",
  Base: "var(--tone-warn, #fbbf24)",
  Bull: "var(--tone-good, #4ade80)",
};

function ReconciliationInsightCard({ text }: { text: string }) {
  const m = SCENARIO_PREFIX_RE.exec(text);
  const scenario = m ? (m[1] as "Bear" | "Base" | "Bull") : null;
  const accentColor = scenario ? SCEN_TONE_BORDER[scenario] : "var(--accent, #1A8FD4)";
  const bg = scenario ? SCEN_TONE_BG[scenario] : "rgba(255,255,255,0.025)";
  // Strip the leading "Bear " / "Base " / "Bull " from the prose body
  // since we render that as a chip; otherwise it'd be doubled.
  const body = scenario ? text.slice(m![0].length).trim() : text;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 6,
        padding: "10px 12px",
        background: bg,
        borderLeft: `2px solid ${accentColor}`,
        borderRadius: "0 6px 6px 0",
      }}
    >
      {scenario && (
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            alignSelf: "flex-start",
            gap: 4,
            padding: "1px 8px",
            fontSize: "0.6rem",
            fontWeight: 800,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            color: accentColor,
            background: `${accentColor}1a`,
            border: `1px solid ${accentColor}40`,
            borderRadius: 4,
          }}
        >
          {scenario} scenario
        </div>
      )}
      <div
        style={{
          fontSize: "0.78rem",
          color: "var(--text)",
          lineHeight: 1.55,
        }}
      >
        {renderReconHighlights(body, `r${scenario || "x"}`)}
      </div>
    </div>
  );
}
