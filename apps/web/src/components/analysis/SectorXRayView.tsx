"use client";

import { InterpretationBlock } from "./InterpretationBlock";
import { NextActionBar } from "./NextActionBar";
import { useState } from "react";

type Props = {
  xray: any;
  onOpenResearch: (symbol: string) => void;
  onSwitchModule: (module: string) => void;
  onBack: () => void;
};

export function SectorXRayView({ xray, onOpenResearch, onSwitchModule, onBack }: Props) {
  const [expandedSector, setExpandedSector] = useState<string | null>(null);

  if (!xray) return <div className="analysisError">Sector data not available.</div>;

  const sectorDetails: Record<string, any> = xray.sector_details || {};
  const missingSectors: string[] = xray.missing_sectors || [];

  // Sort: present sectors by weight desc, then missing sectors
  const presentSectors = Object.entries(sectorDetails)
    .filter(([, d]) => d.weight_pct > 0)
    .sort(([, a], [, b]) => b.weight_pct - a.weight_pct);

  const missingSectorEntries = Object.entries(sectorDetails)
    .filter(([, d]) => d.weight_pct === 0);

  // Find top overweight and biggest gap
  const topOverweight = presentSectors.find(([, d]) => d.delta_pct > 5);
  const topUnderweight = presentSectors.find(([, d]) => d.delta_pct < -3);
  const maxSectorWeight = presentSectors.length > 0 ? presentSectors[0][1].weight_pct : 0;

  const interpretation = topOverweight
    ? `Overweight ${topOverweight[0]} (+${topOverweight[1].delta_pct.toFixed(1)}% vs S&P 500)${missingSectors.length > 0 ? `, missing ${missingSectors.slice(0, 3).join(", ")}` : ""}. ${maxSectorWeight > 50 ? "More than half your portfolio is in one sector." : ""}`
    : missingSectors.length > 0
      ? `Missing ${missingSectors.length} sectors: ${missingSectors.slice(0, 3).join(", ")}. Sector gaps leave you exposed to industry-specific risks.`
      : "Well-balanced sector exposure across all major sectors.";

  return (
    <div className="analysisResultView">
      <button className="analysisBackBtn" onClick={onBack}>← Back to Analysis</button>
      <h2 className="analysisResultTitle">Sector X-Ray</h2>
      <p className="analysisResultSub">How is your portfolio allocated across sectors vs. the S&P 500?</p>

      <InterpretationBlock text={interpretation} />

      {/* Sector bar chart */}
      <div className="sectorBarChart">
        {presentSectors.map(([sector, detail]) => {
          const isExpanded = expandedSector === sector;
          const isOverweight = detail.delta_pct > 3;
          const isUnderweight = detail.delta_pct < -3;
          return (
            <div key={sector} className="sectorBarRow" onClick={() => setExpandedSector(isExpanded ? null : sector)}>
              <div className="sectorBarLabel">
                <span className="sectorBarName">{sector}</span>
                <span className={`sectorBarDelta ${isOverweight ? "positive" : isUnderweight ? "negative" : ""}`}>
                  {detail.delta_pct > 0 ? "+" : ""}{detail.delta_pct.toFixed(1)}%
                </span>
              </div>
              <div className="sectorBarTrack">
                <div
                  className={`sectorBarFill sectorBarPortfolio ${isOverweight ? "sectorBarOverweight" : ""}`}
                  style={{ width: `${Math.min(detail.weight_pct, 100)}%` }}
                />
                <div
                  className="sectorBarFill sectorBarBenchmark"
                  style={{ width: `${Math.min(detail.benchmark_pct, 100)}%` }}
                />
              </div>
              <div className="sectorBarValues">
                <span className="sectorBarPct">{detail.weight_pct.toFixed(1)}%</span>
                <span className="sectorBarBenchPct">{detail.benchmark_pct.toFixed(1)}%</span>
              </div>
              {isExpanded && detail.top_holdings?.length > 0 && (
                <div className="sectorBarHoldings">
                  {detail.top_holdings.map((h: any) => (
                    <span key={h.symbol} className="sectorHoldingChip" onClick={(e) => { e.stopPropagation(); onOpenResearch(h.symbol); }}>
                      {h.symbol} {h.weight_pct.toFixed(1)}%
                    </span>
                  ))}
                </div>
              )}
            </div>
          );
        })}

        {/* Missing sectors */}
        {missingSectorEntries.map(([sector, detail]) => (
          <div key={sector} className="sectorBarRow sectorBarMissing">
            <div className="sectorBarLabel">
              <span className="sectorBarName">{sector}</span>
              <span className="sectorBarDelta negative">-{detail.benchmark_pct.toFixed(1)}%</span>
            </div>
            <div className="sectorBarTrack">
              <div className="sectorBarFill sectorBarBenchmark" style={{ width: `${detail.benchmark_pct}%` }} />
            </div>
            <div className="sectorBarValues">
              <span className="sectorBarPct" style={{ color: "var(--tone-concern)" }}>0%</span>
              <span className="sectorBarBenchPct">{detail.benchmark_pct.toFixed(1)}%</span>
            </div>
          </div>
        ))}
      </div>

      {/* Legend */}
      <div className="sectorBarLegend">
        <span><span className="legendDot legendDotPortfolio" /> Your portfolio</span>
        <span><span className="legendDot legendDotBenchmark" /> S&P 500</span>
      </div>

      <NextActionBar actions={[
        {
          label: "Stress test this allocation",
          onClick: () => onSwitchModule("stress"),
          primary: true,
        },
        ...(topOverweight ? [{
          label: `Research ${topOverweight[1].top_holdings?.[0]?.symbol || topOverweight[0]}`,
          onClick: () => onOpenResearch(topOverweight[1].top_holdings?.[0]?.symbol || ""),
        }] : []),
      ]} />
    </div>
  );
}
