"use client";

/**
 * RegionSelector — pill row above the Macro tab letting the user
 * switch between regional panels. Selection is persisted to
 * localStorage so the user lands on their last-picked region next
 * time. Global cross-asset indicators always show alongside the
 * regional panel.
 */

import React from "react";

export type MacroRegion = "US" | "EU" | "GB" | "JP" | "CN";

const REGIONS: { key: MacroRegion; label: string; flag: string }[] = [
  { key: "US", label: "United States", flag: "🇺🇸" },
  { key: "EU", label: "Eurozone",      flag: "🇪🇺" },
  { key: "GB", label: "United Kingdom", flag: "🇬🇧" },
  { key: "JP", label: "Japan",         flag: "🇯🇵" },
  { key: "CN", label: "China",         flag: "🇨🇳" },
];

type Props = {
  value: MacroRegion;
  onChange: (region: MacroRegion) => void;
};

export function RegionSelector({ value, onChange }: Props) {
  return (
    <div
      style={{
        display: "flex",
        gap: 6,
        flexWrap: "wrap",
        padding: "4px 0",
      }}
      role="tablist"
      aria-label="Macro region"
    >
      {REGIONS.map((r) => {
        const active = r.key === value;
        return (
          <button
            key={r.key}
            type="button"
            role="tab"
            aria-selected={active}
            title={r.label}
            onClick={() => onChange(r.key)}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              padding: "8px 14px",
              minHeight: 36,
              fontSize: "0.78rem",
              fontWeight: active ? 700 : 500,
              color: active ? "var(--text, #e8eaed)" : "var(--muted, #9ca3af)",
              background: active ? "rgba(26,143,212,0.12)" : "rgba(255,255,255,0.02)",
              border: `1px solid ${active ? "var(--accent, #1A8FD4)" : "var(--border, rgba(255,255,255,0.08))"}`,
              borderRadius: 999,
              cursor: "pointer",
              fontFamily: "inherit",
              transition: "border-color 0.15s ease, background 0.15s ease",
            }}
          >
            <span style={{ fontSize: "0.9rem", lineHeight: 1 }}>{r.flag}</span>
            {r.key}
          </button>
        );
      })}
    </div>
  );
}
