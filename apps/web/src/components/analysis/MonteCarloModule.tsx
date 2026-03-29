"use client";

type Props = {
  results: {
    current_value: number;
    horizon_days: number;
    simulations: number;
    median_value: number;
    p5_value: number;
    p25_value: number;
    p75_value: number;
    p95_value: number;
    prob_loss: number;
    max_drawdown_median: number;
    max_drawdown_p5: number;
  } | null;
};

function fmt(v: number) {
  return "$" + v.toLocaleString(undefined, { maximumFractionDigits: 0 });
}

function pct(v: number, base: number) {
  const p = ((v - base) / base) * 100;
  return `${p >= 0 ? "+" : ""}${p.toFixed(1)}%`;
}

export function MonteCarloModule({ results }: Props) {
  if (!results) {
    return <p className="wbModuleEmpty">Monte Carlo simulation not yet available.</p>;
  }

  const r = results;
  const horizonLabel = r.horizon_days <= 63 ? "3 months" : r.horizon_days <= 126 ? "6 months" : "1 year";

  return (
    <div className="monteCarloModule">
      {/* Outcome bands */}
      <div className="mcBands">
        <div className="mcBand mcBandBest">
          <span className="mcBandLabel">Best case (95th)</span>
          <span className="mcBandValue">{fmt(r.p95_value)}</span>
          <span className="mcBandPct positive">{pct(r.p95_value, r.current_value)}</span>
        </div>
        <div className="mcBand mcBandLikely">
          <span className="mcBandLabel">Most likely (median)</span>
          <span className="mcBandValue">{fmt(r.median_value)}</span>
          <span className="mcBandPct">{pct(r.median_value, r.current_value)}</span>
        </div>
        <div className="mcBand mcBandWorst">
          <span className="mcBandLabel">Worst case (5th)</span>
          <span className="mcBandValue">{fmt(r.p5_value)}</span>
          <span className="mcBandPct negative">{pct(r.p5_value, r.current_value)}</span>
        </div>
      </div>

      {/* Key stats */}
      <div className="mcStats">
        <div className="mcStat">
          <span className="mcStatLabel">Probability of loss</span>
          <span className={`mcStatValue ${r.prob_loss > 0.4 ? "negative" : ""}`}>
            {(r.prob_loss * 100).toFixed(0)}%
          </span>
        </div>
        <div className="mcStat">
          <span className="mcStatLabel">Median max drawdown</span>
          <span className="mcStatValue negative">{(r.max_drawdown_median * 100).toFixed(1)}%</span>
        </div>
        <div className="mcStat">
          <span className="mcStatLabel">Worst-case drawdown (5%)</span>
          <span className="mcStatValue negative">{(r.max_drawdown_p5 * 100).toFixed(1)}%</span>
        </div>
        <div className="mcStat">
          <span className="mcStatLabel">Simulations</span>
          <span className="mcStatValue">{r.simulations.toLocaleString()}</span>
        </div>
      </div>

      <p className="mcFooter">
        {horizonLabel} projection based on {r.simulations.toLocaleString()} correlated simulations using historical return distributions. Not a prediction — shows the range of likely outcomes.
      </p>
    </div>
  );
}
