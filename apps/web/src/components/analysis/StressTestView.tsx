"use client";

import { useEffect, useState } from "react";
import { portfolioStressTestAll } from "@/lib/client";
import { InterpretationBlock } from "./InterpretationBlock";
import { MethodologyToggle } from "./MethodologyToggle";
import { NextActionBar } from "./NextActionBar";

type Props = {
  onOpenResearch: (symbol: string) => void;
  onSwitchModule: (module: string) => void;
  onBack: () => void;
};

export function StressTestView({ onOpenResearch, onSwitchModule, onBack }: Props) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedScenario, setSelectedScenario] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const result = await portfolioStressTestAll();
        setData(result);
        // Auto-select worst scenario
        if (result?.scenarios) {
          const keys = Object.keys(result.scenarios);
          const worst = keys.reduce((w, k) => {
            const loss = result.scenarios[k]?.estimated_total_loss_pct || 0;
            const wLoss = result.scenarios[w]?.estimated_total_loss_pct || 0;
            return loss < wLoss ? k : w;
          }, keys[0]);
          setSelectedScenario(worst);
        }
      } catch (e: any) {
        setError(e.message || "Failed to load stress test");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  if (loading) return <div className="analysisLoading">Running stress scenarios across your holdings...</div>;
  if (error) return <div className="analysisError">{error}</div>;
  if (!data?.scenarios) return <div className="analysisError">No stress test data available.</div>;

  const scenarios = data.scenarios;
  const scenarioKeys = Object.keys(scenarios);
  const selected = selectedScenario ? scenarios[selectedScenario] : null;

  const scenarioIcons: Record<string, string> = {
    market_crash: "📉", rate_spike: "📊", tech_crash: "💻", recession: "🏚️",
  };

  return (
    <div className="analysisResultView">
      <button className="analysisBackBtn" onClick={onBack}>← Back to Analysis</button>
      <h2 className="analysisResultTitle">Stress Test</h2>
      <p className="analysisResultSub">How would your portfolio react under different scenarios?</p>

      {/* Scenario grid */}
      <div className="scenarioGrid">
        {scenarioKeys.map((key) => {
          const sc = scenarios[key];
          const impact = sc.estimated_total_loss_pct || 0;
          const benchmark = sc.benchmark_impact_pct || 0;
          const betterThanBenchmark = impact > benchmark; // less negative = better
          const isSelected = selectedScenario === key;
          return (
            <button
              key={key}
              className={`scenarioCard ${isSelected ? "scenarioCardSelected" : ""}`}
              onClick={() => setSelectedScenario(key)}
            >
              <div className="scenarioCardHeader">
                <span className="scenarioCardIcon">{scenarioIcons[key] || "⚡"}</span>
                <span className={`scenarioCardDot ${betterThanBenchmark ? "dotGreen" : "dotRed"}`} />
              </div>
              <div className="scenarioCardName">{sc.scenario?.replace(/\(.*\)/, "").trim() || key}</div>
              <div className="scenarioCardImpact">{impact.toFixed(1)}%</div>
              <div className="scenarioCardDollar">
                ${Math.abs(sc.estimated_total_loss || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
              </div>
              <div className="scenarioCardBenchmark">
                S&P: {benchmark.toFixed(0)}%
              </div>
            </button>
          );
        })}
      </div>

      {/* Selected scenario detail */}
      {selected && (
        <>
          <InterpretationBlock text={selected.interpretation || ""} />

          {/* Worst-hit positions */}
          <div className="analysisSection">
            <h3 className="analysisSectionTitle">Hardest-hit positions</h3>
            <div className="positionImpactList">
              {(selected.worst_positions || []).map((p: any, i: number) => (
                <div
                  key={i}
                  className="positionImpactRow"
                  onClick={() => onOpenResearch(p.symbol)}
                >
                  <span className="positionImpactRank">{i + 1}</span>
                  <div className="positionImpactInfo">
                    <span className="positionImpactSymbol">{p.symbol}</span>
                    <span className="positionImpactDriver">{p.driver_note || ""}</span>
                  </div>
                  <div className="positionImpactNumbers">
                    <span className="positionImpactPct negative">{p.estimated_loss_pct?.toFixed(1)}%</span>
                    <span className="positionImpactDollar">
                      -${Math.abs(p.estimated_loss || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <MethodologyToggle text={selected.methodology || data.scenarios[scenarioKeys[0]]?.methodology || ""} />

          <NextActionBar actions={[
            {
              label: `Research ${(selected.worst_positions || [])[0]?.symbol || "top holding"}`,
              onClick: () => onOpenResearch((selected.worst_positions || [])[0]?.symbol || ""),
              primary: true,
            },
            {
              label: "See sector breakdown",
              onClick: () => onSwitchModule("sector"),
            },
          ]} />
        </>
      )}
    </div>
  );
}
