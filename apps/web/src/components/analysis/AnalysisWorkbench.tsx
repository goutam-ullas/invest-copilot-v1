"use client";

import { useState, useCallback } from "react";
import { WorkbenchModule } from "./WorkbenchModule";
import { StressTestModule } from "./StressTestModule";
import { MonteCarloModule } from "./MonteCarloModule";
import { FactorProfileModule } from "./FactorProfileModule";
import { ScreenerModule } from "./ScreenerModule";
import { EarningsModule } from "./EarningsModule";

type Props = {
  factorTilts: Record<string, any>;
  earnings: any[];
  totalValue: number;
  onOpenResearch: (symbol: string) => void;
  onAskDawo: (question: string) => void;
  // Data loaders
  loadStressTest: () => Promise<any>;
  loadMonteCarlo: () => Promise<any>;
  loadScreen: (query: string) => Promise<any>;
};

type ModuleId = "stress" | "monte" | "factors" | "screener" | "earnings";

const MODULES: { id: ModuleId; icon: string; title: string; question: string }[] = [
  { id: "stress", icon: "⚡", title: "Stress Test", question: "How does my portfolio react under different scenarios?" },
  { id: "monte", icon: "📊", title: "Monte Carlo", question: "What is the range of likely outcomes over 6 months?" },
  { id: "factors", icon: "🎯", title: "Factor Profile", question: "What style tilts does my portfolio have?" },
  { id: "screener", icon: "🔍", title: "Stock Screener", question: "Find stocks matching specific criteria" },
  { id: "earnings", icon: "📅", title: "Earnings Calendar", question: "What earnings are coming up for my holdings?" },
];

export function AnalysisWorkbench({
  factorTilts, earnings, totalValue, onOpenResearch, onAskDawo,
  loadStressTest, loadMonteCarlo, loadScreen,
}: Props) {
  const [expanded, setExpanded] = useState<ModuleId | null>(null);
  const [results, setResults] = useState<Record<string, any>>({});
  const [loading, setLoading] = useState<Record<string, boolean>>({});

  const toggle = useCallback(async (id: ModuleId) => {
    if (expanded === id) {
      setExpanded(null);
      return;
    }
    setExpanded(id);

    // Load data on first expand if not cached
    if (results[id]) return;

    if (id === "stress") {
      setLoading((p) => ({ ...p, stress: true }));
      try {
        const data = await loadStressTest();
        setResults((p) => ({ ...p, stress: data }));
      } catch { /* ignore */ }
      finally { setLoading((p) => ({ ...p, stress: false })); }
    } else if (id === "monte") {
      setLoading((p) => ({ ...p, monte: true }));
      try {
        const data = await loadMonteCarlo();
        setResults((p) => ({ ...p, monte: data }));
      } catch { /* ignore */ }
      finally { setLoading((p) => ({ ...p, monte: false })); }
    }
    // factors, screener, earnings use inline data — no async load needed
  }, [expanded, results, loadStressTest, loadMonteCarlo]);

  return (
    <div className="workbench">
      <h2 className="workbenchTitle">Analysis tools</h2>
      <p className="workbenchSubtext">Click to run analysis. Results are computed from your actual portfolio data.</p>

      {MODULES.map((m) => (
        <WorkbenchModule
          key={m.id}
          id={m.id}
          icon={m.icon}
          title={m.title}
          question={m.question}
          expanded={expanded === m.id}
          onToggle={(id) => toggle(id as ModuleId)}
          onAskDawo={onAskDawo}
          loading={loading[m.id]}
        >
          {m.id === "stress" && (
            <StressTestModule
              results={results.stress?.scenarios || results.stress?.results || null}
              totalValue={totalValue}
            />
          )}
          {m.id === "monte" && (
            <MonteCarloModule results={results.monte || null} />
          )}
          {m.id === "factors" && (
            <FactorProfileModule factorTilts={factorTilts} />
          )}
          {m.id === "screener" && (
            <ScreenerModule onSearch={loadScreen} onOpenResearch={onOpenResearch} />
          )}
          {m.id === "earnings" && (
            <EarningsModule items={earnings} onOpenResearch={onOpenResearch} />
          )}
        </WorkbenchModule>
      ))}
    </div>
  );
}
