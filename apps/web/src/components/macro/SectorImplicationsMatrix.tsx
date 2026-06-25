"use client";

/**
 * SectorImplicationsMatrix — 11-row table of GICS sectors with their
 * regime-specific one-line read + macro elasticity multiplier.
 */

import React from "react";
import type { MacroSectorImplications } from "@/lib/types";

type Props = {
  implications: MacroSectorImplications | null;
  isMobile?: boolean;
};

const SECTOR_ORDER = [
  "Information Technology",
  "Communication Services",
  "Consumer Discretionary",
  "Industrials",
  "Materials",
  "Financials",
  "Energy",
  "Health Care",
  "Real Estate",
  "Consumer Staples",
  "Utilities",
];

function elasticityTone(e: number): { color: string; label: string } {
  if (e >= 0.9) return { color: "var(--tone-bad)", label: "High" };
  if (e >= 0.6) return { color: "var(--tone-warn)", label: "Med" };
  return { color: "var(--tone-good)", label: "Low" };
}

export function SectorImplicationsMatrix({ implications, isMobile }: Props) {
  if (!implications) return null;
  const sectors = SECTOR_ORDER.filter((s) => s in (implications.by_sector || {}));

  return (
    <div
      style={{
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
        padding: "16px 20px",
        display: "flex",
        flexDirection: "column",
        gap: 10,
      }}
    >
      <div
        className="rd-sechead"
        style={{
          fontSize: "0.76rem",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          fontWeight: 700,
          color: "var(--text)",
          marginBottom: 4,
        }}
      >
        Sector reads · {implications.regime_used.replace("_", " ")}
      </div>
      {sectors.map((s) => {
        const elasticity = implications.elasticity?.[s] ?? 0.7;
        const tone = elasticityTone(elasticity);
        const implication = implications.by_sector[s] || "—";
        return (
          <div
            key={s}
            style={{
              display: "grid",
              gridTemplateColumns: isMobile ? "1fr" : "160px 80px 1fr",
              gap: isMobile ? 4 : 12,
              padding: "8px 0",
              borderBottom: "1px solid var(--border, rgba(255,255,255,0.04))",
              alignItems: "start",
            }}
          >
            <div style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>
              {s}
            </div>
            <div
              className="rd-num"
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                fontSize: "0.7rem",
                color: tone.color,
                fontWeight: 600,
              }}
            >
              <span
                style={{
                  width: 6,
                  height: 6,
                  borderRadius: 999,
                  background: tone.color,
                }}
              />
              {elasticity.toFixed(1)}× · {tone.label}
            </div>
            <div style={{ fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
              {implication}
            </div>
          </div>
        );
      })}
    </div>
  );
}
