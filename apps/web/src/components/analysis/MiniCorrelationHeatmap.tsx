"use client";

type Props = {
  matrix: Record<string, Record<string, number>> | null;
  symbols: string[];
};

function corrColor(v: number): string {
  if (v >= 0.8) return "rgba(239, 68, 68, 0.7)";    // high positive — red
  if (v >= 0.5) return "rgba(245, 158, 11, 0.5)";   // moderate — amber
  if (v >= 0.2) return "rgba(245, 158, 11, 0.25)";  // low positive — light amber
  if (v >= -0.2) return "rgba(255, 255, 255, 0.05)"; // near zero — neutral
  return "rgba(59, 130, 246, 0.4)";                  // negative — blue
}

export function MiniCorrelationHeatmap({ matrix, symbols }: Props) {
  if (!matrix || symbols.length < 2) return null;

  const top = symbols.slice(0, 6); // max 6×6

  return (
    <div className="corrHeatmap">
      <h4 className="corrHeatmapTitle">Correlation (top holdings)</h4>
      <div className="corrGrid" style={{ gridTemplateColumns: `40px repeat(${top.length}, 1fr)` }}>
        {/* Header row */}
        <div className="corrCell corrCellEmpty" />
        {top.map((s) => (
          <div key={`h-${s}`} className="corrCell corrCellHeader">{s.slice(0, 4)}</div>
        ))}

        {/* Data rows */}
        {top.map((row) => (
          <>
            <div key={`r-${row}`} className="corrCell corrCellHeader">{row.slice(0, 4)}</div>
            {top.map((col) => {
              const val = matrix[row]?.[col] ?? matrix[col]?.[row] ?? (row === col ? 1 : 0);
              return (
                <div
                  key={`${row}-${col}`}
                  className="corrCell corrCellValue"
                  style={{ background: corrColor(val) }}
                  title={`${row} × ${col}: ${val.toFixed(2)}`}
                >
                  {row !== col ? val.toFixed(1) : ""}
                </div>
              );
            })}
          </>
        ))}
      </div>
      <div className="corrLegend">
        <span>🔵 Negative</span>
        <span>⚪ Low</span>
        <span>🟡 Moderate</span>
        <span>🔴 High</span>
      </div>
    </div>
  );
}
