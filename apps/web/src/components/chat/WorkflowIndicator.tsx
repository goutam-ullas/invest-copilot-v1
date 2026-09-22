"use client";

import React from "react";

const STAGES = [
  { id: "strategy", label: "Strategy", tools: ["portfolio_summary", "factor_attribution", "concentration_analysis"] },
  { id: "research", label: "Research", tools: ["natural_language_screen", "get_opportunities", "estimate_momentum"] },
  { id: "deep_dive", label: "Deep Dive", tools: ["get_la_verdict", "valuation_deep_dive", "peer_comparison", "compare_symbols", "forensic_check"] },
  { id: "risks", label: "Risks", tools: ["stress_test", "monte_carlo_simulation", "historical_scenario_replay"] },
  { id: "contrarian", label: "Contrarian", tools: [] },
  { id: "sizing", label: "Sizing", tools: ["position_sizing", "portfolio_what_if"] },
  { id: "monitor", label: "Monitor", tools: [] },
];

type Props = {
  completedTools: Set<string>;
};

export function WorkflowIndicator({ completedTools }: Props) {
  // Detect current stage — latest stage with a completed tool
  let currentIdx = -1;
  for (let i = STAGES.length - 1; i >= 0; i--) {
    if (STAGES[i].tools.some(t => completedTools.has(t))) {
      currentIdx = i;
      break;
    }
  }

  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      gap: 0,
      padding: "3px 8px",
      flexShrink: 0,
      overflow: "hidden",
    }}>
      {STAGES.map((stage, i) => {
        const isPast = i < currentIdx;
        const isCurrent = i === currentIdx;
        const isFuture = i > currentIdx;

        return (
          <React.Fragment key={stage.id}>
            {i > 0 && (
              <span style={{
                fontSize: "0.5rem",
                color: isPast || isCurrent ? "var(--muted)" : "#333",
                margin: "0 2px",
              }}>›</span>
            )}
            <span style={{
              fontSize: "0.56rem",
              fontWeight: isCurrent ? 700 : 400,
              color: isCurrent ? "var(--accent, #1A8FD4)" : isPast ? "var(--muted)" : "#444",
              whiteSpace: "nowrap",
              letterSpacing: "0.02em",
            }}>
              {isPast && "✓ "}{stage.label}
            </span>
          </React.Fragment>
        );
      })}
    </div>
  );
}
