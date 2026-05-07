"use client";

/**
 * ThesisTab — Phase 7 PR2 replacement for the legacy Thesis content.
 *
 * Composes:
 *   1. VariantPerceptionBanner
 *   2. ThreeViewsPanel (Dawo / Consensus / Street gauges)
 *   3. BullBearEvidence (bull + bear columns with filing pills)
 *   4. Thesis prose + Why Now (collapsible)
 *   5. Thesis monitoring (held only)
 */

import React from "react";
import { VariantPerceptionBanner } from "../thesis/VariantPerceptionBanner";
import { BullBearEvidence, type BullBearCase } from "../thesis/BullBearEvidence";
import { CitedProse } from "../thesis/CitedProse";
import { ThesisDecisionBand } from "../thesis/ThesisDecisionBand";
import { WhyNowCallout } from "../thesis/WhyNowCallout";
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
  // the hero (`ViewPanel`) and the thesis Three-Views ring. Before this
  // fix the hero showed `expected_price` (probability-weighted blend)
  // while the Three-Views ring showed `target_base` (DCF-base scenario),
  // producing contradictions like "$71.63 (multi-method)" and "$66.57
  // (multi-method)" labelled identically. Read `expected_price` first,
  // fall through to `target_base` on legacy rows without a reconciled
  // blend. Hero uses the same cascade in SymbolHero.
  const expectedPrice: number | null =
    data?.target_range?.expected ??
    research?.target_range?.expected ??
    ck?.expected_price ??
    null;
  const dawoHeadlineTarget: number | null = expectedPrice ?? targetBase;

  // Dawo's upside % — prefer server-computed (expected-price-based) value;
  // fall back to a compute vs the unified headline target above.
  // Consumed by VariantPerceptionBanner. Consensus/street upside chips
  // moved to the hero TargetStrip (Phase 7.7g) so they're not computed
  // here anymore.
  const dawoUpsidePct: number | null =
    typeof research?.upside_pct === "number"
      ? research.upside_pct * 100
      : typeof price === "number" && price > 0 && typeof dawoHeadlineTarget === "number"
      ? ((dawoHeadlineTarget - price) / price) * 100
      : null;

  // Downside % (bear scenario vs current)
  const bearPrice: number | null =
    data?.scenarios?.bear?.price ?? ck?.stress_summary?.min_price ?? null;
  const downsidePct: number | null =
    typeof price === "number" && price > 0 && typeof bearPrice === "number"
      ? ((price - bearPrice) / price) * 100
      : null;

  // Bull / bear cases: prefer enriched ck.bull_champion / adversarial_challenge,
  // fall back to plain narrative.bull_cases / bear_cases
  const bullCases: BullBearCase[] = extractCases(ck?.bull_champion, narrative?.bull_cases);
  const bearCases: BullBearCase[] = extractCases(ck?.adversarial_challenge, narrative?.bear_cases);

  // Phase 7.34/Bug 3a — recompute the view label client-side when the
  // hero rebased it. The narrative composer baked the persisted
  // (analysis-time) view into the thesis prose's leading clause; if
  // the hero now shows a rebased view because price drifted, the
  // prose contradicts it (LCID hero says POSITIVE +85%; prose says
  // NEUTRAL — fairly valued). Mirror the SymbolHero rebase logic
  // (Phase 7.30) so prose and hero agree.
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
  // assessment was rebased to live price. Pure regex on the prose;
  // narrative.thesis remains unchanged downstream of this component.
  const rebasedThesisProse: string = (() => {
    const raw = narrative?.thesis || research?.thesis || "";
    if (!rebased || typeof dawoUpsidePct !== "number" || !Number.isFinite(dawoUpsidePct)) {
      return raw;
    }
    if (!raw) return raw;
    // Match an opening "POSITIVE — ..." / "NEUTRAL — ..." / "NEGATIVE — ..."
    // (en/em dash and ASCII hyphen all OK) up to the end of that sentence.
    // Replace with a rebased leader that says the assessment is live-rebased.
    const upsideTxt =
      dawoUpsidePct >= 0 ? `+${dawoUpsidePct.toFixed(1)}% upside` : `${dawoUpsidePct.toFixed(1)}% downside`;
    const verb =
      view === "POSITIVE" ? "now screens as POSITIVE" :
      view === "NEGATIVE" ? "now screens as NEGATIVE" :
      "now screens as NEUTRAL";
    const newLeader = `${view} — at the current price our scenario triad ${verb} (${upsideTxt} vs the probability-weighted expected price), rebased to live price.`;
    // Replace any leading "WORD — ..." up to the first sentence boundary.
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

  // Phase P — pre-scan why_now for [^N] markers so the consolidated
  // bibliography under the main prose includes them.
  const whyNowProse =
    research?.why_now || data?.why_now || narrative?.why_now || "";
  const whyNowCitedIds = (() => {
    const out: number[] = [];
    const re = /\[\^(\d+(?:\s*,\s*\^?\d+)*)\]/g;
    let m: RegExpExecArray | null;
    while ((m = re.exec(whyNowProse)) !== null) {
      m[1]
        .split(",")
        .map((s) => s.trim().replace(/^\^/, ""))
        .map((s) => parseInt(s, 10))
        .filter((n) => Number.isInteger(n) && n > 0)
        .forEach((n) => out.push(n));
    }
    return out;
  })();

  // Phase P — narrative-arc grouping (decision → reasoning → falsifier
  // & risks). Each macro group is preceded by a small uppercase divider
  // so the reading order reads as a sell-side note rather than a flat
  // list of panels. Dividers hide individually when their group has no
  // content (graceful absence on legacy / ETF rows).
  const hasDecisionFrame =
    !!ck?.variant_perception ||
    !!whyNowProse ||
    typeof expectedPrice === "number";
  const hasReasoning =
    !!(narrative?.thesis || research?.thesis) ||
    bullCases.length > 0 ||
    bearCases.length > 0;
  const hasFalsifierRisks =
    Boolean(ck?.variant_perception) ||
    (caveats && caveats.length > 0) ||
    !!adj?.primary_risk ||
    !!ck?.primary_risk;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20, padding: "16px 0 32px" }}>
      {/* ─── Decision frame ──────────────────────────────────── */}
      {hasDecisionFrame && (
        <TabSectionDivider label="Decision frame" />
      )}

      <ThesisDecisionBand
        view={view}
        expectedPrice={expectedPrice}
        upsidePct={dawoUpsidePct}
        currentPrice={price}
        bearPrice={
          data?.scenario_detail?.per_scenario_blended_prices?.bear ??
          data?.scenarios?.bear?.price ??
          ck?.stress_summary?.min_price ??
          null
        }
        basePrice={
          data?.scenario_detail?.per_scenario_blended_prices?.base ??
          data?.scenarios?.base?.price ??
          targetBase
        }
        bullPrice={
          data?.scenario_detail?.per_scenario_blended_prices?.bull ??
          data?.scenarios?.bull?.price ??
          null
        }
        riskRewardRatio={ck?.risk_reward_ratio}
      />

      {whyNowProse && (
        <WhyNowCallout
          whyNow={whyNowProse}
          citations={narrative?.citations || []}
          symbol={symbol}
          timeToCatalystDays={ck?.time_to_catalyst_days}
        />
      )}

      <VariantPerceptionBanner
        variantPerception={ck?.variant_perception}
        upsidePct={dawoUpsidePct}
        downsidePct={downsidePct}
        riskRewardRatio={ck?.risk_reward_ratio}
        timeToCatalystDays={ck?.time_to_catalyst_days}
        scenarioCatalysts={
          data?.scenario_detail?.per_scenario_assumptions
            ? {
                bull: data.scenario_detail.per_scenario_assumptions.bull?.catalyst ?? null,
                base: data.scenario_detail.per_scenario_assumptions.base?.catalyst ?? null,
                bear: data.scenario_detail.per_scenario_assumptions.bear?.catalyst ?? null,
              }
            : null
        }
        citations={narrative?.citations || []}
        symbol={symbol}
      />

      {/* ─── Reasoning ───────────────────────────────────────── */}
      {hasReasoning && <TabSectionDivider label="Reasoning" />}

      {(narrative?.thesis || research?.thesis) && (
        <ResearchSection id="thesis-prose" title="Thesis" >
          {/* Phase O — `highlightNumbers` bolds dollar amounts and
              percentages so numeric anchors pop out of the prose;
              `extraCitedIds` includes any [^N] referenced in why_now
              so the consolidated bibliography covers both blocks;
              `excludeKinds: ["internal_scenario"]` drops bibliography
              entries that echo scenario catalysts shown elsewhere;
              `groupBibliographyByKind` sorts entries by source kind. */}
          <CitedProse
            prose={rebasedThesisProse}
            citations={narrative?.citations || []}
            symbol={symbol}
            highlightNumbers
            extraCitedIds={whyNowCitedIds}
            excludeKinds={["internal scenario", "scenario_"]}
            groupBibliographyByKind
            // Phase O4c — rename to "Cited evidence" to distinguish from
            // CoverageFooter's "Sources" pill row (data-pipeline level)
            // and "Based on" (signal coverage list). All three exist on
            // the Thesis tab; previously two of them said "Sources".
            bibliographyHeading="Cited evidence"
          />
        </ResearchSection>
      )}

      <BullBearEvidence
        bullCases={bullCases}
        bearCases={bearCases}
        primaryRisk={adj?.primary_risk || ck?.primary_risk}
        keyDisagreements={adj?.key_disagreements}
      />

      {/* ─── Falsifier & risks ───────────────────────────────── */}
      {hasFalsifierRisks && (
        <TabSectionDivider label="What would change the view" />
      )}

      {/* Phase 7.36 — falsifier panel: what conditions hold the current
          view, what would shift it more constructive, what would shift
          it cautious. Composed from existing data (per_scenario_assumptions
          + caveats + primary_risk + variant_perception); degrades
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

      {/* Phase 7.2 — risks the DCF couldn't price in. Rendered as a
          deliberately separate panel from bull/bear evidence so users see
          that these are explicit caveats, not direction overrides. */}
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

