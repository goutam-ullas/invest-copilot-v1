"use client";

import { useState } from "react";
import { useFormat } from "@/lib/useFormat";
import { InfoTooltip, MethodologyCard, Interpretation } from "./RiskGlossary";

type Props = {
  data: any;
  onOpenResearch: (symbol: string) => void;
  onAskDawo?: (question: string) => void;
};

const SCENARIO_LABELS: Record<string, string> = {
  market_crash: "Market Crash (-30%)",
  rate_spike: "Rate Spike (+200bp)",
  tech_crash: "Tech Crash (-40%)",
  recession: "Recession (-25%)",
};

export function StressTestResult({ data, onOpenResearch, onAskDawo }: Props) {
  const { fmtC } = useFormat();
  const money = (value: number) => fmtC(value, undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 });
  const [activeScenario, setActiveScenario] = useState<string>("market_crash");

  const scenarios = data?.scenarios || {};
  const scenarioKeys = Object.keys(scenarios);
  const current = scenarios[activeScenario] || {};
  const positions = current.worst_positions || [];
  const bestPositions = current.best_positions || [];
  const totalLoss = current.estimated_total_loss || 0;
  const totalLossPct = current.estimated_total_loss_pct || 0;
  const totalValue = current.total_value || 0;

  if (scenarioKeys.length === 0) {
    return (
      <div className="analysisResultPanel">
        <h3 className="analysisResultTitle">Stress Test</h3>
        <p className="analysisResultDesc">Unable to compute stress test. Ensure you have portfolio holdings with price history.</p>
      </div>
    );
  }

  const maxLoss = Math.max(...positions.map((p: any) => Math.abs(p.estimated_loss || 0)), 1);

  return (
    <div className="analysisResultPanel">
      <h3 className="analysisResultTitle rptChartLabel rptChartLabel--title">Stress test</h3>
      <p className="analysisResultDesc">
        How your {money(totalValue)} portfolio reacts under different scenarios.
      </p>

      <MethodologyCard>
        Each scenario applies a defined market shock plus per-position sensitivities.
        Bond ETFs use <InfoTooltip term="duration" /> math
        (not equity beta). International ETFs include an <InfoTooltip term="fx_beta" label="FX overlay" />.
        In stress, betas blend toward 1.0 — see <InfoTooltip term="crisis_beta_blend" />. Shows what
        WOULD happen if the scenario occurred, not how likely it is.
      </MethodologyCard>

      {/* Scenario tabs */}
      <div className="stressScenarioTabs">
        {scenarioKeys.map((key) => (
          <button
            key={key}
            className={`stressScenarioTab ${activeScenario === key ? "stressScenarioTabActive" : ""}`}
            onClick={() => setActiveScenario(key)}
          >
            {SCENARIO_LABELS[key] || key}
          </button>
        ))}
      </div>

      {/* Summary */}
      <div className="stressSummary">
        <div className="stressSummaryItem">
          <span className="stressSummaryLabel">Estimated portfolio loss</span>
          <span className="stressSummaryValue rd-num negative">
            {money(-Math.abs(totalLoss))}
          </span>
        </div>
        <div className="stressSummaryItem">
          <span className="stressSummaryLabel">Portfolio impact</span>
          <span className="stressSummaryValue rd-num negative">
            {totalLossPct.toFixed(1)}%
          </span>
        </div>
        <div className="stressSummaryItem">
          <span className="stressSummaryLabel">Post-stress value</span>
          <span className="stressSummaryValue rd-num">
            {money(totalValue + totalLoss)}
          </span>
        </div>
      </div>

      {/* Waterfall: worst positions */}
      <h4 className="stressSubtitle">Hardest hit positions</h4>
      <div className="stressWaterfall">
        {positions.map((p: any) => {
          const lossPct = Math.abs(p.estimated_loss || 0) / maxLoss;
          const attr = p.factor_attribution as
            | { market_pct: number; rates_pct: number; credit_pct: number }
            | null
            | undefined;
          return (
            <div key={p.symbol}>
              <div className="stressWaterfallRow" onClick={() => onOpenResearch(p.symbol)}>
                <span className="stressWfSymbol">{p.symbol}</span>
                <div className="stressWfBarTrack">
                  <div
                    className="stressWfBarFill stressWfBarNeg"
                    style={{ width: `${lossPct * 100}%` }}
                  />
                </div>
                <span className="stressWfValue rd-num negative">
                  {money(-Math.abs(p.estimated_loss || 0))}
                </span>
                <span className="stressWfPct rd-num negative">
                  {(p.estimated_loss_pct || 0).toFixed(0)}%
                </span>
              </div>
              {attr && (
                <div style={{
                  display: "flex",
                  gap: 6,
                  marginLeft: 56,
                  marginTop: 2,
                  marginBottom: 4,
                  fontSize: "0.7rem",
                  color: "var(--muted)",
                  alignItems: "center",
                }}>
                  <InfoTooltip term="factor_attribution" label="Loss driven by:" />
                  <span>Market {attr.market_pct.toFixed(0)}%</span>
                  {attr.rates_pct > 0.5 && <span>· Rates {attr.rates_pct.toFixed(0)}%</span>}
                  {attr.credit_pct > 0.5 && <span>· Credit {attr.credit_pct.toFixed(0)}%</span>}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Best positions (least affected) */}
      {bestPositions.length > 0 && (
        <>
          <h4 className="stressSubtitle" style={{ marginTop: 16 }}>Least affected</h4>
          <div className="stressWaterfall">
            {bestPositions.map((p: any) => (
              <div key={p.symbol} className="stressWaterfallRow" onClick={() => onOpenResearch(p.symbol)}>
                <span className="stressWfSymbol">{p.symbol}</span>
                <div className="stressWfBarTrack">
                  <div
                    className="stressWfBarFill stressWfBarPos"
                    style={{ width: `${(Math.abs(p.estimated_loss || 0) / maxLoss) * 100}%` }}
                  />
                </div>
                <span className="stressWfValue rd-num">
                  {money(-Math.abs(p.estimated_loss || 0))}
                </span>
              </div>
            ))}
          </div>
        </>
      )}

      {/* Actions */}
      <div className="analysisResultActions">
        {onAskDawo && (
          <button className="analysisActionBtn" onClick={() => onAskDawo(`Explain the ${SCENARIO_LABELS[activeScenario]} stress test results for my portfolio`)}>
            Ask Dawo about this
          </button>
        )}
      </div>
    </div>
  );
}
