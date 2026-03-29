"use client";

type Props = {
  factorTilts: Record<string, any>;
};

const FACTORS = ["momentum", "value", "quality", "growth", "size"];

export function FactorProfileModule({ factorTilts }: Props) {
  if (!factorTilts || Object.keys(factorTilts).length === 0) {
    return <p className="wbModuleEmpty">Factor data not yet available for your holdings.</p>;
  }

  return (
    <div className="factorModule">
      {FACTORS.map((f) => {
        const data = factorTilts[f];
        const tilt = typeof data === "object" ? (data?.tilt || data?.portfolio || 0) : (data || 0);
        const absT = Math.abs(Number(tilt));
        const normalized = (Number(tilt) + 1) / 2; // -1..+1 → 0..1
        const barPct = Math.max(5, Math.min(95, normalized * 100));
        const isHigh = absT > 0.15;

        return (
          <div key={f} className="factorRow">
            <span className="factorLabel">{f.charAt(0).toUpperCase() + f.slice(1)}</span>
            <div className="factorTrack">
              <div className="factorCenter" />
              <div
                className={`factorFill ${Number(tilt) >= 0 ? "factorFillPos" : "factorFillNeg"}`}
                style={{
                  left: `${Math.min(barPct, 50)}%`,
                  width: `${Math.abs(barPct - 50)}%`,
                }}
              />
            </div>
            <span className={`factorValue ${isHigh ? "factorValueHigh" : ""}`}>
              {Number(tilt) >= 0 ? "+" : ""}{Number(tilt).toFixed(2)}
            </span>
          </div>
        );
      })}

      {/* Beta separately */}
      {factorTilts.beta && (
        <div className="factorRow" style={{ marginTop: 8, paddingTop: 8, borderTop: "1px solid var(--border)" }}>
          <span className="factorLabel">Beta</span>
          <div className="factorTrack">
            <div className="factorCenter" />
            <div
              className={`factorFill ${Number(factorTilts.beta?.portfolio || factorTilts.beta) > 1 ? "factorFillPos" : "factorFillNeg"}`}
              style={{
                left: "50%",
                width: `${Math.min(Math.abs((Number(factorTilts.beta?.portfolio || factorTilts.beta) - 1) * 50), 45)}%`,
              }}
            />
          </div>
          <span className="factorValue">
            {Number(factorTilts.beta?.portfolio || factorTilts.beta).toFixed(2)}×
          </span>
        </div>
      )}

      <p className="factorFooter">Factor tilts vs market. Values near 0 = balanced exposure.</p>
    </div>
  );
}
