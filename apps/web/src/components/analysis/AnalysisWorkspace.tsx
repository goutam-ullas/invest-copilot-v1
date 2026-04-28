"use client";

import { useState, useEffect, useCallback } from "react";
import {
  portfolioStressTestAll,
  portfolioRiskAnalytics, portfolioFactorExposure,
  portfolioXray, portfolioStrategy,
} from "@/lib/client";
import { StressTestResult } from "./StressTestResult";
import { CorrelationResult } from "./CorrelationResult";
import { MonteCarloResult } from "./MonteCarloResult";
import { FactorProfileResult } from "./FactorProfileResult";
import { HistoricalReplayPanel } from "./HistoricalReplayPanel";
import { MonteCarloPanel } from "./MonteCarloPanel";
import { RiskOverviewPanel } from "./RiskOverviewPanel";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onAskDawo?: (question: string) => void;
};

type ModuleId = "risk_overview" | "stress_test" | "correlation" | "monte_carlo" | "factor_profile"
  | "sector_xray" | "screener" | "position_sizing" | "valuation"
  | "historical_replay";
type WorkspaceState = "ready" | "computing" | "results";

const MODULES: { id: ModuleId; icon: string; title: string; question: string }[] = [
  { id: "risk_overview", icon: "🛡️", title: "Risk Overview", question: "Is my portfolio risky? Stress + Monte Carlo + replay at a glance." },
  { id: "stress_test", icon: "📉", title: "Stress Test", question: "How would my portfolio react to a market crash?" },
  { id: "historical_replay", icon: "⏪", title: "Historical Replay", question: "How would I have done in 2008 / COVID / dot-com?" },
  { id: "correlation", icon: "🔗", title: "Correlation Map", question: "Are my holdings actually diversified?" },
  { id: "monte_carlo", icon: "🎲", title: "Monte Carlo", question: "What's the range of outcomes in 6 months?" },
  { id: "factor_profile", icon: "📊", title: "Factor Profile", question: "What's driving my portfolio's returns?" },
  { id: "sector_xray", icon: "🏭", title: "Sector X-Ray", question: "Where am I over or under-exposed?" },
  { id: "screener", icon: "🔍", title: "Stock Screener", question: "Find stocks matching specific criteria" },
  { id: "position_sizing", icon: "⚖️", title: "Position Sizing", question: "How much should I allocate to a stock?" },
  { id: "valuation", icon: "💎", title: "Valuation Check", question: "Is a stock fairly valued right now?" },
];

type SuggestedInvestigation = {
  question: string;
  module: ModuleId;
  context: string;
};

