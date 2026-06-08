"use client";

type Props = {
  data: any;
  onAskDawo?: (question: string) => void;
};

const FACTOR_LABELS: Record<string, { label: string; desc: string }> = {
  beta: { label: "Beta", desc: "Market sensitivity. 1.0 = moves with market." },
  momentum: { label: "Momentum", desc: "Tendency to continue recent price direction." },
  value: { label: "Value", desc: "Cheapness relative to fundamentals." },
  growth: { label: "Growth", desc: "Revenue/earnings growth rate." },
  quality: { label: "Quality", desc: "Profitability and financial health." },
  size: { label: "Size", desc: "Market capitalization tilt." },
};

export function FactorProfileResult({ data, onAskDawo }: Props) {
  const tilts = data?.tilts_json || data || {};
  const factors = Object.keys(FACTOR_LABELS).filter(f => tilts[f] != null);

  if (factors.length === 0) {
    return (
      <div className="analysisResultPanel">
        <h3 className="analysisResultTitle">Factor Profile</h3>
        <p className="analysisResultDesc">Factor data not yet available. Requires portfolio analysis to complete.</p>
      </div>
    );
  }

  return (
    <div className="analysisResultPanel">
      <h3 className="analysisResultTitle">Factor Profile</h3>
      <p className="analysisResultDesc">
        Your portfolio&apos;s factor tilts relative to the market. Extreme tilts mean your returns are driven more by that factor than by stock-picking.
      </p>

      <div className="factorProfileGrid">
        {factors.map((f) => {
          const raw = tilts[f];
          const val = typeof raw === "object" ? (raw?.tilt || raw?.portfolio || 0) : Number(raw || 0);
          const info = FACTOR_LABELS[f];
          const isBeta = f === "beta";
          const displayVal = isBeta ? `${val.toFixed(2)}×` : `${val >= 0 ? "+" : ""}${val.toFixed(2)}`;

          // Normalize for bar: beta uses 0.5-2.0 range, others use -1 to +1
          const normalized = isBeta
            ? Math.min(Math.max((val - 0.5) / 1.5, 0), 1)
            : (val + 1) / 2;
          const barPct = Math.max(5, Math.min(95, normalized * 100));
          const isHigh = isBeta ? val > 1.3 : val > 0.15;
          const isLow = isBeta ? val < 0.7 : val < -0.15;

          return (
            <div key={f} className="factorRow">
              <div className="factorRowLeft">
                <span className="factorRowLabel">{info.label}</span>
                <span className="factorRowDesc">{info.desc}</span>
              </div>
              <div className="factorRowCenter">
                <div className="factorBarTrack">
                  <div className="factorBarMid" />
                  <div
                    className={`factorBarFill ${isHigh ? "factorBarHigh" : isLow ? "factorBarLow" : "factorBarNeutral"}`}
                    style={{
                      left: `${Math.min(barPct, 50)}%`,
                      width: `${Math.abs(barPct - 50)}%`,
                    }}
                  />
                </div>
              </div>
              <span className={`factorRowValue ${isHigh ? "factorRowValueHigh" : isLow ? "factorRowValueLow" : ""}`}>
                {displayVal}
              </span>
            </div>
          );
        })}
      </div>

      <p className="factorSummaryNote">
        {tilts.beta && Number(typeof tilts.beta === "object" ? tilts.beta.portfolio : tilts.beta) > 1.3
          ? "Your portfolio is more volatile than the market — expect bigger swings in both directions."
          : tilts.beta && Number(typeof tilts.beta === "object" ? tilts.beta.portfolio : tilts.beta) < 0.8
            ? "Your portfolio is defensive — tends to fall less in downturns but also rise less in rallies."
            : "Your portfolio has moderate market sensitivity."}
      </p>

      <div className="analysisResultActions">
        {onAskDawo && (
          <button className="analysisActionBtn" onClick={() => onAskDawo("Explain my portfolio's factor profile and what it means for my risk exposure")}>
            Ask the Analyst about this
          </button>
        )}
      </div>
    </div>
  );
}
