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
import { MergedDecisionBand } from "../thesis/MergedDecisionBand";
import { CoherentThesisNarrative } from "../thesis/CoherentThesisNarrative";
import { ScenarioWalkthrough } from "../scenarios/ScenarioWalkthrough";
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

  // ─── Decision band fields ────────────────────────────────────────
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

  const conviction: number | null =
    typeof research?.conviction === "number"
      ? research.conviction
      : typeof research?.conviction_score === "number"
      ? research.conviction_score
      : typeof ck?.conviction === "number"
      ? ck.conviction
      : typeof ck?.conviction_score === "number"
      ? ck.conviction_score
      : null;

  const dawoUpsidePct: number | null =
    typeof research?.upside_pct === "number"
      ? research.upside_pct * 100
      : typeof price === "number" && price > 0 && typeof dawoHeadlineTarget === "number"
      ? ((dawoHeadlineTarget - price) / price) * 100
      : null;

  // Mirror ThesisTab rebase logic — keep prose and hero in sync when
  // the live price moves and the persisted view stale-flips.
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

  // Scenario prices for the slim band on top.
  const bearPrice: number | null =
    data?.scenario_detail?.per_scenario_blended_prices?.bear ??
    data?.scenarios?.bear?.price ??
    ck?.stress_summary?.min_price ??
    null;
  const basePrice: number | null =
    data?.scenario_detail?.per_scenario_blended_prices?.base ??
    data?.scenarios?.base?.price ??
    targetBase;
  const bullPrice: number | null =
    data?.scenario_detail?.per_scenario_blended_prices?.bull ??
    data?.scenarios?.bull?.price ??
    null;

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
  const hasScenarios =
    !!data?.scenario_detail ||
    typeof bullPrice === "number" ||
    typeof basePrice === "number" ||
    typeof bearPrice === "number" ||
    bullCases.length > 0 ||
    bearCases.length > 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 22, padding: "16px 0 32px" }}>
      {/* 1. Verdict line */}
      <MergedDecisionBand
        view={view}
        conviction={conviction}
        headlineTarget={dawoHeadlineTarget}
        upsidePct={dawoUpsidePct}
        expectedPrice={expectedPrice}
        currentPrice={price}
        bearPrice={bearPrice}
        basePrice={basePrice}
        bullPrice={bullPrice}
        riskRewardRatio={ck?.risk_reward_ratio}
      />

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

      {/* 3. Scenario walkthrough — the centerpiece */}
      {hasScenarios && (
        <>
          <TabSectionDivider label="Scenarios" />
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

      {/* 4. Primary risk (canonical home) */}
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
