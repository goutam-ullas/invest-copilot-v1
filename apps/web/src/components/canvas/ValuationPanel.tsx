"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { AssumptionSliders } from "./AssumptionSliders";
import { MethodWeightBar } from "./MethodWeightBar";
import { ScenarioProbabilityDials } from "./ScenarioProbabilityDials";
import { ScenarioAssumptionEditor } from "./ScenarioAssumptionEditor";
import { SensitivityHeatmap } from "./SensitivityHeatmap";
import { ScenarioDistribution } from "@/components/symbol/valuation/ScenarioDistribution";
import { VerdictTrustLine } from "@/components/symbol/shared/VerdictTrustLine";
import { ModelDiffCard } from "@/components/chat/ModelDiffCard";
import { analystResearch, compareAssumptions, type CompareResult } from "@/lib/client";
import type { PriceDistribution, ModelingFrame } from "@/lib/symbolTypes";
import type { WhatIfOverrides } from "@/providers/PanelCommandProvider";
import { sanePrice } from "@/lib/format";

type Props = {
  data: any;
  symbol?: string;
  onAskDawo?: (text: string) => void;
  /** Opens the full symbol deep-dive (Board) — the rich, complete valuation. */
  onOpenResearch?: (symbol: string) => void;
  /** Phase 5 — NL what-if overrides to pre-apply to the editors (provenance
   *  pill shown). Absent → the panel behaves exactly as before. */
  whatif?: WhatIfOverrides;
};

type ScenarioPoint = { label: string; price: number; prob: number | null };

function n(v: unknown): number | null {
  if (v == null || v === "") return null;
  const x = typeof v === "number" ? v : Number(v);
  return Number.isFinite(x) ? x : null;
}

