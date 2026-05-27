"use client";

/**
 * ScenariosTab — 2026-05-15 IA redesign.
 *
 * Replaces the legacy ThesisTab as the first / default tab on the
 * per-symbol page. The Lead Analyst's output IS a set of scenarios
 * (bull / base / bear) — this tab makes that explicit and folds the
 * previously scattered content into one walkthrough:
 *
 *   1. MergedDecisionBand  — verdict + conviction + target + R/R (kept)
 *   2. CoherentThesisNarrative — variant perception + Why-Now + thesis prose
 *   3. ScenarioWalkthrough — three expandable cards, each containing
 *      catalyst + assumptions + supporting cases + method prices +
 *      "what changes this." Absorbs BullBearEvidence, ViewConditions,
 *      and ScenarioAnalysisPanel into one user-facing unit.
 *   4. PrimaryRiskCallout — canonical home for the LA-authored
 *      primary risk (was previously rendered in BullBearEvidence AND
 *      ViewConditions AND RisksTab).
 *
 * Pure read shape — input is the `data` object from useSymbolData,
 * identical to what the legacy ThesisTab consumed.
 */

import React from "react";
import { Jargon } from "@/components/shared/Jargon";
import { humanizeConsistencyFlag } from "@/lib/format";
// 2026-05-15 follow-up: hero `ViewRibbon` is global across all 3 tabs,
// so the Thesis tab leads with narrative content rather than restating
// the verdict. MethodologySummary at the top sets the modeling frame
// in one line; ViewPosture above the walkthrough gives a 3-column
// at-a-glance read of bear/base/bull catalysts.
import { CoherentThesisNarrative } from "../thesis/CoherentThesisNarrative";
import { ScenarioWalkthrough } from "../scenarios/ScenarioWalkthrough";
import { MethodologySummary } from "../scenarios/MethodologySummary";
import { ViewPosture } from "../scenarios/ViewPosture";
import { approachDescription } from "../scenarios/approachHelpers";
import { PrimaryRiskCallout } from "../risks/PrimaryRiskCallout";
import { CoverageFooter } from "../shared/CoverageFooter";
import { SourcesIndependencePanel } from "../shared/SourcesIndependencePanel";
import { TabSectionDivider } from "./TabSectionDivider";
import type { BullBearCase } from "../thesis/BullBearEvidence";
import { extractCases } from "../thesis/extractCases";
import type { Caveat } from "@/lib/symbolTypes";

export type ScenariosTabProps = {
  data: any;
  held: boolean;
  symbol: string;
};

