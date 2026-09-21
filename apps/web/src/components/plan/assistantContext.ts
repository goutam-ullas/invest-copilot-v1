import type { StageKey } from "./StageRail";

export type PlanAssistantContext = {
  stage: StageKey;
  hasTarget: boolean;
  hasDecisionIntent?: boolean;
  focusTaxCostMap?: boolean;
};

export function planStageName(stage: StageKey): string {
  if (stage === "lab") return "Build";
  if (stage === "target") return "Your policy";
  if (stage === "path") return "Getting there";
  return "What to watch";
}
