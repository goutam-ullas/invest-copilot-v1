"use client";

type ScenarioResult = {
  scenario: string;
  portfolio_impact_pct: number;
  portfolio_impact_dollar: number;
  worst_holdings: { symbol: string; impact_pct: number; impact_dollar: number }[];
};

type Props = {
  results: ScenarioResult[] | null;
  totalValue: number;
};

const SCENARIO_ICONS: Record<string, string> = {
  "Market crash": "📉",
  "Tech correction": "💻",
  "Rate spike": "📊",
  "Stagflation": "🏷️",
};

export function StressTestModule({ results, totalValue }: Props) {
  if (!results || results.length === 0) {
    return <p className="wbModuleEmpty">Stress test data not yet available.</p>;
  }

  return (
    <div className="stressTestModule">
      <div className="stressGrid">
        {results.map((r) => (
          <div key={r.scenario} className="stressCard">
            <div className="stressCardHeader">
              <span className="stressIcon">{SCENARIO_ICONS[r.scenario] || "⚡"}</span>
              <span className="stressScenario">{r.scenario}</span>
            </div>
            <div className={`stressImpact ${r.portfolio_impact_pct < 0 ? "negative" : "positive"}`}>
              {r.portfolio_impact_pct >= 0 ? "+" : ""}{(r.portfolio_impact_pct * 100).toFixed(1)}%
            </div>
            <div className="stressDollar">
              {r.portfolio_impact_dollar >= 0 ? "+" : "-"}$
              {Math.abs(r.portfolio_impact_dollar).toLocaleString(undefined, { maximumFractionDigits: 0 })}
            </div>
            {r.worst_holdings && r.worst_holdings.length > 0 && (
              <div className="stressWorst">
                <span className="stressWorstLabel">Most affected:</span>
                {r.worst_holdings.slice(0, 3).map((h) => (
                  <span key={h.symbol} className="stressWorstItem">
                    {h.symbol} {(h.impact_pct * 100).toFixed(0)}%
                  </span>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
      <p className="stressFooter">
        Based on historical sector sensitivities applied to your current holdings. Not a prediction.
      </p>
    </div>
  );
}
