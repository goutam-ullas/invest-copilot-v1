"use client";

/**
 * MacroCategorySection — collapsible block holding one category's
 * tiles. Desktop default = expanded; mobile defaults from caller
 * (Rates/Credit/Cycle expanded, rest collapsed).
 */

import React from "react";
import type { MacroIndicator } from "@/lib/types";
import { IndicatorTile } from "./IndicatorTile";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

type Props = {
  category: string;
  indicators: MacroIndicator[];
  expanded: boolean;
  onToggle: (category: string) => void;
  onTileClick?: (indicator: string) => void;
  isMobile?: boolean;
};

const CATEGORY_LABEL: Record<string, string> = {
  rates:        "Rates",
  credit:       "Credit",
  inflation:    "Inflation",
  growth:       "Growth",
  labor:        "Labor",
  consumer:     "Consumer",
  debt:         "Debt",
  activity:     "Activity",
  cross_asset:  "Cross-asset",
  cycle:        "Cycle",
  geopolitics:  "Geopolitics",
};

const CATEGORY_GLOSSARY: Record<string, GlossaryTerm> = {
  rates:        "macro_rates",
  credit:       "macro_credit",
  inflation:    "macro_inflation",
  growth:       "macro_growth",
  labor:        "macro_labor",
  consumer:     "macro_consumer",
  debt:         "macro_debt",
  activity:     "macro_activity",
  cross_asset:  "macro_cross_asset",
  cycle:        "macro_cycle",
  geopolitics:  "macro_geopolitics",
};

export function MacroCategorySection({
  category,
  indicators,
  expanded,
  onToggle,
  onTileClick,
  isMobile,
}: Props) {
  const label = CATEGORY_LABEL[category] || category;
  const glossaryTerm = CATEGORY_GLOSSARY[category];
  const count = indicators.length;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
        }}
      >
        <button
          type="button"
          onClick={() => onToggle(category)}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            background: "transparent",
            border: "none",
            padding: "4px 0",
            cursor: "pointer",
            color: "var(--text)",
            fontFamily: "inherit",
            textAlign: "left",
          }}
          aria-expanded={expanded}
        >
          <span
            style={{
              fontSize: "0.7rem",
              color: "var(--muted)",
              transform: expanded ? "rotate(90deg)" : "rotate(0)",
              transition: "transform 0.15s ease",
              display: "inline-block",
            }}
          >
            ▶
          </span>
          <span
            className="rd-sechead"
            style={{
              fontSize: "0.76rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              fontWeight: 700,
              color: "var(--text)",
            }}
          >
            {label}
          </span>
          <span className="rd-num" style={{ fontSize: "0.7rem", color: "var(--muted)", fontWeight: 500 }}>
            ({count})
          </span>
        </button>
        {glossaryTerm && <Jargon term={glossaryTerm} iconOnly />}
      </div>
      {expanded && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: isMobile
              ? "repeat(2, 1fr)"
              : "repeat(auto-fit, minmax(170px, 1fr))",
            gap: 10,
          }}
        >
          {indicators.map((ind) => (
            <IndicatorTile
              key={ind.indicator}
              indicator={ind}
              onClick={onTileClick}
            />
          ))}
        </div>
      )}
    </div>
  );
}
