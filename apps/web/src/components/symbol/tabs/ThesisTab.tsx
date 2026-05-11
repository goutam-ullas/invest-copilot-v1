"use client";

/**
 * ThesisTab — Phase Q (May 2026) redesign.
 *
 * Replaces the four-stacked-panel structure (decision band + why-now
 * callout + variant-perception banner + thesis prose section) with a
 * two-beat composition:
 *
 *   1. MergedDecisionBand — single horizontal verdict strip with
 *      tone-coloured left edge containing view + conviction + headline
 *      target + expected + R/R + bear/base/bull scenarios. Subsumes
 *      both the old `ThesisDecisionBand` and the at-a-glance pieces
 *      that previously read as duplicates of the hero's `ViewRibbon`.
 *
 *   2. CoherentThesisNarrative — single `ResearchSection` ("Our thesis")
 *      with three flowing beats: variant-perception lede (italic + 3px
 *      accent bar) → why-now kicker + prose → main thesis CitedProse
 *      body with consolidated bibliography. Replaces the three competing
 *      parallel panels (`VariantPerceptionBanner`, `WhyNowCallout`,
 *      thesis-prose section) that previously fought for visual weight.
 *
 * Bull/bear evidence + view management (`ViewConditions` + `RisksToWatch`)
 * are kept but regrouped: view conditions and caveats now sit under one
 * "What would change our view" divider so they read as the post-thesis
 * monitoring lens rather than two stranded blocks.
 */

import React from "react";
import { BullBearEvidence, type BullBearCase } from "../thesis/BullBearEvidence";
import { MergedDecisionBand } from "../thesis/MergedDecisionBand";
import { CoherentThesisNarrative } from "../thesis/CoherentThesisNarrative";
import { TabSectionDivider } from "./TabSectionDivider";
import { RisksToWatch } from "../thesis/RisksToWatch";
import { ViewConditions } from "../thesis/ViewConditions";
import { CoverageFooter } from "../shared/CoverageFooter";
import { ResearchSection } from "@/components/research/ResearchSection";
import type { Caveat } from "@/lib/symbolTypes";

export type ThesisTabProps = {
  data: any;
  held: boolean;
  /** Phase 7.26/D5 — used to scope CitedProse anchor hashes so multiple
   *  open tabs don't collide on #cite-1. */
  symbol: string;
};

