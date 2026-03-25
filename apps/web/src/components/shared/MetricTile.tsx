"use client";

import { useState } from "react";

type Status = "good" | "caution" | "concern";

type Props = {
  label: string;
  value: string;
  status: Status;
  statusLabel: string;
  explanation: string;
  benchmark?: string;
  detail?: string;
  className?: string;
};

export function MetricTile({ label, value, status, statusLabel, explanation, benchmark, detail, className }: Props) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className={`metricTile metricTile--${status} ${className || ""}`}>
      <div className="metricTileHeader">
        <span className={`metricTileDot metricTileDot--${status}`} />
        <span className="metricTileLabel">{label}</span>
      </div>
      <div className="metricTileValue">{value}</div>
      <div className="metricTileStatus">{statusLabel}</div>
      {benchmark && <div className="metricTileBenchmark">vs. {benchmark}</div>}
      <p className="metricTileExplain">{explanation}</p>
      {detail && (
        <>
          <button className="metricTileToggle" onClick={() => setExpanded(!expanded)}>
            {expanded ? "▾ Less" : "▸ Details"}
          </button>
          {expanded && <p className="metricTileDetail">{detail}</p>}
        </>
      )}
    </div>
  );
}
