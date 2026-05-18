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
import { TabSectionDivider } from "./TabSectionDivider";
import type { BullBearCase } from "../thesis/BullBearEvidence";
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
      {/* Path C (2026-05-18) — research-publication disclaimer.
          Scenarios are model outputs from run_scenario_stress with
          assumptions visible to the user. DRAFT, counsel review. */}
      <div
        role="note"
        style={{
          padding: "8px 12px",
          background: "rgba(234,179,8,0.06)",
          border: "1px solid rgba(234,179,8,0.22)",
          borderRadius: 8,
          display: "flex",
          alignItems: "flex-start",
          gap: 8,
          fontSize: "0.72rem",
          lineHeight: 1.45,
          color: "var(--muted)",
        }}
      >
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden style={{ flexShrink: 0, marginTop: 1 }}>
          <circle cx="12" cy="12" r="10" />
          <line x1="12" y1="16" x2="12" y2="12" />
          <line x1="12" y1="8" x2="12.01" y2="8" />
        </svg>
        <span>
          <strong style={{ color: "var(--text)" }}>Scenarios are model outputs.</strong>{" "}
          Bear / base / bull prices come from a structured stress
          analysis with assumptions you can review and change. They
          are research output, not personalized investment advice or a
          return forecast.
        </span>
      </div>

      {/* 1. Methodology summary — one-line framing context. Full
            breakdown lives on the Valuation & Quality tab. Hero
            ViewRibbon already carries the verdict (view / conviction
            / target / R/R), so we don't restate that here. */}
      <MethodologySummary frame={modelingFrame} approachDescription={approachText} />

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

      <CoverageFooter data={data} tab="thesis" />
    </div>
  );
}

// Mirrors the existing ThesisTab helper. Kept inline (same shape +
// fallbacks) so removing ThesisTab doesn't strand the logic.
function extractCases(enriched: any, fallback: any): BullBearCase[] {
  if (enriched && Array.isArray(enriched.items) && enriched.items.length > 0) {
    return enriched.items.map((it: any) => ({
      title: it.title || null,
      body: it.body || it.description || null,
      peer_analog: it.peer_analog || null,
      source_line: it.source_line || it.filing_evidence || null,
      source_url: it.source_url || null,
      category: it.category || null,
    }));
  }
  if (enriched && Array.isArray(enriched.rebuttals) && enriched.rebuttals.length > 0) {
    return enriched.rebuttals.map((r: any) => ({
      title: r.assumption_targeted || null,
      body: r.rebuttal || null,
      category: r.severity ? `${String(r.severity).toLowerCase()}-severity rebuttal` : "rebuttal",
    }));
  }
  if (enriched && Array.isArray(enriched.reinforcements) && enriched.reinforcements.length > 0) {
    return enriched.reinforcements.map((r: any) => ({
      title: r.assumption_reinforced || null,
      body: r.reinforcement || null,
      category: r.severity ? `${String(r.severity).toLowerCase()}-severity reinforcement` : "reinforcement",
    }));
  }
  if (Array.isArray(fallback)) {
    return fallback.map((c: any) =>
      typeof c === "string"
        ? { title: null, body: c }
        : { title: c?.title, body: c?.body, category: c?.category },
    );
  }
  return [];
}
