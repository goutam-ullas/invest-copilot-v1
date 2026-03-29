"use client";

import { InterpretationBlock } from "./InterpretationBlock";
import { MethodologyToggle } from "./MethodologyToggle";
import { NextActionBar } from "./NextActionBar";

type Props = {
  risk: any;
  onOpenResearch: (symbol: string) => void;
  onSwitchModule: (module: string) => void;
  onBack: () => void;
};

function corrColor(v: number): string {
  if (v >= 0.8) return "rgba(239, 68, 68, 0.5)";
  if (v >= 0.5) return "rgba(245, 158, 11, 0.35)";
  if (v >= 0.2) return "rgba(245, 158, 11, 0.15)";
  if (v >= -0.2) return "rgba(255, 255, 255, 0.05)";
  return "rgba(59, 130, 246, 0.3)";
}

export function CorrelationMapView({ risk, onOpenResearch, onSwitchModule, onBack }: Props) {
  if (!risk?.available || !risk?.correlation_matrix) {
    return (
      <div className="analysisResultView">
        <button className="analysisBackBtn" onClick={onBack}>← Back to Analysis</button>
        <div className="analysisError">Correlation data requires sufficient price history for your holdings.</div>
      </div>
    );
  }

  const matrix = risk.correlation_matrix || {};
  const symbols = Object.keys(matrix).slice(0, 10); // max 10
  const clusters = risk.correlation_clusters || [];
  const maxPair = risk.max_correlated_pair;
  const divRatio = risk.diversification_ratio;
  const timeframe = risk.timeframe_label || `Based on ${risk.days_used || 252} trading days`;

  // Synthesis
  const independentBets = symbols.length - clusters.reduce((sum: number, c: any) => sum + c.symbols.length - 1, 0);
  const synthesis = maxPair
    ? `Your portfolio has ~${Math.max(1, independentBets)} independent bets among ${symbols.length} holdings. ${maxPair.pair[0]} and ${maxPair.pair[1]} are the most correlated pair (${maxPair.correlation.toFixed(2)}).${divRatio ? ` Diversification ratio: ${divRatio.toFixed(2)}× (${divRatio > 1.3 ? "well diversified" : divRatio > 1.0 ? "moderate" : "low — positions behave similarly"}).` : ""}`
    : `Correlation analysis for ${symbols.length} holdings.`;

  return (
    <div className="analysisResultView">
      <button className="analysisBackBtn" onClick={onBack}>← Back to Analysis</button>
      <h2 className="analysisResultTitle">Correlation Map</h2>
      <p className="analysisResultSub">Are your holdings truly diversified, or do they move together?</p>

      <InterpretationBlock text={synthesis} />

      {/* Heatmap */}
      <div className="heatmapContainer">
        <div className="heatmapGrid" style={{ gridTemplateColumns: `60px repeat(${symbols.length}, 1fr)` }}>
          {/* Header row */}
          <div className="heatmapCorner" />
          {symbols.map((s) => (
            <div key={`h-${s}`} className="heatmapHeaderCell">{s}</div>
          ))}

          {/* Data rows */}
          {symbols.map((s1) => (
            <>
              <div key={`l-${s1}`} className="heatmapRowLabel">{s1}</div>
              {symbols.map((s2) => {
                const val = s1 === s2 ? 1.0 : (matrix[s1]?.[s2] ?? matrix[s2]?.[s1] ?? null);
                const isDiagonal = s1 === s2;
                return (
                  <div
                    key={`${s1}-${s2}`}
                    className={`heatmapCell ${isDiagonal ? "heatmapCellDiag" : ""}`}
                    style={{ background: isDiagonal ? "rgba(255,255,255,0.08)" : corrColor(val || 0) }}
                    title={`${s1} × ${s2}: ${val?.toFixed(2) ?? "N/A"}`}
                  >
                    {val != null ? (isDiagonal ? "" : val.toFixed(2)) : "—"}
                  </div>
                );
              })}
            </>
          ))}
        </div>
      </div>

      {/* Scale + timeframe */}
      <div className="heatmapScale">
        <div className="heatmapScaleBar">
          <span style={{ background: "rgba(59, 130, 246, 0.3)" }} />
          <span style={{ background: "rgba(255,255,255,0.05)" }} />
          <span style={{ background: "rgba(245, 158, 11, 0.15)" }} />
          <span style={{ background: "rgba(245, 158, 11, 0.35)" }} />
          <span style={{ background: "rgba(239, 68, 68, 0.5)" }} />
        </div>
        <div className="heatmapScaleLabels">
          <span>Negative</span>
          <span>Low</span>
          <span>Moderate</span>
          <span>High</span>
          <span>Very high</span>
        </div>
        <p className="heatmapTimeframe">{timeframe}. Values above 0.7 indicate high co-movement.</p>
      </div>

      {/* Clusters */}
      {clusters.length > 0 && (
        <div className="analysisSection">
          <h3 className="analysisSectionTitle">Correlated clusters</h3>
          {clusters.map((cl: any, i: number) => (
            <div key={i} className="clusterCard">
              <div className="clusterSymbols">
                {cl.symbols.map((s: string) => (
                  <span key={s} className="clusterChip" onClick={() => onOpenResearch(s)}>{s}</span>
                ))}
              </div>
              <p className="clusterNote">{cl.note}</p>
            </div>
          ))}
        </div>
      )}

      <MethodologyToggle text={`Pearson correlation computed from ${risk.days_used || 252} trading days of daily returns. Minimum 20 overlapping days required per pair. Clusters are groups where all pairwise correlations exceed 0.7.`} />

      <NextActionBar actions={[
        {
          label: "Stress test correlated positions",
          onClick: () => onSwitchModule("stress"),
          primary: true,
        },
        ...(maxPair ? [{
          label: `Research ${maxPair.pair[0]}`,
          onClick: () => onOpenResearch(maxPair.pair[0]),
        }] : []),
      ]} />
    </div>
  );
}