export function AnalysisWorkspace({ onOpenResearch, onAskDawo }: Props) {
  const [state, setState] = useState<WorkspaceState>("ready");
  const [activeModule, setActiveModule] = useState<ModuleId | null>(null);
  const [moduleData, setModuleData] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<SuggestedInvestigation[]>([]);
  const [query, setQuery] = useState("");

  // Load suggested investigations from portfolio data
  useEffect(() => {
    (async () => {
      try {
        const [xrayRes, stratRes] = await Promise.allSettled([
          portfolioXray().catch(() => null),
          portfolioStrategy().catch(() => null),
        ]);
        const xray: any = xrayRes.status === "fulfilled" ? (xrayRes.value?.xray || xrayRes.value) : null;
        const strat: any = stratRes.status === "fulfilled" ? stratRes.value : null;

        const s: SuggestedInvestigation[] = [];

        // Concentration suggestion
        const hhi = xray?.concentration?.hhi || 0;
        const maxSingle = xray?.concentration?.max_single;
        if (hhi > 1200 && maxSingle) {
          const sym = typeof maxSingle === "object" ? maxSingle.symbol : maxSingle;
          const wt = typeof maxSingle === "object" ? (maxSingle.weight > 1 ? maxSingle.weight : maxSingle.weight * 100) : 0;
          s.push({
            question: `${sym} is ${wt.toFixed(0)}% of your portfolio. How would a downturn affect you?`,
            module: "stress_test",
            context: `HHI: ${hhi}`,
          });
        }

        // Sector gap suggestion
        const gaps = xray?.missing_sectors || strat?.diagnosis?.sector_gaps || [];
        if (gaps.length >= 3) {
          s.push({
            question: `${gaps.length} of 11 sectors missing. How exposed are you to sector-specific downturns?`,
            module: "sector_xray",
            context: `Missing: ${gaps.slice(0, 3).join(", ")}`,
          });
        }

        // Correlation suggestion
        const corr = strat?.correlation_clusters || [];
        if (corr.length > 0) {
          s.push({
            question: "Several of your holdings move together. Are you truly diversified?",
            module: "correlation",
            context: corr[0]?.note || "Correlated cluster detected",
          });
        }

        // Fallback if no portfolio-specific suggestions
        if (s.length === 0) {
          s.push({
            question: "Run a portfolio stress test to see how your holdings react under pressure",
            module: "stress_test",
            context: "Understand your downside risk",
          });
        }

        setSuggestions(s);
      } catch { /* silent */ }
    })();
  }, []);

  const runModule = useCallback(async (moduleId: ModuleId) => {
    setActiveModule(moduleId);
    setError(null);
    setModuleData(null);

    // Phase 7.55-B1 / item-5: historical_replay and monte_carlo each
    // manage their own controls + fetch lifecycle inside their panels
    // (scenario picker / horizon + sim count + drift toggle). Skip
    // the standard fetch + computing flow and jump straight to
    // results — each panel renders its own loading state.
    if (moduleId === "historical_replay" || moduleId === "monte_carlo" || moduleId === "risk_overview") {
      setState("results");
      return;
    }

    setState("computing");

    try {
      let data: any = null;

      switch (moduleId) {
        case "stress_test":
          data = await portfolioStressTestAll();
          break;
        case "correlation":
          data = await portfolioRiskAnalytics();
          break;
        // monte_carlo handled by the early-return above (own panel).
        case "factor_profile":
          data = await portfolioFactorExposure();
          break;
        case "sector_xray": {
          const xray = await portfolioXray();
          data = xray?.xray || xray;
          break;
        }
        default:
          data = { ok: false, error: "Module not yet implemented" };
      }

      setModuleData(data);
      setState("results");
    } catch (e: any) {
      setError(e.message || "Analysis failed");
      setState("results");
    }
  }, []);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;

    // Simple keyword matching to route to modules
    const lower = q.toLowerCase();
    if (
      lower.includes("how risky") ||
      lower.includes("is my portfolio risky") ||
      lower.includes("is the portfolio risky") ||
      lower.includes("downside") ||
      lower.includes("tail risk") ||
      lower.includes("what's my risk") ||
      lower.includes("whats my risk") ||
      lower.includes("risk overview")
    ) {
      runModule("risk_overview");
    } else if (
      lower.includes("historical") ||
      lower.includes("replay") ||
      lower.includes("2008") ||
      lower.includes("covid") ||
      lower.includes("dot-com") ||
      lower.includes("dotcom") ||
      lower.includes("backtest")
    ) {
      runModule("historical_replay");
    } else if (lower.includes("stress") || lower.includes("crash") || lower.includes("drop") || lower.includes("downturn")) {
      runModule("stress_test");
    } else if (lower.includes("correlat") || lower.includes("diversif")) {
      runModule("correlation");
    } else if (lower.includes("monte") || lower.includes("probability") || lower.includes("outcome") || lower.includes("range")) {
      runModule("monte_carlo");
    } else if (lower.includes("factor") || lower.includes("style") || lower.includes("driv")) {
      runModule("factor_profile");
    } else if (lower.includes("sector") || lower.includes("expos")) {
      runModule("sector_xray");
    } else if (onAskDawo) {
      // Fall back to copilot for unrecognized questions
      onAskDawo(q);
    }
  };

  const resetWorkspace = () => {
    setState("ready");
    setActiveModule(null);
    setModuleData(null);
    setError(null);
    setQuery("");
  };

  return (
    <div className="analysisWorkspace">
      {/* ── Input bar (always visible) ──────────────────── */}
      <form className="analysisInputBar" onSubmit={handleSubmit}>
        <svg className="analysisInputIcon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
        <input
          className="analysisInput"
          type="text"
          placeholder="What would you like to analyze? e.g. 'What if tech drops 30%?'"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        {state === "results" && (
          <button type="button" className="analysisResetBtn" onClick={resetWorkspace}>
            New analysis
          </button>
        )}
      </form>

      {/* ── State: Ready ────────────────────────────────── */}
      {state === "ready" && (
        <>
          {/* Suggested investigations */}
          {suggestions.length > 0 && (
            <div className="analysisSuggestions">
              <h3 className="analysisSuggestionsTitle">Dawo suggests investigating</h3>
              {suggestions.map((s, i) => (
                <button
                  key={i}
                  className="analysisSuggestionCard"
                  onClick={() => { setQuery(s.question); runModule(s.module); }}
                >
                  <span className="analysisSuggestionQ">{s.question}</span>
                  <span className="analysisSuggestionCtx">{s.context}</span>
                  <span className="analysisSuggestionCta">Investigate →</span>
                </button>
              ))}
            </div>
          )}

          {/* Starter module cards */}
          <div className="analysisModules">
            <h3 className="analysisModulesTitle">Analysis tools</h3>
            <div className="analysisModuleGrid">
              {MODULES.map((m) => (
                <button
                  key={m.id}
                  className="analysisModuleCard"
                  onClick={() => runModule(m.id)}
                >
                  <span className="analysisModuleIcon">{m.icon}</span>
                  <span className="analysisModuleTitle">{m.title}</span>
                  <span className="analysisModuleQuestion">{m.question}</span>
                </button>
              ))}
            </div>
          </div>
        </>
      )}

      {/* ── State: Computing ─────────────────────────────── */}
      {state === "computing" && (
        <div className="analysisComputing">
          <div className="analysisSpinner" />
          <p className="analysisComputingText">
            Running {MODULES.find(m => m.id === activeModule)?.title || "analysis"}...
          </p>
        </div>
      )}

      {/* ── State: Results ───────────────────────────────── */}
      {state === "results" && (
        <div className="analysisResults">
          {error && (
            <div className="analysisError">
              <p>{error}</p>
              <button className="analysisResetBtn" onClick={resetWorkspace}>Try again</button>
            </div>
          )}

          {!error && activeModule === "stress_test" && moduleData && (
            <StressTestResult data={moduleData} onOpenResearch={onOpenResearch} onAskDawo={onAskDawo} />
          )}
          {!error && activeModule === "historical_replay" && (
            <HistoricalReplayPanel onOpenResearch={onOpenResearch} />
          )}
          {!error && activeModule === "risk_overview" && (
            <RiskOverviewPanel onSwitchModule={(id) => runModule(id as ModuleId)} />
          )}
          {!error && activeModule === "correlation" && moduleData && (
            <CorrelationResult data={moduleData} onOpenResearch={onOpenResearch} onAskDawo={onAskDawo} />
          )}
          {!error && activeModule === "monte_carlo" && (
            <MonteCarloPanel onAskDawo={onAskDawo} />
          )}
          {!error && activeModule === "factor_profile" && moduleData && (
            <FactorProfileResult data={moduleData} onAskDawo={onAskDawo} />
          )}
          {!error && activeModule === "sector_xray" && moduleData && (
            <div className="analysisResultPanel">
              <h3 className="analysisResultTitle">Sector Exposure</h3>
              <p className="analysisResultDesc">
                {moduleData.missing_sectors?.length > 0
                  ? `You have no exposure to ${moduleData.missing_sectors.slice(0, 3).join(", ")}${moduleData.missing_sectors.length > 3 ? ` and ${moduleData.missing_sectors.length - 3} more sectors` : ""}.`
                  : "You have exposure across all major sectors."}
              </p>
              {/* Sector weight bars */}
              {(moduleData.sector_weights || []).map((sw: any) => (
                <div key={sw.sector || sw[0]} className="sectorWeightRow">
                  <span className="sectorWeightLabel">{sw.sector || sw[0]}</span>
                  <div className="sectorWeightBarTrack">
                    <div className="sectorWeightBarFill" style={{ width: `${((sw.weight || sw[1]) * 100)}%` }} />
                  </div>
                  <span className="sectorWeightPct">{((sw.weight || sw[1]) * 100).toFixed(1)}%</span>
                </div>
              ))}
            </div>
          )}
          {!error && !["stress_test", "correlation", "monte_carlo", "factor_profile", "sector_xray"].includes(activeModule || "") && (
            <div className="analysisResultPanel">
              <h3 className="analysisResultTitle">{MODULES.find(m => m.id === activeModule)?.title}</h3>
              <p className="analysisResultDesc">This analysis module is coming soon. Try Stress Test, Correlation, Monte Carlo, or Factor Profile.</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
