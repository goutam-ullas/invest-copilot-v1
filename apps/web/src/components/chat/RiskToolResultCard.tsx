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
// 2026-06-30 — portfolio-analytics cards that previously rendered as a
// bare "Done" chip → raw-JSON: factor tilts, concentration, and the
// diagnose_portfolio one-shot. See PortfolioDiagnosticCards.tsx.
import { FactorTiltsCard, ConcentrationCard, PortfolioDiagnosticCard } from "./PortfolioDiagnosticCards";
// 2026-06-30 Phase 1.5/2 — what-if / peers / momentum / technicals cards.
import { PortfolioWhatIfCard, PeerComparisonCard, MomentumCard, TechnicalsCard } from "./MoreToolCards";
// options_deep_dive already has a rich card on the canvas; reuse it inline.
import { OptionsSignalCard } from "@/components/canvas/OptionsSignalCard";
// 2026-06-30 batch 2 — remaining backlog cards (symbol intel, opportunities,
// ETF, sector lens, supply chain, superinvestor, IPO, stress rank, pulse).
import {
  SymbolIntelCard, OpportunitiesCard, EtfAnalysisCard, SectorLensCard,
  SupplyChainCard, SuperinvestorCard, IpoVerdictCard, StressRankingCard, MarketPulseCard,
} from "./ToolCardsExtra";
// XE UX Phase B — Expectations-Engine interrogation cards (reuse the xe/* hero
// components inside chat). Ship-dark: these tools only fire when the engine is
// on; the card returns null on a no-engine result so the friendly-message pill
// above handles it.
import { XeExplainCard, XE_EXPLAIN_TOOLS } from "./XeExplainCard";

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
  // A graceful, non-error message: ETF-not-supported note, "no verdict on
  // file" answer, or an availability note. Surfaced as the same muted line so
  // a force-routed card (hasRichRenderer) never renders blank. Existing risk
  // tools don't set these on success, so this adds no regression.
  const friendlyMsg =
    (r.is_etf && typeof r.message === "string" && r.message) ? r.message
    : (typeof r.answer === "string" && r.answer) ? r.answer
    : null;
  if (hasError || friendlyMsg) {
    const toolLabel =
      tool === "monte_carlo_simulation" ? "Monte Carlo"
      : tool === "historical_scenario_replay" ? "Historical Replay"
      : tool === "stress_test" ? "Stress test"
      : tool.replace(/_/g, " ");
    const errorMsg = (typeof r.error === "string" && r.error)
      ? r.error
      : friendlyMsg || "no data";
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
        {friendlyMsg && !hasError ? errorMsg : `${toolLabel} couldn’t run: ${errorMsg}`}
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
    case "factor_attribution":
      return <FactorTiltsCard data={r} />;
    case "concentration_analysis":
      return <ConcentrationCard data={r} />;
    case "diagnose_portfolio":
      return <PortfolioDiagnosticCard data={r} />;
    case "portfolio_what_if":
      return <PortfolioWhatIfCard data={r} />;
    case "peer_comparison":
      return <PeerComparisonCard data={r} />;
    case "estimate_momentum":
      return <MomentumCard data={r} />;
    case "advanced_technicals":
      return <TechnicalsCard data={r} />;
    case "options_deep_dive":
      return <OptionsSignalCard data={r} symbol={r.symbol} />;
    case "symbol_intel":
      return <SymbolIntelCard data={r} />;
    case "get_opportunities":
      return <OpportunitiesCard data={r} onOpenResearch={onOpenResearch} />;
    case "etf_analysis":
      return <EtfAnalysisCard data={r} />;
    case "sector_lens":
      return <SectorLensCard data={r} onOpenResearch={onOpenResearch} />;
    case "supply_chain_map":
      return <SupplyChainCard data={r} onOpenResearch={onOpenResearch} />;
    case "superinvestor_holdings":
      return <SuperinvestorCard data={r} onOpenResearch={onOpenResearch} />;
    case "ipo_verdict":
      return <IpoVerdictCard data={r} />;
    case "portfolio_stress_ranking":
      return <StressRankingCard data={r} onOpenResearch={onOpenResearch} />;
    case "market_pulse":
      return <MarketPulseCard data={r} />;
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
      if (XE_EXPLAIN_TOOLS.has(tool)) {
        return <XeExplainCard tool={tool} result={r} />;
      }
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
    tool === "stress_test" ||
    tool === "factor_attribution" ||
    tool === "concentration_analysis" ||
    tool === "diagnose_portfolio" ||
    tool === "portfolio_what_if" ||
    tool === "peer_comparison" ||
    tool === "estimate_momentum" ||
    tool === "advanced_technicals" ||
    tool === "options_deep_dive" ||
    tool === "symbol_intel" ||
    tool === "get_opportunities" ||
    tool === "etf_analysis" ||
    tool === "sector_lens" ||
    tool === "supply_chain_map" ||
    tool === "superinvestor_holdings" ||
    tool === "ipo_verdict" ||
    tool === "portfolio_stress_ranking" ||
    tool === "market_pulse" ||
    // XE UX Phase B — engine interrogation tools (no-engine result → the
    // friendly-message pill renders instead; both are handled inline).
    XE_EXPLAIN_TOOLS.has(tool)
  );
}
