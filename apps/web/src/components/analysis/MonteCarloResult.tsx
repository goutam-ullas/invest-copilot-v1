"use client";

import { useFormat } from "@/lib/useFormat";
import { InfoTooltip, MethodologyCard, Interpretation } from "./RiskGlossary";

type Props = {
  data: any;
  onAskDawo?: (question: string) => void;
};

export function MonteCarloResult({ data, onAskDawo }: Props) {
  const { fmtC } = useFormat();
  const fc = (v: number) => fmtC(v, undefined, { maximumFractionDigits: 0, minimumFractionDigits: 0 });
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

  // Phase 7.55-C: methodology badge — surfaces which sampler the
  // backend actually used. Helps users understand whether they're
  // looking at the legacy Student-t or the upgraded GARCH+jumps /
  // t-copula model. Empty array → don't render the badge.
  const models: string[] = data?.models || [];
  const MODEL_LABELS: Record<string, string> = {
    student_t: "Student-t",
    t_copula: "t-copula",
    garch11: "GARCH(1,1)",
    merton_jump: "Jumps",
  };

  return (
    <div className="analysisResultPanel">
      <h3 className="analysisResultTitle">
        Monte Carlo Simulation
        {models.length > 0 && (
          <span style={{
            marginLeft: 10,
            fontSize: "0.7rem",
            fontWeight: 500,
            color: "var(--muted)",
            verticalAlign: "middle",
            padding: "2px 8px",
            background: "var(--bg-inset)",
            border: "1px solid var(--border)",
            borderRadius: 4,
            letterSpacing: "0.04em",
            textTransform: "uppercase",
          }}>
            {models.map(m => MODEL_LABELS[m] || m).join(" + ")}
          </span>
        )}
      </h3>
      <p className="analysisResultDesc">
        {simulations.toLocaleString()} simulated paths over {months} months based on historical return patterns and correlations.
      </p>

      <MethodologyCard>
        We project {simulations.toLocaleString()} possible {months}-month paths for your portfolio
        using your holdings' actual price history. The shaded band shows the middle 90% of outcomes
        ({" "}<InfoTooltip term="percentile" label="5th to 95th percentile" iconOnly />). Not a
        prediction — a range of plausible futures.
        {models.includes("garch11") && (
          <>{" "}This run uses <InfoTooltip term="garch11" /> for volatility clustering</>
        )}
        {models.includes("merton_jump") && (
          <> and <InfoTooltip term="merton_jump" label="Merton jumps" /> for rare gap moves</>
        )}
        {(models.includes("garch11") || models.includes("merton_jump")) && (
          <> on top of the standard simulator.</>
        )}
      </MethodologyCard>

      {/* Probability cone */}
      <div className="mcCone">
        <div className="mcConeLabel" style={{ bottom: `${scale(p95Value)}%` }}>
          <span className="mcConeLabelText rd-num positive">Best 5%: {fc(p95Value)}</span>
          <span className="mcConePct rd-num positive">+{p95Return.toFixed(0)}%</span>
        </div>
        <div className="mcConeBand mcConeBand95" style={{ bottom: `${scale(p5Value)}%`, height: `${scale(p95Value) - scale(p5Value)}%` }} />
        <div className="mcConeBand mcConeBand50" style={{ bottom: `${scale(p25Value)}%`, height: `${scale(p75Value) - scale(p25Value)}%` }} />
        <div className="mcConeLine" style={{ bottom: `${scale(medianValue)}%` }}>
          <span className="mcConeLineLabel rd-num">Median: {fc(medianValue)}</span>
        </div>
        <div className="mcConeLine mcConeLineCurrent" style={{ bottom: `${scale(currentValue)}%` }}>
          <span className="mcConeLineLabel rd-num">Today: {fc(currentValue)}</span>
        </div>
        <div className="mcConeLabel" style={{ bottom: `${Math.max(scale(p5Value) - 3, 0)}%` }}>
          <span className="mcConeLabelText rd-num negative">Worst 5%: {fc(p5Value)}</span>
          <span className="mcConePct rd-num negative">{p5Return.toFixed(0)}%</span>
        </div>
      </div>

      {/* Stats grid */}
      <div className="mcStats">
        <div className="mcStatItem">
          <span className="mcStatLabel">
            <InfoTooltip term="prob_loss" label="Probability of loss" />
          </span>
          <span className={`mcStatValue rd-num ${probLoss > 0.4 ? "negative" : ""}`}>
            {(probLoss * 100).toFixed(0)}%
          </span>
          <Interpretation>
            ~{(probLoss * 100).toFixed(0)} of 100 simulated paths end below today's value
          </Interpretation>
        </div>
        <div className="mcStatItem">
          <span className="mcStatLabel">Median return</span>
          <span className={`mcStatValue rd-num ${medianReturn >= 0 ? "positive" : "negative"}`}>
            {medianReturn >= 0 ? "+" : ""}{medianReturn.toFixed(1)}%
          </span>
          <Interpretation>Half of paths end better, half end worse</Interpretation>
        </div>
        <div className="mcStatItem">
          <span className="mcStatLabel">
            <InfoTooltip term="percentile" label="Best case (95th)" />
          </span>
          <span className="mcStatValue rd-num positive">
            +{p95Return.toFixed(1)}%
          </span>
          <Interpretation>Better than 95% of paths</Interpretation>
        </div>
        <div className="mcStatItem">
          <span className="mcStatLabel">
            <InfoTooltip term="percentile" label="Worst case (5th)" />
          </span>
          <span className="mcStatValue rd-num negative">
            {p5Return.toFixed(1)}%
          </span>
          <Interpretation>Worse than 95% of paths — the tail-risk reference</Interpretation>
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
