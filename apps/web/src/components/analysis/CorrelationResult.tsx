"use client";

type Props = {
  data: any;
  onOpenResearch: (symbol: string) => void;
  onAskDawo?: (question: string) => void;
};

function corrColor(val: number): string {
  if (val >= 0.7) return "rgba(239, 68, 68, 0.7)";
  if (val >= 0.4) return "rgba(245, 158, 11, 0.5)";
  if (val >= 0.1) return "rgba(245, 158, 11, 0.2)";
  if (val >= -0.1) return "rgba(107, 114, 128, 0.15)";
  return "rgba(74, 222, 128, 0.3)";
}

export function CorrelationResult({ data, onOpenResearch, onAskDawo }: Props) {
  const matrix = data?.correlation_matrix || {};
  const symbols = Object.keys(matrix);
  const maxCorr = data?.max_correlated_pair;
  const divRatio = data?.diversification_ratio;
  const effectivePositions = data?.effective_positions;

  if (symbols.length === 0) {
    return (
      <div className="analysisResultPanel">
        <h3 className="analysisResultTitle">Correlation Map</h3>
        <p className="analysisResultDesc">Not enough price history to compute correlations. Requires at least 60 days of data.</p>
      </div>
    );
  }

  return (
    <div className="analysisResultPanel">
      <h3 className="analysisResultTitle">Correlation Map</h3>
      <p className="analysisResultDesc">
        How your holdings move relative to each other. High correlation (red) means positions move together — less diversification.
      </p>

      {/* Summary stats */}
      <div className="corrSummary">
        {divRatio != null && (
          <div className="corrSummaryItem">
            <span className="corrSummaryLabel">Diversification ratio</span>
            <span className={`corrSummaryValue ${divRatio >= 1.2 ? "positive" : "negative"}`}>
              {divRatio.toFixed(2)}×
            </span>
            <span className="corrSummaryNote">{divRatio >= 1.2 ? "Good — positions offset each other" : "Low — positions move together"}</span>
          </div>
        )}
        {maxCorr?.pair && (
          <div className="corrSummaryItem">
            <span className="corrSummaryLabel">Most correlated pair</span>
            <span className="corrSummaryValue negative">
              {maxCorr.pair[0]} + {maxCorr.pair[1]}
            </span>
            <span className="corrSummaryNote">{((maxCorr.correlation || 0) * 100).toFixed(0)}% correlated</span>
          </div>
        )}
        {effectivePositions != null && (
          <div className="corrSummaryItem">
            <span className="corrSummaryLabel">Effective positions</span>
            <span className="corrSummaryValue">{effectivePositions}</span>
            <span className="corrSummaryNote">After adjusting for correlation</span>
          </div>
        )}
      </div>

      {/* Heatmap */}
      <div className="corrHeatmap" style={{ gridTemplateColumns: `80px repeat(${symbols.length}, 1fr)` }}>
        {/* Header row */}
        <div className="corrCell corrCorner" />
        {symbols.map((s) => (
          <div key={`h-${s}`} className="corrCell corrHeader" onClick={() => onOpenResearch(s)}>{s}</div>
        ))}

        {/* Data rows */}
        {symbols.map((row) => (
          <>
            <div key={`r-${row}`} className="corrCell corrRowLabel" onClick={() => onOpenResearch(row)}>{row}</div>
            {symbols.map((col) => {
              const val = matrix[row]?.[col] ?? 0;
              const isSelf = row === col;
              return (
                <div
                  key={`${row}-${col}`}
                  className="corrCell corrValue"
                  style={{ background: isSelf ? "rgba(51,136,204,0.15)" : corrColor(val) }}
                  title={`${row} × ${col}: ${(val * 100).toFixed(0)}%`}
                >
                  {isSelf ? "—" : (val * 100).toFixed(0)}
                </div>
              );
            })}
          </>
        ))}
      </div>

      <div className="corrLegend">
        <span style={{ background: "rgba(74, 222, 128, 0.3)" }}>Negative</span>
        <span style={{ background: "rgba(107, 114, 128, 0.15)" }}>Low</span>
        <span style={{ background: "rgba(245, 158, 11, 0.3)" }}>Moderate</span>
        <span style={{ background: "rgba(239, 68, 68, 0.7)", color: "#fff" }}>High</span>
      </div>

      <div className="analysisResultActions">
        {onAskDawo && (
          <button className="analysisActionBtn" onClick={() => onAskDawo("Explain the correlation patterns in my portfolio and what they mean for my diversification")}>
            Ask the Analyst about this
          </button>
        )}
      </div>
    </div>
  );
}
