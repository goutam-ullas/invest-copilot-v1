"use client";

import { HistoricalReplayResult } from "@/components/analysis/HistoricalReplayResult";
import { MonteCarloResult } from "@/components/analysis/MonteCarloResult";
import { StressTestResult } from "@/components/analysis/StressTestResult";

/**
 * Phase 7.55-E3 — chat tool-result router.
 *
 * Replaces the legacy `<pre>JSON</pre>` dump that chat surfaced for
 * risk-tool results. Same components used in the Risk-section panels
 * are now mounted inline inside chat — users see the daily NAV chart,
 * probability cone, and stress waterfall without leaving the
 * conversation.
 *
 * Returns `null` if the tool isn't a recognized risk tool — the caller
 * falls back to the existing JSON renderer.
 */

type Props = {
  tool: string;
  result: any;
  onOpenResearch?: (symbol: string) => void;
  onAskDawo?: (question: string) => void;
};

export function RiskToolResultCard({ tool, result, onOpenResearch, onAskDawo }: Props) {
  if (!result || typeof result !== "object") return null;

  // Tool name mapping — matches the registrations in copilot_tools.py.
  switch (tool) {
    case "historical_scenario_replay":
      return <HistoricalReplayResult data={result} onOpenResearch={onOpenResearch} />;
    case "monte_carlo_simulation":
      return <MonteCarloResult data={result} onAskDawo={onAskDawo} />;
    case "stress_test":
      // StressTestResult expects `data.scenarios` keyed by scenario id.
      // Tool returns either single scenario or `data.scenarios` for "all".
      // Adapt single-scenario shape so the component renders cleanly.
      if (result.scenarios && typeof result.scenarios === "object") {
        return (
          <StressTestResult
            data={result}
            onOpenResearch={onOpenResearch ?? (() => {})}
            onAskDawo={onAskDawo}
          />
        );
      }
      // Single-scenario response — wrap into the multi-scenario shape.
      if (result.scenario && (result.estimated_total_loss != null || result.worst_positions)) {
        const wrapped = {
          ...result,
          scenarios: {
            [result.scenario_id || "current"]: result,
          },
        };
        return (
          <StressTestResult
            data={wrapped}
            onOpenResearch={onOpenResearch ?? (() => {})}
            onAskDawo={onAskDawo}
          />
        );
      }
      return null;
    default:
      return null;
  }
}


/**
 * Convenience predicate — returns true when the tool name is one we
 * have a rich renderer for. Lets the caller short-circuit the JSON
 * fallback without rendering anything.
 */
export function hasRichRenderer(tool: string): boolean {
  return (
    tool === "historical_scenario_replay" ||
    tool === "monte_carlo_simulation" ||
    tool === "stress_test"
  );
}
