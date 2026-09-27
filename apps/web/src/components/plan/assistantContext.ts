import type { StageKey } from "./StageRail";
import type { DecisionAssistantContext } from "@/lib/advisorContext";

export type PlanAssistantContext = DecisionAssistantContext & { stage: StageKey };

export function planStageName(stage: StageKey): string {
  if (stage === "lab") return "Exposure";
  if (stage === "target") return "Target";
  if (stage === "path") return "Route";
  return "Save & watch";
}