export function ValuationPanel({ data, symbol, onAskDawo, onOpenResearch, whatif }: Props) {
  const sym = symbol || data?.symbol || "???";
  const whatifLabel = whatif?.label;
  const whatifScenario = whatif?.scenario;
  const whatifDeltas = whatif?.deltas;
  const hasWhatifDeltas = !!whatifDeltas && Object.keys(whatifDeltas).length > 0;
  // Applied-overrides bag for the per-scenario editor (provenance shown). Only
  // when there are real assumption deltas — a probability/weight-only what-if
  // leaves the assumption editor untouched.
  const appliedOverrides = hasWhatifDeltas && whatifScenario
    ? { scenario: whatifScenario, deltas: whatifDeltas, label: whatifLabel }
    : undefined;
  const slidersRef = useRef<{ setValues?: (v: Record<string, number>) => void }>(null);
  const [showSensitivity, setShowSensitivity] = useState(false);
  // Live fair value from the sliders' auto-recalc — drives the "your estimate"
  // marker on the 3-point fallback curve so the user SEES the valuation move.
  const [liveEstimate, setLiveEstimate] = useState<number | null>(null);
  // Real Monte Carlo price distribution (the analyst's full simulation, same
  // curve the deep-dive Valuation tab shows). Not present in the get_la_verdict
  // tool result, so lazy-fetch it by symbol; fall back to the 3-point curve.
  const [mcDist, setMcDist] = useState<PriceDistribution | null>(null);
  const [mcCurrentPrice, setMcCurrentPrice] = useState<number | null>(null);
  // The analyst's modeling frame — drives the editable method-weights bar.
  // Surfaced under `scenario_detail.modeling_frame` by /analyst/research (not
  // in the response's narrow TS type, so read defensively).
  const [frame, setFrame] = useState<ModelingFrame | null>(null);
  // Persisted per-scenario assumptions — seed the per-scenario editor (Phase 3).
  const [psa, setPsa] = useState<Record<string, Record<string, unknown>> | null>(null);
  // "Compare to Dawo" — the user's current base-case edits (paramKey → value,
  // only-changed), the repriced diff result, and an in-flight guard. Closes the
  // edit→diff loop in-app (same engine as the Excel round-trip, no download).
  const [baseOverrides, setBaseOverrides] = useState<Record<string, number>>({});
  const [diff, setDiff] = useState<CompareResult | null>(null);
  const [comparing, setComparing] = useState(false);

  const runCompare = useCallback(async () => {
    if (comparing) return;
    setComparing(true);
    try {
      setDiff(await compareAssumptions(sym, baseOverrides));
    } catch {
      setDiff(null);
    } finally {
      setComparing(false);
    }
  }, [comparing, sym, baseOverrides]);

  useEffect(() => {
    if (!sym || sym === "???") return;
    let cancelled = false;
    analystResearch(sym)
      .then((r) => {
        if (cancelled) return;
        setMcDist(r?.price_distribution ?? null);
        setMcCurrentPrice(n(r?.price_snapshot?.price));
        const sd = (r as {
          scenario_detail?: {
            modeling_frame?: ModelingFrame;
            per_scenario_assumptions?: Record<string, Record<string, unknown>>;
          };
        } | null)?.scenario_detail;
        setFrame(sd?.modeling_frame ?? null);
        setPsa(sd?.per_scenario_assumptions ?? null);
      })
      .catch(() => { if (!cancelled) { setMcDist(null); setFrame(null); setPsa(null); } });
    return () => { cancelled = true; };
  }, [sym]);

  // Extract defaults from the verdict/valuation data. get_la_verdict carries
  // its grounded inputs under reasoning.per_scenario_assumptions.base (depth=full);
  // valuation_deep_dive uses scenarios.base.assumptions. Try all known shapes.
  const scenarios = data?.scenarios || data?.scenario_breakdown;
  const baseScenario = scenarios?.base || {};
  // base_assumptions is always present on get_la_verdict; per_scenario_assumptions
  // appears at depth=full. Try every known source so the sliders seed from the
  // analyst's real inputs rather than generic defaults.
  const psaBase = data?.base_assumptions || data?.reasoning?.per_scenario_assumptions?.base || {};
  const assumptions = baseScenario?.assumptions || data?.assumptions || psaBase || {};

  const defaults: Record<string, number> = {
    revenue_growth_cagr: n(assumptions.growth_cagr) ?? n(assumptions.revenue_cagr) ?? n(assumptions.growth) ?? 0.10,
    margin_y5: n(assumptions.margin_y5) ?? n(assumptions.ebitda_margin_y5) ?? n(assumptions.ebitda_margin) ?? n(assumptions.margin) ?? 0.20,
    wacc: n(assumptions.wacc) ?? 0.09,
    terminal_growth: n(assumptions.terminal_growth) ?? 0.025,
    exit_multiple: n(assumptions.exit_multiple) ?? n(assumptions.forward_pe?.multiple) ?? 18,
  };

  // When no persisted per-scenario assumptions exist (legacy row → base-only
  // AssumptionSliders fallback), still reflect a base-targeted what-if by
  // folding its deltas into the seed (paramKey → slider default key).
  if (whatifDeltas && (whatifScenario === "base" || !whatifScenario)) {
    if (whatifDeltas.revenue_growth_cagr != null) defaults.revenue_growth_cagr = whatifDeltas.revenue_growth_cagr;
    if (whatifDeltas.margin_y5 != null) defaults.margin_y5 = whatifDeltas.margin_y5;
    if (whatifDeltas.wacc_override != null) defaults.wacc = whatifDeltas.wacc_override;
    if (whatifDeltas.terminal_growth != null) defaults.terminal_growth = whatifDeltas.terminal_growth;
    if (whatifDeltas.exit_multiple != null) defaults.exit_multiple = whatifDeltas.exit_multiple;
  }

  // Spot reference for the stress-price sanity guard (MC snapshot → verdict snapshot).
  const refPrice = mcCurrentPrice ?? n(data?.price_snapshot?.price);
  // `expected_price` can be a scale-broken stress figure — discard it (and fall
  // through to the scenario blend / base target) when it's implausible vs spot.
  const originalPrice =
    sanePrice(n(data?.expected_price), refPrice) ?? n(baseScenario?.blended_price) ?? n(data?.target_base);
  const view = data?.view ?? data?.analyst_view;
  const conviction = n(data?.conviction_score) ?? n(data?.conviction);

  // Normalize the bear/base/bull scenario rows across the verdict shapes.
  const scenarioPoints: ScenarioPoint[] = (["bear", "base", "bull"] as const)
    .map((k): ScenarioPoint | null => {
      const s = scenarios?.[k];
      if (!s) return null;
      const price = n(s.blended_price) ?? n(s.implied_price) ?? n(s.price) ?? n(s.target);
      if (price == null) return null;
      return { label: k as string, price, prob: n(s.probability) };
    })
    .filter((x): x is ScenarioPoint => x !== null);

  const handleCellClick = useCallback((wacc: number, tg: number) => {
    if (onAskDawo) {
      onAskDawo(`Recalculate ${sym} with WACC ${(wacc * 100).toFixed(1)}% and terminal growth ${(tg * 100).toFixed(1)}%`);
    }
  }, [sym, onAskDawo]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {/* Doorway to the rich, complete valuation (Methodology, tornado,
          football field, reverse DCF, SOTP, financials) on the symbol page.
          This panel is the glanceable SUMMARY; the Board is the full analysis. */}
      {onOpenResearch && sym !== "???" && (
        <div style={{ display: "flex", justifyContent: "flex-end" }}>
          <button
            type="button"
            onClick={() => onOpenResearch(sym)}
            title={`Open the full ${sym} analysis — methodology, sensitivities, comps, segments`}
            style={{
              fontSize: "0.72rem", fontWeight: 600,
              color: "var(--accent)", background: "transparent",
              border: "1px solid var(--accent-border, var(--border))",
              borderRadius: 6, padding: "3px 10px", cursor: "pointer",
              fontFamily: "inherit", whiteSpace: "nowrap",
            }}
          >
            Open full analysis →
          </button>
        </div>
      )}

      {/* What-if provenance banner — this panel opened from a copilot what-if,
          so the editors below are pre-applied. Neutral/accent only (no risk
          coloring on an informational pill). */}
      {whatifLabel && (
        <div style={{
          display: "flex", alignItems: "center", gap: 8,
          padding: "6px 10px", borderRadius: 8,
          background: "var(--accent-bg)",
          border: "1px solid var(--accent-border, var(--border))",
          fontSize: "0.72rem", color: "var(--text)",
        }}>
          <span aria-hidden="true">✦</span>
          <span>
            Pre-applied — <strong style={{ color: "var(--accent)" }}>{whatifLabel}</strong>. Adjust below, or reset to the analyst.
          </span>
        </div>
      )}

      {/* Verdict summary */}
      {view && (
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 4, flexWrap: "wrap" }}>
          <span style={{
            padding: "3px 10px",
            borderRadius: 6,
            fontSize: "0.74rem",
            fontWeight: 700,
            background: view === "POSITIVE" ? "var(--tone-good-bg, rgba(74,222,128,0.15))" : view === "NEGATIVE" ? "var(--tone-bad-bg, rgba(248,113,113,0.15))" : "var(--card2, rgba(127,127,127,0.08))",
            color: view === "POSITIVE" ? "var(--tone-good)" : view === "NEGATIVE" ? "var(--tone-bad)" : "var(--text)",
            border: `1px solid ${view === "POSITIVE" ? "var(--tone-good-border, rgba(74,222,128,0.3))" : view === "NEGATIVE" ? "var(--tone-bad-border, rgba(248,113,113,0.3))" : "var(--border)"}`,
          }} className="rd-display">
            {view}
          </span>
          {conviction != null && (
            <span style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
              Conviction: <strong className="rd-num">{Math.round(conviction)}%</strong>
            </span>
          )}
          {originalPrice != null && (
            <span style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
              Base target: <strong className="rd-num">${originalPrice.toLocaleString(undefined, { maximumFractionDigits: 0 })}</strong>
            </span>
          )}
        </div>
      )}

      {/* M2.3 — per-symbol track record ("Dawo's NVDA calls: N of M right"). */}
      <VerdictTrustLine symbol={sym} />

      {/* Scenario boxes — now with prices */}
      {scenarioPoints.length > 0 && (
        <div style={{ display: "grid", gridTemplateColumns: `repeat(${scenarioPoints.length}, 1fr)`, gap: 8, marginBottom: 2 }}>
          {scenarioPoints.map((p) => (
            <div key={p.label} style={{
              padding: "8px 10px",
              borderRadius: 8,
              background: "var(--card2, var(--surface, rgba(127,127,127,0.04)))",
              border: "1px solid var(--border-soft, var(--border))",
              textAlign: "center",
            }}>
              <div style={{
                fontSize: "0.62rem", fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em",
                color: p.label === "bull" ? "var(--tone-good)" : p.label === "bear" ? "var(--tone-bad)" : "var(--text-2)",
                marginBottom: 4,
              }}>
                {p.label} {p.prob != null && <span className="rd-num">{`(${Math.round(p.prob * 100)}%)`}</span>}
              </div>
              <div className="rd-num" style={{ fontSize: "0.95rem", fontWeight: 700, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>
                ${p.price.toLocaleString(undefined, { maximumFractionDigits: 0 })}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Price probability. Prefer the analyst's REAL Monte Carlo distribution
          (the same ScenarioDistribution chart the deep-dive Valuation tab
          renders). Fall back to the 3-point scenario curve when the MC
          distribution isn't available (loading, ETF/legacy row, or Starter
          gating on /analyst/research). */}
      {mcDist && mcDist.kde?.x?.length ? (
        <ScenarioDistribution
          distribution={mcDist}
          currentPrice={mcCurrentPrice ?? n(data?.price_snapshot?.price)}
          bullPrice={scenarioPoints.find((p) => p.label === "bull")?.price ?? null}
          basePrice={scenarioPoints.find((p) => p.label === "base")?.price ?? null}
          bearPrice={scenarioPoints.find((p) => p.label === "bear")?.price ?? null}
        />
      ) : scenarioPoints.length >= 2 ? (
        <ScenarioCurve points={scenarioPoints} expected={sanePrice(n(data?.expected_price), refPrice)} youEstimate={liveEstimate} />
      ) : null}

      {/* Editable method weights — drag a boundary to trade weight between
          methods; the blended fair value reprices live (zero model runs).
          Anchored to the analyst base so default weights read exactly their
          number. Mounts only once the analyst frame has loaded. */}
      {frame?.valuation_method_weights && (
        <MethodWeightBar
          symbol={sym}
          analystWeights={frame.valuation_method_weights as Record<string, number>}
          methodLimits={frame.method_limits}
          appliedWeights={whatif?.weights ?? undefined}
          appliedLabel={whatifLabel}
        />
      )}

      {/* Scenario odds — drag the bull/base/bear likelihoods (they rebalance to
          100%) and the probability-weighted expected value + risk/reward
          reprice live (zero model runs). Seeded from the analyst's odds. */}
      {frame?.valuation_method_weights && scenarioPoints.length >= 2 && (
        <ScenarioProbabilityDials
          symbol={sym}
          analystProbabilities={{
            bull: scenarioPoints.find((p) => p.label === "bull")?.prob ?? null,
            base: scenarioPoints.find((p) => p.label === "base")?.prob ?? null,
            bear: scenarioPoints.find((p) => p.label === "bear")?.prob ?? null,
          }}
          appliedProbabilities={whatif?.probabilities ?? undefined}
          appliedLabel={whatifLabel}
        />
      )}

      {/* Per-scenario assumption editor (Phase 3): pick bear/base/bull and edit
          its assumptions → the blended scenario value reprices live (DCF re-runs,
          re-blends, anchored). Falls back to the base-only pure-DCF sliders when
          the verdict has no persisted per-scenario assumptions. */}
      {psa ? (
        <ScenarioAssumptionEditor
          symbol={sym}
          perScenarioAssumptions={psa}
          appliedOverrides={appliedOverrides}
          onResult={(r) => setLiveEstimate(r.display_expected_price ?? r.per_scenario?.base?.display_price ?? null)}
          onAssumptionsChange={(byScen) => { setBaseOverrides(byScen.base ?? {}); setDiff(null); }}
        />
      ) : (
        <AssumptionSliders
          symbol={sym}
          scenario="base"
          defaults={defaults}
          originalPrice={originalPrice}
          onRecalcResult={(r) => setLiveEstimate(n(r?.implied_price))}
          onAssumptionsChange={(ov) => { setBaseOverrides(ov); setDiff(null); }}
        />
      )}

      {/* Close the loop in-app: diff the edited base-case assumptions against
          Dawo's analyst base and reprice — the same engine as the Excel
          round-trip, with no download/upload. Appears once the user actually
          moves a base-case assumption. */}
      {Object.keys(baseOverrides).length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <button
            type="button"
            onClick={runCompare}
            disabled={comparing}
            title="Diff your edited assumptions against Dawo's base case and reprice — no spreadsheet needed"
            style={{
              alignSelf: "flex-start",
              padding: "4px 12px",
              borderRadius: 6,
              fontSize: "0.7rem",
              fontWeight: 600,
              border: "1px solid var(--accent-border, var(--border))",
              background: "var(--accent-bg)",
              color: "var(--accent)",
              cursor: comparing ? "default" : "pointer",
              opacity: comparing ? 0.6 : 1,
              fontFamily: "inherit",
            }}
          >
            {comparing ? "Comparing…" : "Compare to Dawo"}
          </button>
          {diff && <ModelDiffCard result={diff} />}
        </div>
      )}

      {/* Sensitivity heatmap toggle */}
      <button
        type="button"
        onClick={() => setShowSensitivity((p) => !p)}
        style={{
          alignSelf: "flex-start",
          padding: "4px 12px",
          borderRadius: 6,
          fontSize: "0.7rem",
          fontWeight: 600,
          border: "1px solid var(--border)",
          background: showSensitivity ? "var(--accent-bg)" : "transparent",
          color: showSensitivity ? "var(--accent)" : "var(--text-2)",
          cursor: "pointer",
          fontFamily: "inherit",
        }}
      >
        {showSensitivity ? "Hide sensitivity grid" : "Show sensitivity grid"}
      </button>

      {showSensitivity && (
        <SensitivityHeatmap
          symbol={sym}
          scenario="base"
          onCellClick={onAskDawo ? handleCellClick : undefined}
        />
      )}
    </div>
  );
}

// ── Price-probability curve ────────────────────────────────────────────
// A small distribution over the bear/base/bull scenario prices: each plotted
// at (price, probability), connected into a curve with a filled area. Honest
// about being a 3-point distribution, not a faked continuous one. The expected
// (probability-weighted) price is marked with a caret.
function ScenarioCurve({
  points,
  expected,
  youEstimate,
}: {
  points: { label: string; price: number; prob: number | null }[];
  expected?: number | null;
  /** Live fair value from the sliders — rendered as a moving "your estimate" marker. */
  youEstimate?: number | null;
}) {
  const sorted = [...points].sort((a, b) => a.price - b.price);
  const sMin = sorted[0].price;
  const sMax = sorted[sorted.length - 1].price;
  // Axis domain includes the markers so they always stay in view; the curve
  // area itself only spans the scenario range.
  const domainMin = Math.min(sMin, expected ?? sMin, youEstimate ?? sMin);
  const domainMax = Math.max(sMax, expected ?? sMax, youEstimate ?? sMax);
  if (!(domainMax > domainMin)) return null;

  const maxProb = Math.max(...sorted.map((p) => p.prob ?? 0), 0.01);
  const VW = 100, VH = 52, top = 8, base = 40;
  // Inset the x-range so edge labels stay inside the container.
  const xPct = (price: number) => 6 + ((price - domainMin) / (domainMax - domainMin)) * (100 - 12);
  const y = (prob: number | null) => base - ((prob ?? 0) / maxProb) * (base - top);

  const linePts = sorted.map((p) => `${xPct(p.price).toFixed(2)},${y(p.prob).toFixed(2)}`).join(" ");
  const areaPts = `${xPct(sMin).toFixed(2)},${base} ${linePts} ${xPct(sMax).toFixed(2)},${base}`;
  const showYou = youEstimate != null && Number.isFinite(youEstimate);

  return (
    <div style={{ margin: "2px 0 4px" }}>
      <div style={{ fontSize: "0.62rem", fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--muted)", marginBottom: 2 }}>
        Price probability
      </div>
      <div style={{ position: "relative", width: "100%" }}>
        <svg viewBox={`0 0 ${VW} ${VH}`} preserveAspectRatio="none" style={{ width: "100%", height: 56, display: "block" }}>
          <polygon points={areaPts} style={{ fill: "var(--accent)", opacity: 0.12 }} />
          <polyline points={linePts} vectorEffect="non-scaling-stroke" style={{ fill: "none", stroke: "var(--accent)", strokeWidth: 1.75 }} />
          {sorted.map((p) => (
            <circle key={p.label} cx={xPct(p.price)} cy={y(p.prob)} r={1.4} vectorEffect="non-scaling-stroke" style={{ fill: "var(--accent)" }} />
          ))}
          {expected != null && (
            <line
              x1={xPct(expected)} y1={top - 2} x2={xPct(expected)} y2={base}
              vectorEffect="non-scaling-stroke"
              style={{ stroke: "var(--text-2, var(--muted))", strokeWidth: 1, strokeDasharray: "2,2" }}
            />
          )}
          {/* "Your estimate" — solid accent line that slides as the user drags. */}
          {showYou && (
            <line
              x1={xPct(youEstimate!)} y1={top - 4} x2={xPct(youEstimate!)} y2={base}
              vectorEffect="non-scaling-stroke"
              style={{ stroke: "var(--accent)", strokeWidth: 2 }}
            />
          )}
        </svg>
        {/* Aligned price + probability labels */}
        <div style={{ position: "relative", height: 26 }}>
          {sorted.map((p) => (
            <div key={p.label} style={{ position: "absolute", left: `${xPct(p.price)}%`, transform: "translateX(-50%)", textAlign: "center", whiteSpace: "nowrap" }}>
              <div className="rd-num" style={{ fontSize: "0.66rem", fontWeight: 700, color: "var(--text)", fontVariantNumeric: "tabular-nums" }}>
                ${p.price.toLocaleString(undefined, { maximumFractionDigits: 0 })}
              </div>
              <div style={{ fontSize: "0.54rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
                {p.label}{p.prob != null ? <span className="rd-num">{` ${Math.round(p.prob * 100)}%`}</span> : ""}
              </div>
            </div>
          ))}
        </div>
        {showYou && (
          <div style={{ fontSize: "0.6rem", color: "var(--accent)", marginTop: 2, fontWeight: 600 }}>
            ▎Your estimate: <span className="rd-num">${Math.round(youEstimate!).toLocaleString()}</span> — moves live as you adjust assumptions below
          </div>
        )}
        {expected != null && (
          <div style={{ fontSize: "0.58rem", color: "var(--muted)", marginTop: 1 }}>
            ┊ Analyst expected ≈ <span className="rd-num">${expected.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span> (probability-weighted)
          </div>
        )}
      </div>
    </div>
  );
}