// Phase 7.23 — `StalePrewrittenProseBanner` + `detectEmbeddedView` were
// deleted. The backend narrative composer now regenerates thesis prose
// AFTER reconciliation, so the frontend no longer has to detect or
// disclose pre-reconciliation drift.

function extractCases(
  enriched: any,
  fallback: any,
): BullBearCase[] {
  if (enriched && Array.isArray(enriched.items) && enriched.items.length > 0) {
    // Phase 7.24/Bug 8 — filing-cited items (preferred path).
    return enriched.items.map((it: any) => ({
      title: it.title || null,
      body: it.body || it.description || null,
      peer_analog: it.peer_analog || null,
      source_line: it.source_line || it.filing_evidence || null,
      source_url: it.source_url || null,
      category: it.category || null,
    }));
  }
  // Phase GG3 — when filing-cited items are absent (filing_risk_factors /
  // filing_opportunities returned no entries for this symbol — observed
  // MSFT 2026-05-07), fall back to the agent's LLM-authored narrative
  // arguments. adversarial_challenge.rebuttals carries 3-5 detailed bear
  // arguments with severity + targeted assumption; bull_champion.reinforcements
  // mirrors that for bull side. These are real evidence, just not filing-anchored.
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

// Phase R1 — TabSectionDivider extracted to ./TabSectionDivider.tsx
// for reuse across ThesisTab + ValuationTab.