export function ThesisTab({ data, held, symbol }: ThesisTabProps) {
  const research = data?.research || {};
  const narrative = data?.narrative || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const debate = data?.debate || ck?.debate || {};
  const adj = debate?.adjudication || {};

  // Identity derivations
  const serverView: string = research?.analyst_view || research?.view || "NEUTRAL";
  const price: number | null =
    research?.price_snapshot?.price ?? data?.price_snapshot?.price ?? null;
  const targetBase: number | null = research?.target_range?.target_base ?? null;

  // Phase 7.7e — the headline Dawo target MUST be the same number across
  // the hero (`ViewPanel`) and the thesis decision band. Read
  // `expected_price` first (Phase 7.5+ reconciled blend), fall through
  // to `target_base` on legacy rows.
  const expectedPrice: number | null =
    data?.target_range?.expected ??
    research?.target_range?.expected ??
    ck?.expected_price ??
    null;
  const dawoHeadlineTarget: number | null = expectedPrice ?? targetBase;

  // Conviction — surfaces inside the merged band's gauge.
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

  // Dawo's upside % — prefer server-computed (expected-price-based) value;
  // fall back to compute vs the unified headline target above.
  const dawoUpsidePct: number | null =
    typeof research?.upside_pct === "number"
      ? research.upside_pct * 100
      : typeof price === "number" && price > 0 && typeof dawoHeadlineTarget === "number"
      ? ((dawoHeadlineTarget - price) / price) * 100
      : null;

  // Scenario targets — prefer Phase 7.5+ blended prices, fall back to
  // legacy scenarios payload, then to stress_summary minimum.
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

  // Bull / bear cases: prefer enriched ck.bull_champion / adversarial_challenge,
  // fall back to plain narrative.bull_cases / bear_cases
  const bullCases: BullBearCase[] = extractCases(ck?.bull_champion, narrative?.bull_cases);
  const bearCases: BullBearCase[] = extractCases(ck?.adversarial_challenge, narrative?.bear_cases);

  // Phase 7.34/Bug 3a — recompute the view label client-side when the
  // hero rebased it. The narrative composer baked the persisted
  // (analysis-time) view into the thesis prose's leading clause; if
  // the hero now shows a rebased view because price drifted, the
  // prose contradicts it. Mirror the SymbolHero rebase logic so prose
  // and hero agree.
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

  // Strip the leading "VIEW — ..." sentiment clause from the persisted
  // thesis when we just rebased the view. Replaces it with a fresh
  // leader that uses the live view classification + a note that the
  // assessment was rebased to live price.
  const rebasedThesisProse: string = (() => {
    const raw = narrative?.thesis || research?.thesis || "";
    if (!rebased || typeof dawoUpsidePct !== "number" || !Number.isFinite(dawoUpsidePct)) {
      return raw;
    }
    if (!raw) return raw;
    const upsideTxt =
      dawoUpsidePct >= 0 ? `+${dawoUpsidePct.toFixed(1)}% upside` : `${dawoUpsidePct.toFixed(1)}% downside`;
    const verb =
      view === "POSITIVE" ? "now screens as POSITIVE" :
      view === "NEGATIVE" ? "now screens as NEGATIVE" :
      "now screens as NEUTRAL";
    const newLeader = `${view} — at the current price our scenario triad ${verb} (${upsideTxt} vs the probability-weighted expected price), rebased to live price.`;
    const replaced = raw.replace(
      /^\s*(?:POSITIVE|NEUTRAL|NEGATIVE|BUY|HOLD|SELL)\s*[—–-]\s*[^.!?]*[.!?]/i,
      newLeader,
    );
    return replaced === raw
      ? `${newLeader} ${raw}`
      : replaced;
  })();

  // Phase 7.2 — caveats surface headwinds that couldn't be priced into
  // the DCF. Legacy (pre-7.2) rows have no caveats array.
  const caveats: Caveat[] | null = Array.isArray(ck?.caveats) ? ck.caveats : null;

  const whyNowProse =
    research?.why_now || data?.why_now || narrative?.why_now || "";

  // Macro-group conditional flags. Each group's divider renders only
  // when its group has content — avoids orphan dividers on legacy /
  // ETF rows.
  const hasReasoning =
    !!(narrative?.thesis || research?.thesis) ||
    bullCases.length > 0 ||
    bearCases.length > 0 ||
    !!ck?.variant_perception ||
    !!whyNowProse;
  const hasFalsifierRisks =
    Boolean(ck?.variant_perception) ||
    (caveats && caveats.length > 0) ||
    !!adj?.primary_risk ||
    !!ck?.primary_risk;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20, padding: "16px 0 32px" }}>
      {/* ─── 1. Merged Decision Band ──────────────────────────── */}
      {/* Single consolidated verdict strip. Replaces both the old
          ThesisDecisionBand AND the duplicate hero-style view+conviction
          summary that used to read as a near-twin of the hero ribbon. */}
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

      {/* ─── 2. Coherent Thesis Narrative ─────────────────────── */}
      {/* Single flowing section: variant-perception lede → why-now
          kicker + prose → body thesis. Replaces three previously
          parallel panels (VariantPerceptionBanner + WhyNowCallout +
          thesis-prose ResearchSection) that competed for visual weight. */}
      {hasReasoning && (
        <CoherentThesisNarrative
          variantPerception={ck?.variant_perception}
          whyNow={whyNowProse}
          thesis={rebasedThesisProse}
          citations={narrative?.citations || []}
          symbol={symbol}
          timeToCatalystDays={ck?.time_to_catalyst_days}
        />
      )}

      {/* ─── 3. Evidence ──────────────────────────────────────── */}
      <BullBearEvidence
        bullCases={bullCases}
        bearCases={bearCases}
        primaryRisk={adj?.primary_risk || ck?.primary_risk}
        keyDisagreements={adj?.key_disagreements}
      />

      {/* ─── 4. What would change our view (monitoring lens) ──── */}
      {hasFalsifierRisks && (
        <TabSectionDivider label="What would change our view" />
      )}

      {/* Phase 7.36 — falsifier panel: what holds the current view +
          what would shift it. Composed from per_scenario_assumptions +
          caveats + primary_risk + variant_perception; degrades
          gracefully when fields are absent. */}
      <ViewConditions
        view={view}
        scenarioCatalysts={
          data?.scenario_detail?.per_scenario_assumptions
            ? {
                bull: data.scenario_detail.per_scenario_assumptions.bull?.catalyst ?? null,
                base: data.scenario_detail.per_scenario_assumptions.base?.catalyst ?? null,
                bear: data.scenario_detail.per_scenario_assumptions.bear?.catalyst ?? null,
              }
            : null
        }
        caveats={caveats}
        primaryRisk={adj?.primary_risk || ck?.primary_risk}
        variantPerception={ck?.variant_perception}
      />

      {/* Phase 7.2 — risks the DCF couldn't price in. Sits under the
          same "What would change our view" divider as ViewConditions
          so the two read as the monitoring lens together. */}
      <RisksToWatch caveats={caveats} />

      <CoverageFooter data={data} tab="thesis" />

      {held && data?.monitoring && (
        <ResearchSection id="thesis-monitoring" title="Thesis monitoring" defaultCollapsed>
          <pre
            style={{
              fontSize: "0.76rem",
              color: "var(--muted)",
              lineHeight: 1.5,
              whiteSpace: "pre-wrap",
              fontFamily: "inherit",
            }}
          >
            {JSON.stringify(data.monitoring, null, 2)}
          </pre>
        </ResearchSection>
      )}
    </div>
  );
}

function extractCases(
  enriched: any,
  fallback: any,
): BullBearCase[] {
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
      typeof c === "string" ? { title: null, body: c } : { title: c?.title, body: c?.body },
    );
  }
  return [];
}
