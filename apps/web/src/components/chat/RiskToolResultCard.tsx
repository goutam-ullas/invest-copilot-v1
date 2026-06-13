"use client";

import React from "react";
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
  const r = result as any;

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
    r.ok === false ||
    (r.error && !r.daily_nav && !r.scenarios);
  if (hasError) {
    const toolLabel =
      tool === "monte_carlo_simulation" ? "Monte Carlo"
      : tool === "historical_scenario_replay" ? "Historical Replay"
      : tool === "stress_test" ? "Stress test"
      : tool;
    const errorMsg = (typeof r.error === "string" && r.error)
      ? r.error
      : "no data";
    return (
      <div
        style={{
          padding: "4px 10px",
          fontSize: "0.78rem",
          opacity: 0.7,
          fontStyle: "italic",
          color: "var(--text-2)",
        }}
      >
        {toolLabel} couldn’t run: {errorMsg}
      </div>
    );
  }

  // Inline controls for re-running with different params
  const controlBar = (
    <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginBottom: 6 }}>
      {tool === "stress_test" && onAskDawo && (
        <>
          {["2008 crisis", "2020 COVID", "Rate shock", "Tech crash", "All scenarios"].map(s => (
            <button key={s} type="button" aria-label={`Stress test portfolio: ${s}`} onClick={() => onAskDawo(`Stress test my portfolio: ${s}`)}
              style={{ padding: "2px 8px", borderRadius: 4, fontSize: "0.64rem", fontWeight: 500, border: "1px solid var(--border)", background: "transparent", color: "var(--text-2)", cursor: "pointer", fontFamily: "inherit" }}
            >{s}</button>
          ))}
        </>
      )}
      {tool === "monte_carlo_simulation" && onAskDawo && (
        <>
          {[{ label: "3 months", days: 63 }, { label: "6 months", days: 126 }, { label: "1 year", days: 252 }, { label: "2 years", days: 504 }].map(h => (
            <button key={h.days} type="button" aria-label={`Run Monte Carlo for ${h.label}`} onClick={() => onAskDawo(`Run Monte Carlo on my portfolio for ${h.label}`)}
              style={{ padding: "2px 8px", borderRadius: 4, fontSize: "0.64rem", fontWeight: 500, border: "1px solid var(--border)", background: "transparent", color: "var(--text-2)", cursor: "pointer", fontFamily: "inherit" }}
            >{h.label}</button>
          ))}
        </>
      )}
      {tool === "historical_scenario_replay" && onAskDawo && (
        <>
          {["2020 COVID crash", "2022 rate hiking", "2008 financial crisis", "2018 Q4 selloff"].map(s => (
            <button key={s} type="button" aria-label={`Historical replay: ${s}`} onClick={() => onAskDawo(`Historical replay: how would my portfolio have done in the ${s}?`)}
              style={{ padding: "2px 8px", borderRadius: 4, fontSize: "0.64rem", fontWeight: 500, border: "1px solid var(--border)", background: "transparent", color: "var(--text-2)", cursor: "pointer", fontFamily: "inherit" }}
            >{s}</button>
          ))}
        </>
      )}
    </div>
  );

  // Tool name mapping — matches the registrations in copilot_tools.py.
  switch (tool) {
    case "compare_symbols":
      return <CompareResultCard data={r} onOpenResearch={onOpenResearch} />;
    case "portfolio_summary":
      return <PortfolioSummaryResult data={r} />;
    case "forensic_check":
      return <ForensicResultCard data={r} onOpenResearch={onOpenResearch} />;
    case "historical_scenario_replay":
      return <>{controlBar}<HistoricalReplayResult data={r} onOpenResearch={onOpenResearch} /></>;
    case "monte_carlo_simulation":
      return <>{controlBar}<MonteCarloResult data={r} onAskDawo={onAskDawo} /></>;
    case "stress_test":
      if (r.scenarios && typeof r.scenarios === "object") {
        return <>{controlBar}<StressTestResult data={r} onOpenResearch={onOpenResearch ?? (() => {})} onAskDawo={onAskDawo} /></>;
      }
      if (r.scenario && (r.estimated_total_loss != null || r.worst_positions)) {
        const wrapped = { ...r, scenarios: { [r.scenario_id || "current"]: r } };
        return <>{controlBar}<StressTestResult data={wrapped} onOpenResearch={onOpenResearch ?? (() => {})} onAskDawo={onAskDawo} /></>;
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
