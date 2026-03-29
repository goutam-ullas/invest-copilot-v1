"use client";

type Props = {
  data: any;
  onAskDawo?: (question: string) => void;
};

export function MonteCarloResult({ data, onAskDawo }: Props) {
  const currentValue = data?.current_value || 0;
  const medianValue = data?.median_value || 0;
  const p5Value = data?.p5_value || 0;
  const p95Value = data?.p95_value || 0;
  const p25Value = data?.p25_value || 0;
  const p75Value = data?.p75_value || 0;
  const probLoss = data?.prob_loss || 0;
  const horizonDays = data?.horizon_days || 126;
  const simulations = data?.simulations || 1000;
  const medianReturn = data?.median_return_pct || 0;
  const p5Return = data?.p5_return_pct || 0;
  const p95Return = data?.p95_return_pct || 0;

  if (!data?.ok) {
    return (
      <div className="analysisResultPanel">
        <h3 className="analysisResultTitle">Monte Carlo Simulation</h3>
        <p className="analysisResultDesc">{data?.error || "Unable to run simulation. Requires price history for your holdings."}</p>
      </div>
    );
  }

  const months = Math.round(horizonDays / 21);

  // Probability cone visualization (CSS-based)
  const range = p95Value - p5Value;
  const minVal = p5Value * 0.95;
  const maxVal = p95Value * 1.05;
  const scale = (v: number) => ((v - minVal) / (maxVal - minVal)) * 100;

  return (
    <div className="analysisResultPanel">
      <h3 className="analysisResultTitle">Monte Carlo Simulation</h3>
      <p className="analysisResultDesc">
        {simulations.toLocaleString()} simulated paths over {months} months based on historical return patterns and correlations.
      </p>

      {/* Probability cone */}
      <div className="mcCone">
        <div className="mcConeLabel" style={{ bottom: `${scale(p95Value)}%` }}>
          <span className="mcConeLabelText positive">Best 5%: ${p95Value.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
          <span className="mcConePct positive">+{p95Return.toFixed(0)}%</span>
        </div>
        <div className="mcConeBand mcConeBand95" style={{ bottom: `${scale(p5Value)}%`, height: `${scale(p95Value) - scale(p5Value)}%` }} />
        <div className="mcConeBand mcConeBand50" style={{ bottom: `${scale(p25Value)}%`, height: `${scale(p75Value) - scale(p25Value)}%` }} />
        <div className="mcConeLine" style={{ bottom: `${scale(medianValue)}%` }}>
          <span className="mcConeLineLabel">Median: ${medianValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
        </div>
        <div className="mcConeLine mcConeLineCurrent" style={{ bottom: `${scale(currentValue)}%` }}>
          <span className="mcConeLineLabel">Today: ${currentValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
        </div>
        <div className="mcConeLabel" style={{ bottom: `${Math.max(scale(p5Value) - 3, 0)}%` }}>
          <span className="mcConeLabelText negative">Worst 5%: ${p5Value.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
          <span className="mcConePct negative">{p5Return.toFixed(0)}%</span>
        </div>
      </div>

      {/* Stats grid */}
      <div className="mcStats">
        <div className="mcStatItem">
          <span className="mcStatLabel">Probability of loss</span>
          <span className={`mcStatValue ${probLoss > 0.4 ? "negative" : ""}`}>
            {(probLoss * 100).toFixed(0)}%
          </span>
        </div>
        <div className="mcStatItem">
          <span className="mcStatLabel">Median return</span>
          <span className={`mcStatValue ${medianReturn >= 0 ? "positive" : "negative"}`}>
            {medianReturn >= 0 ? "+" : ""}{medianReturn.toFixed(1)}%
          </span>
        </div>
        <div className="mcStatItem">
          <span className="mcStatLabel">Best case (95th)</span>
          <span className="mcStatValue positive">
            +{p95Return.toFixed(1)}%
          </span>
        </div>
        <div className="mcStatItem">
          <span className="mcStatLabel">Worst case (5th)</span>
          <span className="mcStatValue negative">
            {p5Return.toFixed(1)}%
          </span>
        </div>
      </div>

      <div className="analysisResultActions">
        {onAskDawo && (
          <button className="analysisActionBtn" onClick={() => onAskDawo(`I ran a Monte Carlo simulation on my portfolio. The probability of loss over ${months} months is ${(probLoss * 100).toFixed(0)}%. The 5th percentile outcome is ${p5Return.toFixed(1)}%. What should I understand about these results?`)}>
            Ask Dawo about this
          </button>
        )}
      </div>
    </div>
  );
}
