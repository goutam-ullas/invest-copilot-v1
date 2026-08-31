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
import { useRedesign } from "@/lib/useRedesign";
// 2026-05-15 follow-up: hero `ViewRibbon` is global across all 3 tabs,
// so the Thesis tab leads with narrative content rather than restating
// the verdict. MethodologySummary at the top sets the modeling frame
// in one line; ViewPosture above the walkthrough gives a 3-column
// at-a-glance read of bear/base/bull catalysts.
import { CoherentThesisNarrative } from "../thesis/CoherentThesisNarrative";
import { ConvictionTimeline } from "../ConvictionTimeline";
import { EarningsRecap } from "../EarningsRecap";
import { EquityGrantsSection } from "../PositionBlock";
import { AssumptionHandlesForSymbol } from "../scenarios/AssumptionHandlesForSymbol";
import { ComposedCases } from "../scenarios/ComposedCases";
import { ScenarioWalkthrough } from "../scenarios/ScenarioWalkthrough";
import { ViewPosture } from "../scenarios/ViewPosture";
import { Section } from "../system/Section";
import { SectionActions } from "../SectionActions";
import { Card } from "../system/Card";
import { TYPE, SPACE } from "../system/tokens";
import type { BullBearCase } from "../thesis/bullBearTypes";
import { extractCases } from "../thesis/extractCases";
import type { Caveat } from "@/lib/symbolTypes";

export type ScenariosTabProps = {
  data: any;
  held: boolean;
  symbol: string;
  onAskDawo?: (prompt: string) => void;
};

