"use client";

import { HistoricalReplayResult } from "@/components/analysis/HistoricalReplayResult";
import { MonteCarloResult } from "@/components/analysis/MonteCarloResult";
import { StressTestResult } from "@/components/analysis/StressTestResult";
// 2026-05-15 — forensic_check now has a rich inline renderer matching
// the visual language of the per-symbol Financials tab. Replaces the
// previous JSON-dump fallback.
import { ForensicResultCard } from "./ForensicResultCard";
// Phase 8.1 Day 3 — compare_symbols fans out parallel per-symbol
// research and renders a symbol × dimension matrix.
import { CompareResultCard } from "./CompareResultCard";
// Phase 8.1 follow-up — portfolio_summary visual card (performance
// tiles + concentration + sector mix + risk flags + missing sectors).
// Replaces the previous JSON-dump fallback.
import { PortfolioSummaryResult } from "./PortfolioSummaryResult";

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

  // Phase HH1 — detect error-shape responses at the router level and
  // render a compact inline pill instead of routing to the result
  // component (which would render a full empty-state panel).
  //
  // Why: when the chat agent runs all three risk tools per the Phase
  // E4b orchestration mandate but one or two return errors (e.g. MC
  // can't find holdings with ≥60d history while stress_test reads
  // the same portfolio fine), the user previously saw 2-3 stacked
  // panels with prominent "No holdings found" / "No portfolio data"
  // empty states. The pill keeps the failure visible (so the user
  // knows that tool didn't run) without dominating the chat surface.
  // The agent's text synthesis carries the narrative.
  //
  // Detection: monte_carlo returns {ok: false, error}. Replay returns
  // {error} without daily_nav. Stress doesn't return error today but
  // we guard for future — error + no scenarios → suppress.
  const hasError =
    result.ok === false ||
    (result.error && !result.daily_nav && !result.scenarios);
  if (hasError) {
    const toolLabel =
      tool === "monte_carlo_simulation" ? "Monte Carlo"
      : tool === "historical_scenario_replay" ? "Historical Replay"
      : tool === "stress_test" ? "Stress test"
      : tool;
    const errorMsg = (typeof result.error === "string" && result.error)
      ? result.error
      : "no data";
    return (
      <div
        style={{
          padding: "4px 10px",
          fontSize: "0.78rem",
          opacity: 0.7,
          fontStyle: "italic",
          color: "var(--text-soft, #c8ccd1)",
        }}
      >
        {toolLabel} couldn’t run: {errorMsg}
      </div>
    );
  }

  // Tool name mapping — matches the registrations in copilot_tools.py.
  switch (tool) {
    case "compare_symbols":
      return <CompareResultCard data={result} onOpenResearch={onOpenResearch} />;
    case "portfolio_summary":
      return <PortfolioSummaryResult data={result} />;
    case "forensic_check":
      return <ForensicResultCard data={result} onOpenResearch={onOpenResearch} />;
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
    tool === "compare_symbols" ||
    tool === "forensic_check" ||
    tool === "historical_scenario_replay" ||
    tool === "monte_carlo_simulation" ||
    tool === "portfolio_summary" ||
    tool === "stress_test"
  );
}
