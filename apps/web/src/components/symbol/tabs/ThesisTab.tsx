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
import { CoverageFooter } from "../shared/CoverageFooter";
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
          <StalePrewrittenProseBanner
            prose={narrative?.thesis || research?.thesis}
            reconciledView={view}
          />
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

/**
 * Phase 7.7e — when the LA-generated thesis prose embeds a view keyword
 * ("positive", "bullish", "buy", "negative", "bearish", "sell") that
 * contradicts the reconciled verdict shown in the hero, surface a small
 * banner so the reader doesn't have to detect the contradiction
 * themselves.
 *
 * The prose is written before scorecard reconciliation; if the
 * adversarial challenge or optionality add-on flips the view, the
 * narrative text can lag. Root fix is backend regeneration — this is
 * the honest stopgap disclosure.
 */
function StalePrewrittenProseBanner({
  prose,
  reconciledView,
}: {
  prose: string;
  reconciledView: string;
}) {
  if (!prose || !reconciledView) return null;
  const proseLower = prose.toLowerCase();
  const view = reconciledView.toUpperCase();

  // Keyword sets — deliberately narrow. Match only whole-word mentions
  // of a view stance so passing phrasing like "bullish catalysts in a
  // NEUTRAL setup" doesn't false-positive.
  const embeddedView = detectEmbeddedView(proseLower);
  if (!embeddedView || embeddedView === view) return null;

  return (
    <div
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: 8,
        padding: "8px 12px",
        marginBottom: 12,
        background: "rgba(251, 191, 36, 0.08)",
        border: "1px solid rgba(251, 191, 36, 0.3)",
        borderRadius: 8,
        fontSize: "0.74rem",
        color: "var(--text)",
        lineHeight: 1.45,
      }}
    >
      <span aria-hidden style={{ fontSize: "0.85rem", lineHeight: 1 }}>
        ⓘ
      </span>
      <span>
        The narrative below calls a <b>{embeddedView}</b> view; the reconciled verdict
        in the hero is <b>{view}</b>. The prose reflects the pre-reconciliation draft —
        headline numbers, scenarios, and scorecard are authoritative.
      </span>
    </div>
  );
}

function detectEmbeddedView(proseLower: string): "POSITIVE" | "NEGATIVE" | null {
  // Use word boundaries so we match "POSITIVE view" but not words
  // containing the substring (e.g. "buy-side", "bull market"). We look
  // for the strongest signal first — explicit view-stance keywords.
  const posPattern = /\b(positive|bullish|buy)\b/;
  const negPattern = /\b(negative|bearish|sell)\b/;
  const hasPos = posPattern.test(proseLower);
  const hasNeg = negPattern.test(proseLower);
  // Prose mentions both — can't unambiguously flag as stale.
  if (hasPos && hasNeg) return null;
  if (hasPos) return "POSITIVE";
  if (hasNeg) return "NEGATIVE";
  return null;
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