export function ScenariosTab({ data, held, symbol }: ScenariosTabProps) {
  const research = data?.research || {};
  const narrative = data?.narrative || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const debate = data?.debate || ck?.debate || {};
  const adj = debate?.adjudication || {};

  // ─── View / upside derivation (still needed for thesis-prose rebase) ──
  const serverView: string = research?.analyst_view || research?.view || "NEUTRAL";
  const price: number | null =
    research?.price_snapshot?.price ?? data?.price_snapshot?.price ?? null;
  const targetBase: number | null = research?.target_range?.target_base ?? null;
  const expectedPrice: number | null =
    data?.target_range?.expected ??
    research?.target_range?.expected ??
    ck?.expected_price ??
    null;
  const dawoHeadlineTarget: number | null = expectedPrice ?? targetBase;

  const dawoUpsidePct: number | null =
    typeof research?.upside_pct === "number"
      ? research.upside_pct * 100
      : typeof price === "number" && price > 0 && typeof dawoHeadlineTarget === "number"
      ? ((dawoHeadlineTarget - price) / price) * 100
      : null;

  // Mirror the original ThesisTab rebase logic — keep narrative prose
  // and the hero verdict in sync when live price drifts enough to
  // flip the view classification.
  const rebased: boolean = Boolean(research?._rebased);
  const view: string = (() => {
    if (!rebased || typeof dawoUpsidePct !== "number" || !Number.isFinite(dawoUpsidePct)) {
      return serverView;
    }
    const frac = dawoUpsidePct / 100;
    if (frac >= 0.10) return "POSITIVE";
    if (frac <= -0.10) return "NEGATIVE";
    return "NEUTRAL";
  })();

  // ─── Walkthrough data ────────────────────────────────────────────
  const bullCases: BullBearCase[] = extractCases(
    ck?.bull_champion,
    narrative?.bull_cases,
  );
  const bearCases: BullBearCase[] = extractCases(
    ck?.adversarial_challenge,
    narrative?.bear_cases,
  );

  // ─── Thesis prose (rebased when needed) ──────────────────────────
  const rebasedThesisProse: string = (() => {
    const raw = narrative?.thesis || research?.thesis || "";
    if (!rebased || typeof dawoUpsidePct !== "number" || !Number.isFinite(dawoUpsidePct)) {
      return raw;
    }
    if (!raw) return raw;
    const upsideTxt =
      dawoUpsidePct >= 0
        ? `+${dawoUpsidePct.toFixed(1)}% upside`
        : `${dawoUpsidePct.toFixed(1)}% downside`;
    const verb =
      view === "POSITIVE"
        ? "now screens as POSITIVE"
        : view === "NEGATIVE"
        ? "now screens as NEGATIVE"
        : "now screens as NEUTRAL";
    const newLeader = `${view} — at the current price our scenario triad ${verb} (${upsideTxt} vs the probability-weighted expected price), rebased to live price.`;
    const replaced = raw.replace(
      /^\s*(?:POSITIVE|NEUTRAL|NEGATIVE|BUY|HOLD|SELL)\s*[—–-]\s*[^.!?]*[.!?]/i,
      newLeader,
    );
    return replaced === raw ? `${newLeader} ${raw}` : replaced;
  })();

  const caveats: Caveat[] | null = Array.isArray(ck?.caveats) ? ck.caveats : null;
  const primaryRisk: string | null = adj?.primary_risk || ck?.primary_risk || null;

  const whyNowProse: string =
    research?.why_now || data?.why_now || narrative?.why_now || "";

  const hasNarrative =
    !!(narrative?.thesis || research?.thesis) ||
    !!ck?.variant_perception ||
    !!whyNowProse;

  // ─── Section-presence flags so dividers don't orphan ─────────────
  // ScenarioWalkthrough internally falls back through scenario_detail →
  // legacy scenarios, so checking either signal here is sufficient.
  const hasScenarios =
    !!data?.scenario_detail ||
    !!data?.scenarios?.bull?.price ||
    !!data?.scenarios?.base?.price ||
    !!data?.scenarios?.bear?.price ||
    bullCases.length > 0 ||
    bearCases.length > 0;

  // Methodology one-liner — bridges to the full breakdown on Valuation.
  const modelingFrame = data?.scenario_detail?.modeling_frame || null;
  const triadSource: string | null =
    ck?.canonical_targets?.source || ck?.triad_source || null;
  const approachText = approachDescription(triadSource, !!expectedPrice);

  // Per-scenario catalysts for the ViewPosture strip.
  const sa = data?.scenario_detail?.per_scenario_assumptions || null;
  const bearCatalyst: string | null = sa?.bear?.catalyst ?? null;
  const baseCatalyst: string | null = sa?.base?.catalyst ?? null;
  const bullCatalyst: string | null = sa?.bull?.catalyst ?? null;
  const hasPosture = !!(bearCatalyst || baseCatalyst || bullCatalyst);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
      {/* 1. Methodology summary — one-line framing context. Full
            breakdown lives on the Valuation & Quality tab. Hero
            ViewRibbon already carries the verdict (view / conviction
            / target / R/R), so we don't restate that here. */}
      <MethodologySummary frame={modelingFrame} approachDescription={approachText} />

      {/* View ↔ target divergence note — surfaces the "fair value with large
          upside" tension (e.g. NEUTRAL but +46% expected) instead of shipping
          a self-contradictory card. Additive; the view is never changed. */}
      {data?.view_target_divergence?.reason && (
        <div
          style={{
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderLeft: "3px solid #c79a2e",
            borderRadius: 8,
            padding: "10px 14px",
            fontSize: "0.82rem",
            color: "var(--text)",
            lineHeight: 1.5,
            background: "rgba(199,154,46,0.06)",
          }}
        >
          <strong>Heads up — view vs. target:</strong>{" "}
          {data.view_target_divergence.reason}
        </div>
      )}

      {/* 2. Narrative (variant perception + why-now + thesis prose) */}
      {hasNarrative && (
        <CoherentThesisNarrative
          variantPerception={ck?.variant_perception}
          whyNow={whyNowProse}
          thesis={rebasedThesisProse}
          citations={narrative?.citations || []}
          symbol={symbol}
          timeToCatalystDays={ck?.time_to_catalyst_days}
        />
      )}

      {/* 3. View posture — 3-column at-a-glance: Bearish if / Holds
            while / Bullish if. Restores the side-by-side comparison
            the retired ViewConditions panel had. */}
      {hasPosture && (
        <>
          <TabSectionDivider label="What would change our view" />
          <ViewPosture
            bearCatalyst={bearCatalyst}
            baseCatalyst={baseCatalyst}
            bullCatalyst={bullCatalyst}
          />
        </>
      )}

      {/* 4. Scenario walkthrough — the centerpiece */}
      {hasScenarios && (
        <>
          <TabSectionDivider label="Scenarios — bull / base / bear in depth" />
          <ScenarioWalkthrough
            bullCases={bullCases}
            bearCases={bearCases}
            scenarioDetail={data?.scenario_detail || null}
            legacyScenarios={data?.scenarios || null}
            checklist={ck}
            currentPrice={price}
            variantPerception={ck?.variant_perception}
            caveats={caveats}
          />
        </>
      )}

      {/* 5. Primary risk (canonical home) */}
      {primaryRisk && (
        <>
          <TabSectionDivider label="The single biggest risk we see" />
          <PrimaryRiskCallout primaryRisk={primaryRisk} />
        </>
      )}

      {/* How we set the odds — plain-English walk from the historical base
          rate → the analyst's adjusted view → why. Renders only when the
          trail (forward-only) is present. */}
      {data?.probability_trail?.prior && (() => {
        const t = data.probability_trail;
        const pct = (x: number) => `${Math.round((x || 0) * 100)}%`;
        const triad = (p: { bull: number; base: number; bear: number }) =>
          `bull ${pct(p.bull)} / base ${pct(p.base)} / bear ${pct(p.bear)}`;
        const maxTiltPp = Math.round((t.max_tilt_pct || 0) * 100);
        return (
          <div style={{ border: "1px solid var(--border, rgba(255,255,255,0.08))", borderRadius: 10, padding: "12px 14px", display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>How we set the odds</div>
            <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.55, display: "inline-flex", alignItems: "center", gap: 4, flexWrap: "wrap" }}>
              <span>
                We start from a base rate — how often stocks in situations like this have
                historically gone up, held, or fallen — then adjust on this company&apos;s evidence.
              </span>
              <Jargon term="base_rate" iconOnly />
            </div>
            <div style={{ fontSize: "0.82rem", color: "var(--text)" }}>
              <span style={{ color: "var(--muted)" }}>Historical starting point:</span> {triad(t.prior)}
            </div>
            <div style={{ fontSize: "0.82rem", color: "var(--text)" }}>
              <span style={{ color: "var(--muted)" }}>Our adjusted view:</span> {triad(t.final)}
            </div>
            {maxTiltPp > 0 && (
              <div style={{ fontSize: "0.8rem", color: "var(--muted)", lineHeight: 1.5, display: "inline-flex", alignItems: "center", gap: 4, flexWrap: "wrap" }}>
                <span>
                  We moved the odds by at most {maxTiltPp} percentage points
                  {t.tilt_evidence_present ? " — backed by independent evidence" : ""}.
                </span>
                <Jargon term="percentage_points" iconOnly />
              </div>
            )}
            {t.prior_rationale && (
              <div style={{ fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.5 }}>
                <span style={{ color: "var(--muted)" }}>Because:</span> {t.prior_rationale}
              </div>
            )}
            {(t.flags?.length ?? 0) > 0 && (
              <div style={{ fontSize: "0.78rem", color: "#c79a2e", lineHeight: 1.5 }}>
                {t.flags!.map((f: string, i: number) => <div key={i}>Worth a look: {humanizeConsistencyFlag(f)}</div>)}
              </div>
            )}
          </div>
        );
      })()}

      {/* Evidence-independence ledger — substantiates the independent-sources
          claim at the analysis level. Renders nothing on pre-ledger rows. */}
      {data?.evidence_provenance && (
        <>
          <TabSectionDivider label="Sources & independence" />
          <SourcesIndependencePanel ledger={data.evidence_provenance} />
        </>
      )}

      <CoverageFooter data={data} tab="thesis" />
    </div>
  );
}

// Mirrors the existing ThesisTab helper. Kept inline (same shape +
// fallbacks) so removing ThesisTab doesn't strand the logic.
