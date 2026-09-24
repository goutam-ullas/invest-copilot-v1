import type { StageKey } from "./StageRail";

export type PlanAssistantContext = {
  stage: StageKey;
  hasTarget: boolean;
  hasDecisionIntent?: boolean;
  focusTaxCostMap?: boolean;
};

export function planStageName(stage: StageKey): string {
  if (stage === "lab") return "Exposure";
  if (stage === "target") return "Target";
  if (stage === "path") return "Route";
  return "Save & watch";
}