export function ScenariosTab({ data, held, symbol, onAskDawo }: ScenariosTabProps) {
  const rd = useRedesign();
  const research = data?.research || {};
  const narrative = data?.narrative || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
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
  // Base case has no precompute tool (no base_champion) — the analyst
  // authors base_cases directly on finalize_report. Fallback-only extract.
  const baseCases: BullBearCase[] = extractCases(
    null,
    narrative?.base_cases,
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
    // Replace the leading "VERDICT — first sentence." of the raw thesis. A
    // sentence end is .!? FOLLOWED BY whitespace or end-of-string — a period
    // sitting between digits ($290.30) is part of a number, not a terminator.
    // The old `[^.!?]*[.!?]` stopped at the "." in "$290.30", leaving the
    // dangling "30 (+46.4% …)" mashed onto newLeader ("…live price.30 …").
    // The function replacer keeps any `$` in newLeader literal.
    const replaced = raw.replace(
      /^\s*(?:POSITIVE|NEUTRAL|NEGATIVE|BUY|HOLD|SELL)\s*[—–-]\s*(?:[^.!?]|[.!?](?!\s|$))*[.!?](?=\s|$)/i,
      () => newLeader,
    );
    return replaced === raw ? `${newLeader} ${raw}` : replaced;
  })();

  const caveats: Caveat[] | null = Array.isArray(ck?.caveats) ? ck.caveats : null;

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
    bearCases.length > 0 ||
    baseCases.length > 0;

  // Per-scenario catalysts for the ViewPosture strip.
  const sa = data?.scenario_detail?.per_scenario_assumptions || null;
  const bearCatalyst: string | null = sa?.bear?.catalyst ?? null;
  const baseCatalyst: string | null = sa?.base?.catalyst ?? null;
  const bullCatalyst: string | null = sa?.bull?.catalyst ?? null;
  const hasPosture = !!(bearCatalyst || baseCatalyst || bullCatalyst);

  // The thesis prose IS the lead of the Why section under the redesign — the
  // Brief's own "Why" header sits above it, so we render the full prose directly
  // (no one-line tagline repeating its first sentence, no collapsed "Show"
  // burying the better read). Held in a const so flag-off renders the same node
  // inline (with its own "Our thesis" chrome) and flag-on renders it `hideTitle`.
  const thesisProps = {
    whyNow: whyNowProse,
    thesis: rebasedThesisProse,
    citations: narrative?.citations || [],
    symbol,
    timeToCatalystDays: ck?.time_to_catalyst_days,
  };
  const thesisNode = hasNarrative ? <CoherentThesisNarrative {...thesisProps} /> : null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.xl, padding: "4px 0 32px" }}>
      {/* (Methodology one-liner removed in the flowing-brief redesign — the full
          methodology block lives in the Valuation section just below, so showing
          a one-liner here would duplicate it in the same scroll.) */}

      {/* View ↔ target divergence — the "fair value with large upside"
          tension (e.g. NEUTRAL but +46% expected), shown honestly. */}
      {data?.view_target_divergence?.reason && (
        <Card accent="caution" tint="caution" gap={SPACE.xs}>
          <div style={TYPE.body}>
            <strong>Heads up — view vs. target:</strong>{" "}
            {data.view_target_divergence.reason}
          </div>
        </Card>
      )}

      {/* The thesis answer. The Brief's own "Why" header leads the section; the
          full thesis prose flows directly beneath it — no one-line tagline
          repeating the prose's first sentence, no collapsed "Show" burying the
          better read. `hideTitle` drops CoherentThesisNarrative's own "Our thesis"
          heading so the section reads as one clean thesis under a single header.
          Flag-off renders the prose inline as before (with its own "Our thesis"
          chrome), byte-identical. (Variant perception leads the hero.) */}
      {rd
        ? hasNarrative && <CoherentThesisNarrative {...thesisProps} hideTitle />
        : thesisNode}

      {/* How Dawo's view evolved — the conviction/verdict timeline (trust
          signal). Self-fetches; renders nothing until ≥2 tracked runs. */}
      <ConvictionTimeline symbol={symbol} />

      {/* Earnings-season recap — last print vs Dawo's pre-earnings call.
          Self-fetches; renders nothing without a recent report. */}
      <EarningsRecap symbol={symbol} />

      {/* What would change our view — 3-column bear / base / bull. */}
      {hasPosture && (
        <Section
          title="What would change our view"
          id="view_conditions"
          label="what would change the view"
          actions={<SectionActions sectionId="view_conditions" label="what would change the view" symbol={symbol} onAskDawo={onAskDawo} />}
        >
          <ViewPosture
            bearCatalyst={bearCatalyst}
            baseCatalyst={baseCatalyst}
            bullCatalyst={bullCatalyst}
          />
        </Section>
      )}

      {/* The engine-priced cases, ahead of the authored ones.
          These two blocks answer the same question from opposite directions.
          Below, the analyst's scenarios carry the reasoning and their prices
          come from assumptions the agent authored — which gate 2.9 measured as
          unstable across replicates of identical evidence. Here, the model
          supplies only the driver names and their direction and every number is
          a measured shock to the cash-flow model. Step 4 of the pipeline
          repoints the block below onto these numbers; until then both are
          shown, in that order, rather than one silently overwriting the
          other. */}
      <ComposedCases symbol={symbol} />

      {/* Handles on the assumptions those cases are built from. Directly
          beneath them, because the whole value is watching the three numbers
          above move when you change what you believe — put in a separate tab
          it becomes a feature nobody finds. */}
      <AssumptionHandlesForSymbol symbol={symbol} />

      {/* Scenarios in depth — the centerpiece. */}
      {hasScenarios && (
        <Section
          title="Scenarios in depth"
          subtitle="Bull, base and bear — each with its catalyst, assumptions, evidence and valuation."
          id="scenarios"
          label="the scenarios"
          actions={<SectionActions sectionId="scenarios" label="the scenarios" symbol={symbol} onAskDawo={onAskDawo} />}
        >
          <ScenarioWalkthrough
            bullCases={bullCases}
            bearCases={bearCases}
            baseCases={baseCases}
            scenarioDetail={data?.scenario_detail || null}
            legacyScenarios={data?.scenarios || null}
            checklist={ck}
            currentPrice={price}
            variantPerception={ck?.variant_perception}
            caveats={caveats}
            symbol={symbol}
          />
        </Section>
      )}

      {/* (The LA-authored primary risk moved to "What's next" so the brief's
          risk discussion lives in one place — see CatalystsTab.) */}

      {/* Your equity grants — track unvested RSU/ESPP so concentration counts
          your true exposure (held names only). Re-homed here from the legacy
          SymbolCard so it's visible on the default deep-dive. */}
      {held && (
        <Section
          title="Your equity grants"
          subtitle="Track unvested RSUs/ESPP so Dawo counts your true single-name exposure — not just the broker-reported shares."
          collapsible
        >
          <EquityGrantsSection symbol={symbol} />
        </Section>
      )}

      {/* Sources & independence moved to its own dedicated section at the END
          of the brief (SymbolPage FlowSection id="sources" + a 6th rail tab) so
          it no longer sits expanded mid-Why. The thesis prose still carries
          inline citation chips. */}
    </div>
  );
}

// Mirrors the existing ThesisTab helper. Kept inline (same shape +
// fallbacks) so removing ThesisTab doesn't strand the logic.
