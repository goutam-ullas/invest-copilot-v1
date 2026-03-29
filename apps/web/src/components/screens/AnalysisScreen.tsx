"use client";

import { useEffect, useState, useCallback } from "react";
import { portfolioXray, portfolioRiskAnalytics, portfolioFactorExposure } from "@/lib/client";
import { StressTestView } from "@/components/analysis/StressTestView";
import { SectorXRayView } from "@/components/analysis/SectorXRayView";
import { CorrelationMapView } from "@/components/analysis/CorrelationMapView";
import { FactorProfileView } from "@/components/analysis/FactorProfileView";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onOpenHoldingDetail?: (symbol: string) => void;
};

type ActiveModule = "stress" | "sector" | "correlation" | "factors" | null;

const MODULES = [
  { id: "stress" as const, icon: "⚡", title: "Stress Test", question: "What if the market drops 30%?" },
  { id: "sector" as const, icon: "📊", title: "Sector X-Ray", question: "Where am I exposed vs. the market?" },
  { id: "correlation" as const, icon: "🔗", title: "Correlation Map", question: "Am I really diversified?" },
  { id: "factors" as const, icon: "🎯", title: "Factor Profile", question: "What style is driving my returns?" },
];

export function AnalysisScreen({ onOpenResearch }: Props) {
  const [xray, setXray] = useState<any>(null);
  const [risk, setRisk] = useState<any>(null);
  const [factors, setFactors] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [activeModule, setActiveModule] = useState<ActiveModule>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [x, r, f] = await Promise.allSettled([
          portfolioXray().catch(() => null),
          portfolioRiskAnalytics().catch(() => null),
          portfolioFactorExposure().catch(() => null),
        ]);
        if (cancelled) return;
        if (x.status === "fulfilled" && x.value) setXray(x.value?.xray || x.value);
        if (r.status === "fulfilled" && r.value) setRisk(r.value);
        if (f.status === "fulfilled" && f.value) setFactors(f.value);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const switchModule = useCallback((mod: string) => {
    setActiveModule(mod as ActiveModule);
  }, []);

  const goBack = useCallback(() => {
    setActiveModule(null);
  }, []);

  // Generate suggested investigations from portfolio data
  const suggestions: { question: string; why: string; module: ActiveModule }[] = [];

  if (xray) {
    const hhi = xray.concentration?.hhi || 0;
    const maxSingle = xray.concentration?.max_single;
    const topPct = typeof maxSingle === "object" ? maxSingle?.weight : null;
    const top2 = xray.concentration?.top_5_weight || 0;
    if (hhi > 1500 || (topPct && topPct > 20)) {
      suggestions.push({
        question: `Your top positions are ${top2 > 0 ? top2.toFixed(0) + "%" : "a large share"} of your portfolio — how would a downturn affect you?`,
        why: "Concentration amplifies losses in a downturn",
        module: "stress",
      });
    }
    const missingSectors = xray.missing_sectors || [];
    if (missingSectors.length > 2) {
      suggestions.push({
        question: `${missingSectors.length} of 11 sectors have zero exposure — does that matter?`,
        why: "Missing sectors increases vulnerability to rotation",
        module: "sector",
      });
    }
  }

  if (risk?.max_correlated_pair?.correlation > 0.75) {
    const pair = risk.max_correlated_pair.pair;
    suggestions.push({
      question: `${pair[0]} and ${pair[1]} move together (${risk.max_correlated_pair.correlation.toFixed(2)}) — are you really diversified?`,
      why: "High correlation reduces effective diversification",
      module: "correlation",
    });
  }

  const tilts = factors?.tilts_json || {};
  const beta = tilts?.beta;
  if (beta && beta > 1.3) {
    suggestions.push({
      question: `Your portfolio beta is ${beta.toFixed(1)}× — what's driving the amplified sensitivity?`,
      why: "High beta means bigger swings in both directions",
      module: "factors",
    });
  }

  // Render active module
  if (activeModule === "stress") {
    return <StressTestView onOpenResearch={onOpenResearch} onSwitchModule={switchModule} onBack={goBack} />;
  }
  if (activeModule === "sector") {
    return <SectorXRayView xray={xray} onOpenResearch={onOpenResearch} onSwitchModule={switchModule} onBack={goBack} />;
  }
  if (activeModule === "correlation") {
    return <CorrelationMapView risk={risk} onOpenResearch={onOpenResearch} onSwitchModule={switchModule} onBack={goBack} />;
  }
  if (activeModule === "factors") {
    return <FactorProfileView factors={factors} onOpenResearch={onOpenResearch} onSwitchModule={switchModule} onBack={goBack} />;
  }

  // Landing state
  return (
    <div className="analysisScreen">
      {/* Disclaimer */}
      <div className="analysisDisclaimer">
        For informational purposes only. Not investment advice. Past performance does not guarantee future results.
      </div>

      {/* Search-like header */}
      <div className="analysisHeader">
        <h1 className="analysisTitle">What would you like to analyze?</h1>
      </div>

      {/* Quick-action pills */}
      <div className="analysisPills">
        {MODULES.map((m) => (
          <button key={m.id} className="analysisPill" onClick={() => setActiveModule(m.id)}>
            <span className="analysisPillIcon">{m.icon}</span>
            {m.title}
          </button>
        ))}
      </div>

      {/* Suggested investigations */}
      {suggestions.length > 0 && !loading && (
        <div className="analysisSuggestions">
          <h2 className="analysisSuggestionsTitle">Dawo suggests investigating</h2>
          {suggestions.map((s, i) => (
            <button key={i} className="suggestionCard" onClick={() => setActiveModule(s.module)}>
              <div className="suggestionQuestion">{s.question}</div>
              <div className="suggestionWhy">{s.why}</div>
              <span className="suggestionCta">Investigate →</span>
            </button>
          ))}
        </div>
      )}

      {/* Module cards */}
      <div className="analysisModuleGrid">
        {MODULES.map((m) => (
          <button key={m.id} className="analysisModuleCard" onClick={() => setActiveModule(m.id)}>
            <span className="analysisModuleIcon">{m.icon}</span>
            <div>
              <div className="analysisModuleTitle">{m.title}</div>
              <div className="analysisModuleQuestion">{m.question}</div>
            </div>
          </button>
        ))}
      </div>

      {loading && (
        <p className="analysisLoadingHint">Loading portfolio data for suggestions...</p>
      )}
    </div>
  );
}
