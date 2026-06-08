"use client";

import { useState } from "react";

type Observation = {
  id: string;
  category: "concentration" | "quality" | "sector" | "risk";
  headline: string;
  detail: string;
  symbol?: string;
  compareSymbol?: string;
};

type Props = {
  observations: Observation[];
  onOpenResearch: (symbol: string) => void;
  onAskDawo: (question: string) => void;
};

const CATEGORY_DOTS: Record<string, string> = {
  concentration: "var(--tone-caution)",
  quality: "var(--accent)",
  sector: "var(--tone-concern)",
  risk: "var(--tone-bad)",
};

export function Observations({ observations, onOpenResearch, onAskDawo }: Props) {
  const [expanded, setExpanded] = useState<string | null>(null);

  if (observations.length === 0) {
    return (
      <div className="obsEmpty">
        <span className="obsEmptyIcon">✓</span>
        <p>Portfolio is well-balanced. No significant observations at this time.</p>
      </div>
    );
  }

  return (
    <div className="obsContainer">
      {observations.map((obs) => (
        <div key={obs.id} className={`obsCard ${expanded === obs.id ? "obsCardExpanded" : ""}`}>
          <button className="obsHeader" onClick={() => setExpanded(expanded === obs.id ? null : obs.id)}>
            <span className="obsDot" style={{ background: CATEGORY_DOTS[obs.category] || "var(--muted)" }} />
            <span className="obsHeadline">{obs.headline}</span>
            <span className="obsChevron">{expanded === obs.id ? "▾" : "▸"}</span>
          </button>

          {expanded === obs.id && (
            <div className="obsBody">
              <p className="obsDetail">{obs.detail}</p>
              <div className="obsActions">
                {obs.symbol && (
                  <button className="obsActionBtn" onClick={() => onOpenResearch(obs.symbol!)}>
                    Research {obs.symbol} →
                  </button>
                )}
                {obs.compareSymbol && (
                  <button className="obsActionBtn" onClick={() => onOpenResearch(obs.compareSymbol!)}>
                    Research {obs.compareSymbol} →
                  </button>
                )}
                <button
                  className="obsActionBtn obsActionAsk"
                  onClick={() => onAskDawo(`Tell me more about: ${obs.headline}`)}
                >
                  Ask the Analyst →
                </button>
              </div>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
