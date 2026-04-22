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
          <ModeTagLegend />
        </>
      )}

      {reconciliation_insights && reconciliation_insights.length > 0 && (
        <div
          style={{
            padding: "12px 14px",
            background: "var(--card, #15171a)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderLeft: "3px solid var(--accent, #1A8FD4)",
            borderRadius: 10,
            display: "flex",
            flexDirection: "column",
            gap: 8,
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 8,
            }}
          >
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
              style={{ fontSize: "0.62rem", color: "var(--muted)", fontStyle: "italic" }}
              title="When DCF, forward P/E, peer multiples, and sell-side targets disagree, the Lead Analyst documents how the blend was reconciled here — e.g. 'DCF understates mature FCF base by 20%, overweight consensus_pt.'"
            >
              why the blend looks like it does
            </div>
          </div>
          <ul
            style={{
              margin: 0,
              padding: 0,
              listStyle: "none",
              display: "flex",
              flexDirection: "column",
              gap: 6,
            }}
          >
            {reconciliation_insights.map((ins, i) => (
              <li
                key={i}
                style={{
                  display: "flex",
                  gap: 8,
                  fontSize: "0.78rem",
                  color: "var(--text)",
                  lineHeight: 1.45,
                }}
              >
                <span style={{ color: "var(--muted)", flex: "0 0 auto" }}>•</span>
                <span>{typeof ins === "string" ? ins : JSON.stringify(ins)}</span>
              </li>
            ))}
          </ul>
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
// Frame header — modeling_frame summary
// --------------------------------------------------------------------------

function FrameHeader({ frame }: { frame: ModelingFrame }) {
  const weights = frame.valuation_method_weights || {};
  const weightEntries = Object.entries(weights).filter(([, v]) => typeof v === "number");
  const limits = frame.method_limits || [];
  const drivers = frame.primary_value_drivers || [];

  return (
    <div
      style={{
        padding: "12px 14px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 8,
      }}
    >
      {frame.business_model && (
        <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
          <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
            <span
              style={{
                fontSize: "0.62rem",
                fontWeight: 700,
                color: "var(--muted)",
                textTransform: "uppercase",
                letterSpacing: "0.08em",
              }}
            >
              Modeling frame
            </span>
            <span style={{ fontSize: "0.85rem", fontWeight: 700, color: "var(--text)" }}>
              {prettifyEnum(frame.business_model)}
            </span>
          </div>
          {businessModelGloss(frame.business_model) && (
            <div
              style={{
                fontSize: "0.74rem",
                color: "var(--muted)",
                lineHeight: 1.45,
                paddingLeft: 2,
              }}
            >
              {businessModelGloss(frame.business_model)}
            </div>
          )}
        </div>
      )}

      {drivers.length > 0 && (
        <div style={{ fontSize: "0.78rem", color: "var(--text)", lineHeight: 1.45 }}>
          <span style={{ color: "var(--muted)" }}>Primary drivers: </span>
          {drivers.map((d, i) => (
            <span key={d}>
              {prettifyEnum(d)}
              {i < drivers.length - 1 ? ", " : ""}
            </span>
          ))}
        </div>
      )}

      {weightEntries.length > 0 && (
        <div style={{ fontSize: "0.78rem", color: "var(--text)", lineHeight: 1.45 }}>
          <span style={{ color: "var(--muted)" }}>Method weights: </span>
          {weightEntries.map(([k, v], i) => {
            const isFlagged = limits.some((l) => (l.method || "").toLowerCase() === k.toLowerCase());
            return (
              <span key={k} style={{ marginRight: 10 }}>
                <span style={{ color: isFlagged ? "var(--muted)" : "var(--text)", textDecoration: isFlagged ? "line-through" : "none" }}>
                  {prettyMethod(k)}
                </span>{" "}
                <span style={{ fontVariantNumeric: "tabular-nums", color: isFlagged ? "var(--muted)" : "var(--text)" }}>
                  {Math.round((v as number) * 100)}%
                </span>
                {isFlagged && (
                  <span style={{ color: "var(--tone-bad, #f87171)", fontSize: "0.66rem", marginLeft: 4 }}>
                    flagged
                  </span>
                )}
                {i < weightEntries.length - 1 && (
                  <span style={{ color: "var(--muted)" }}> · </span>
                )}
              </span>
            );
          })}
        </div>
      )}

      {limits.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          {limits.map((l, i) => (
            <div
              key={i}
              style={{
                fontSize: "0.74rem",
                color: "var(--muted)",
                lineHeight: 1.4,
                paddingLeft: 8,
                borderLeft: "2px solid var(--border, rgba(255,255,255,0.12))",
              }}
            >
              <span style={{ color: "var(--tone-bad, #f87171)", fontWeight: 600 }}>
                {prettyMethod(l.method || "")}
              </span>
              {l.why && <span> — {l.why}</span>}
            </div>
          ))}
        </div>
      )}

      {frame.modeling_rationale && (
        <details style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.5 }}>
          <summary style={{ cursor: "pointer", fontWeight: 600, color: "var(--text)" }}>
            Why this frame
          </summary>
          <div style={{ marginTop: 6 }}>{frame.modeling_rationale}</div>
        </details>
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
