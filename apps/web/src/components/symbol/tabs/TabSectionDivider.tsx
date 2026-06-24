"use client";

/**
 * TabSectionDivider — Phase P3 (extracted to shared location in Phase R1).
 *
 * Small uppercase divider between macro groups within a tab body. Used by
 * ThesisTab (Decision frame · Reasoning · What would change the view) and
 * ValuationTab (Decision frame · Triangulated view · Drill-downs · Key
 * metrics). Mirrors the section divider inside the Risks tab so the visual
 * language stays consistent across all per-symbol tabs.
 */

import React from "react";

export type TabSectionDividerProps = {
  label: string;
};

export function TabSectionDivider({ label }: TabSectionDividerProps) {
  return (
    <div
      className="rd-sechead"
      style={{
        display: "flex",
        alignItems: "center",
        gap: 10,
        color: "var(--muted)",
        fontSize: "0.6rem",
        fontWeight: 700,
        letterSpacing: "0.1em",
        textTransform: "uppercase",
        paddingTop: 4,
        marginTop: 4,
      }}
      aria-hidden
    >
      <div
        style={{
          flex: 1,
          height: 1,
          background: "var(--border, rgba(255,255,255,0.06))",
        }}
      />
      <span style={{ opacity: 0.85 }}>{label}</span>
      <div
        style={{
          flex: 1,
          height: 1,
          background: "var(--border, rgba(255,255,255,0.06))",
        }}
      />
    </div>
  );
}
