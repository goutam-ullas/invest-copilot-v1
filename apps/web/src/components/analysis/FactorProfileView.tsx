"use client";

import { useState } from "react";
import { InterpretationBlock } from "./InterpretationBlock";
import { NextActionBar } from "./NextActionBar";

type Props = {
  factors: any;
  onOpenResearch: (symbol: string) => void;
  onSwitchModule: (module: string) => void;
  onBack: () => void;
};

const FACTOR_DEFS: Record<string, { benchmark: number; explain: string }> = {
  beta: { benchmark: 1.0, explain: "How much your portfolio moves relative to the market. 1.0 = same as S&P 500." },
  growth: { benchmark: 0, explain: "Tilt toward high-growth companies. Positive = growth-heavy, negative = slow-growth." },
  value: { benchmark: 0, explain: "Tilt toward cheap/undervalued companies. Positive = value-heavy, negative = expensive." },
  momentum: { benchmark: 0, explain: "Tilt toward stocks with recent price strength. Positive = momentum winners." },
  quality: { benchmark: 0, explain: "Tilt toward high-quality companies (strong balance sheets, high margins)." },
};

export function FactorProfileView({ factors, onOpenResearch, onSwitchModule, onBack }: Props) {
  const [expandedFactor, setExpandedFactor] = useState<string | null>(null);

  const tilts = factors?.tilts_json || factors || {};
  const interpretation = factors?.interpretation || "";
  const drivers = factors?.factor_drivers || {};

  if (!tilts || !Object.keys(tilts).length) {
    return (
      <div className="analysisResultView">
        <button className="analysisBackBtn" onClick={onBack}>← Back to Analysis</button>
        <div className="analysisError">Factor data not yet available for your holdings.</div>
      </div>
    );
  }

  const factorNames = ["beta", "growth", "value", "momentum", "quality"].filter((f) => tilts[f] != null);

  return (
    <div className="analysisResultView">
      <button className="analysisBackBtn" onClick={onBack}>← Back to Analysis</button>
      <h2 className="analysisResultTitle">Factor Profile</h2>
      <p className="analysisResultSub">What style exposures are driving your portfolio&apos;s behavior?</p>

      {interpretation && <InterpretationBlock text={interpretation} />}

      <div className="factorProfileList">
        {factorNames.map((f) => {
          const val = Number(tilts[f]) || 0;
          const def = FACTOR_DEFS[f] || { benchmark: 0, explain: "" };
          const isBeta = f === "beta";
          const displayVal = isBeta ? `${val.toFixed(2)}×` : `${val >= 0 ? "+" : ""}${val.toFixed(2)}`;
          const benchmarkLabel = isBeta ? "1.00×" : "0.00";
          const isExtreme = isBeta ? (val > 1.5 || val < 0.7) : Math.abs(val) > 0.2;
          const isExpanded = expandedFactor === f;

          // Bar position: for beta, center is 1.0, range 0-2; for others, center is 0, range -1 to +1
          const barPct = isBeta
            ? Math.max(5, Math.min(95, ((val - 0.5) / 2) * 100))
            : Math.max(5, Math.min(95, (val + 1) / 2 * 100));

          const factorDrivers = drivers[f] || [];

          return (
            <div key={f} className="factorProfileRow" onClick={() => setExpandedFactor(isExpanded ? null : f)}>
              <div className="factorProfileHeader">
                <span className="factorProfileName">{f.charAt(0).toUpperCase() + f.slice(1)}</span>
                <div className="factorProfileBarTrack">
                  <div className="factorProfileBarCenter" />
                  <div
                    className={`factorProfileBarFill ${isExtreme ? "factorProfileBarExtreme" : ""}`}
                    style={{
                      left: `${Math.min(barPct, 50)}%`,
                      width: `${Math.abs(barPct - 50)}%`,
                    }}
                  />
                </div>
                <div className="factorProfileValues">
                  <span className={`factorProfileValue ${isExtreme ? "factorProfileValueExtreme" : ""}`}>{displayVal}</span>
                  <span className="factorProfileBenchmark">{benchmarkLabel}</span>
                </div>
              </div>

              {isExpanded && (
                <div className="factorProfileDetail">
                  <p className="factorProfileExplain">{def.explain}</p>
                  {factorDrivers.length > 0 && (
                    <div className="factorProfileDrivers">
                      <span className="factorProfileDriversLabel">Driven by:</span>
                      {factorDrivers.map((d: any) => (
                        <span
                          key={d.symbol || d}
                          className="factorProfileDriverChip"
                          onClick={(e) => { e.stopPropagation(); onOpenResearch(d.symbol || d); }}
                        >
                          {d.symbol || d} {d.contribution ? `(${d.contribution > 0 ? "+" : ""}${d.contribution.toFixed(2)})` : ""}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <NextActionBar actions={[
        {
          label: "Stress test what high beta means",
          onClick: () => onSwitchModule("stress"),
          primary: true,
        },
        {
          label: "See correlation map",
          onClick: () => onSwitchModule("correlation"),
        },
      ]} />
    </div>
  );
}
