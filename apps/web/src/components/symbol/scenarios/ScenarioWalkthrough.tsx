"use client";

/**
 * ScenarioWalkthrough — 2026-05-15.
 *
 * The centerpiece of the redesigned Scenarios tab. Renders three
 * `ScenarioCard`s (bear / base / bull) in a vertical stack, each
 * containing everything needed to mentally complete that scenario's
 * story.
 *
 * Replaces what used to be scattered across:
 *   - Thesis tab `BullBearEvidence` (cases with citations)
 *   - Thesis tab `ViewConditions` ("what would change the view")
 *   - Valuation tab `ScenarioAnalysisPanel` (assumptions + method prices)
 *
 * All input data comes from the same `data` object the parent tab gets;
 * this component does the shaping internally so the parent stays thin.
 */

import React from "react";
import { useRedesign } from "@/lib/useRedesign";
import { ScenarioCard } from "./ScenarioCard";
import { MacroTiltLine } from "./MacroTiltLine";
import {
  bucketCasesByScenario,
  pickAssumptions,
  pickBlendedPrice,
  pickMethodPrices,
  pickProbabilities,
  type ScenarioKind,
} from "./scenarioFilters";
import type { BullBearCase } from "../thesis/bullBearTypes";
import type { ScenarioDetail, Caveat, MacroTilt } from "@/lib/symbolTypes";

export type ScenarioWalkthroughProps = {
  bullCases: BullBearCase[];
  bearCases: BullBearCase[];
  baseCases?: BullBearCase[];
  scenarioDetail: ScenarioDetail | null;
  legacyScenarios: any;
  checklist: any;
  currentPrice: number | null;
  variantPerception?: string | null;
  caveats?: Caveat[] | null;
  symbol?: string;
};

export function ScenarioWalkthrough({
  bullCases,
  bearCases,
  baseCases,
  scenarioDetail,
  legacyScenarios,
  checklist,
  currentPrice,
  variantPerception,
  caveats,
  symbol,
}: ScenarioWalkthroughProps) {
  const rd = useRedesign();
  const bucketed = bucketCasesByScenario(bullCases, bearCases, baseCases);
  const probs = pickProbabilities(checklist, legacyScenarios);

  // Macro Research Desk — Track A1. When the current regime moved these odds,
  // surface a single research-framed line so the reader knows the bull/base/
  // bear weights below already INCLUDE a macro adjustment. Provenance is
  // persisted at checklist.macro_tilt (backend evidence.py + persist_verdict);
  // absent on rows where the tilt flag was off or no tilt applied. Gated on
  // the redesign flag + degrades to nothing when missing.
  const macroTilt: MacroTilt | null =
    rd && checklist && typeof checklist === "object"
      ? (checklist.macro_tilt as MacroTilt | null) ?? null
      : null;

  // "What changes this scenario" framing per kind:
  //   - bull: strengthens if (catalyst + variant_perception if upside-leaning)
  //   - base: holds while (catalyst — the central case)
  //   - bear: triggers if (catalyst + caveats)
  const bearCaveatBullets = (caveats || [])
    .filter((c) => c && typeof c.description === "string")
    .map((c) => c.description);

  const cards: { kind: ScenarioKind; conditionsLabel: string; conditionsText: string | null; defaultExpanded: boolean; caveatBullets?: string[] }[] = [
    {
      kind: "bear",
      conditionsLabel: "Triggers if",
      conditionsText: scenarioDetail?.per_scenario_assumptions?.bear?.catalyst || null,
      defaultExpanded: false,
      caveatBullets: bearCaveatBullets.length > 0 ? bearCaveatBullets : undefined,
    },
    {
      kind: "base",
      conditionsLabel: "Holds while",
      conditionsText:
        scenarioDetail?.per_scenario_assumptions?.base?.catalyst ||
        (typeof variantPerception === "string" ? variantPerception : null),
      defaultExpanded: false,
    },
    {
      kind: "bull",
      conditionsLabel: "Strengthens if",
      conditionsText: scenarioDetail?.per_scenario_assumptions?.bull?.catalyst || null,
      defaultExpanded: false,
    },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      {/* How the macro regime moved these odds — an explanation of the
          weights below (they already include the adjustment), not advice. */}
      <MacroTiltLine tilt={macroTilt} />
      {cards.map(({ kind, conditionsLabel, conditionsText, defaultExpanded, caveatBullets }) => (
        <ScenarioCard
          key={kind}
          kind={kind}
          blendedPrice={pickBlendedPrice(scenarioDetail, legacyScenarios, kind)}
          probability={probs[kind]}
          currentPrice={currentPrice}
          assumptions={pickAssumptions(scenarioDetail, kind)}
          methodPrices={pickMethodPrices(scenarioDetail, kind)}
          supportingCases={bucketed[kind]}
          conditionsLabel={conditionsLabel}
          conditionsText={conditionsText}
          caveatBullets={caveatBullets}
          defaultExpanded={defaultExpanded}
          symbol={symbol}
        />
      ))}
    </div>
  );
}
