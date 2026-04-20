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
import { ThreeViewsPanel } from "../thesis/ThreeViewsPanel";
import { BullBearEvidence, type BullBearCase } from "../thesis/BullBearEvidence";
import { RisksToWatch } from "../thesis/RisksToWatch";
import { ResearchSection } from "@/components/research/ResearchSection";
import type { Caveat } from "@/lib/symbolTypes";

export type ThesisTabProps = {
  data: any;
  held: boolean;
};

export function ThesisTab({ data, held }: ThesisTabProps) {
  const research = data?.research || {};
  const narrative = data?.narrative || {};
  const ck = research?.checklist_json || data?.checklist_json || {};
  const debate = data?.debate || ck?.debate || {};
  const adj = debate?.adjudication || {};

  // Identity derivations
  const view: string = research?.analyst_view || research?.view || "NEUTRAL";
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
  // fall back to a compute vs the unified headline target above, NOT
  // target_base alone, so hero and Three-Views upside match as well.
  const dawoUpsidePct: number | null =
    typeof research?.upside_pct === "number"
      ? research.upside_pct * 100
      : typeof price === "number" && price > 0 && typeof dawoHeadlineTarget === "number"
      ? ((dawoHeadlineTarget - price) / price) * 100
      : null;

  const consensusUpsidePct: number | null =
    typeof price === "number" && price > 0 && typeof ck?.sell_side_pt === "number"
      ? ((ck.sell_side_pt - price) / price) * 100
      : null;

  const streetUpsidePct: number | null =
    typeof price === "number" && price > 0 && typeof ck?.sell_side_pt_high === "number"
      ? ((ck.sell_side_pt_high - price) / price) * 100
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

  // Phase 7.2 — caveats surface headwinds that couldn't be priced into
  // the DCF. Legacy (pre-7.2) rows have no caveats array.
  const caveats: Caveat[] | null = Array.isArray(ck?.caveats) ? ck.caveats : null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20, padding: "16px 0 32px" }}>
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
      />

      {/* Phase 7.7b \u2014 also thread the dollar targets alongside the
          upside %. The prices are already in the response (target_base +
          sell_side_pt + sell_side_pt_high); the old panel rendered only
          the percentages, leaving users to guess the $ anchors. */}
      <ThreeViewsPanel
        view={view}
        dawoUpsidePct={dawoUpsidePct}
        consensusUpsidePct={consensusUpsidePct}
        streetUpsidePct={streetUpsidePct}
        dawoTargetPrice={dawoHeadlineTarget}
        consensusTargetPrice={typeof ck?.sell_side_pt === "number" ? ck.sell_side_pt : null}
        streetTargetPrice={typeof ck?.sell_side_pt_high === "number" ? ck.sell_side_pt_high : null}
        dawoTriadSource={ck?.triad_source ?? null}
      />

      <BullBearEvidence
        bullCases={bullCases}
        bearCases={bearCases}
        primaryRisk={adj?.primary_risk || ck?.primary_risk}
        keyDisagreements={adj?.key_disagreements}
      />

      {/* Phase 7.2 — risks the DCF couldn't price in. Rendered as a
          deliberately separate panel from bull/bear evidence so users see
          that these are explicit caveats, not direction overrides. */}
      <RisksToWatch caveats={caveats} />

      {(narrative?.thesis || research?.thesis) && (
        <ResearchSection id="thesis-prose" title="Thesis" >
          <div style={{ fontSize: "0.88rem", color: "var(--text)", lineHeight: 1.6, whiteSpace: "pre-wrap" }}>
            {narrative?.thesis || research?.thesis}
          </div>
          {(research?.why_now || data?.why_now || narrative?.why_now) && (
            <div style={{ marginTop: 12, padding: "10px 12px", background: "var(--card2, #1a1c20)", borderRadius: 8 }}>
              <div
                style={{
                  fontSize: "0.58rem",
                  textTransform: "uppercase",
                  letterSpacing: "0.06em",
                  color: "var(--muted)",
                  marginBottom: 4,
                  fontWeight: 700,
                }}
              >
                Why now
              </div>
              <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.5 }}>
                {research?.why_now || data?.why_now || narrative?.why_now}
              </div>
            </div>
          )}
        </ResearchSection>
      )}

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
    }));
  }
  if (Array.isArray(fallback)) {
    return fallback.map((c: any) =>
      typeof c === "string" ? { title: null, body: c } : { title: c?.title, body: c?.body },
    );
  }
  return [];
}
