"use client";

/**
 * GeopoliticsCard — surface the Haiku-extracted stress score + themes.
 *
 * Themes can be either {theme, severity, regions} dicts (current
 * format) or plain strings (legacy). Severity tints the chip.
 */

import React from "react";
import type { MacroGeopolitics } from "@/lib/types";
import { CardHeader } from "./_internal/CardHeader";
import { FONT, SPACE, RADIUS, BORDER, TONE } from "./_tokens";

type Props = {
  geo: MacroGeopolitics | null;
};

const SEVERITY_COLOR: Record<string, string> = {
  high: TONE.bear,
  med:  TONE.caution,
  low:  "#9ca3af",
};

function normalizeTheme(t: any): { theme: string; severity: string; regions: string[] } {
  if (typeof t === "string") return { theme: t, severity: "med", regions: [] };
  if (t && typeof t === "object") {
    return {
      theme: String(t.theme || t.name || ""),
      severity: String(t.severity || "med").toLowerCase(),
      regions: Array.isArray(t.regions) ? t.regions : [],
    };
  }
  return { theme: "", severity: "med", regions: [] };
}

export function GeopoliticsCard({ geo }: Props) {
  if (!geo) return null;
  const themes = (geo.active_themes || []).map(normalizeTheme).filter((t) => t.theme);

  return (
    <div
      style={{
        background: "var(--card, #16181c)",
        border: BORDER.card,
        borderRadius: RADIUS.card,
        padding: SPACE.cardPad,
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <CardHeader title="Geopolitics" />
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        {typeof geo.stress_score === "number" && (
          <span style={{ fontSize: FONT.base, color: "var(--muted)" }}>
            Stress:{" "}
            <strong
              className="rd-num"
              style={{
                color: geo.stress_score > 60 ? TONE.caution : "var(--text)",
              }}
            >
              {geo.stress_score}/100
            </strong>
          </span>
        )}
        {typeof geo.gpr_index === "number" && (
          <span style={{ fontSize: FONT.base, color: "var(--muted)" }}>
            Policy uncertainty:{" "}
            <strong className="rd-num" style={{ color: "var(--text)" }}>{geo.gpr_index.toFixed(0)}</strong>
          </span>
        )}
      </div>

      {themes.length === 0 ? (
        <div style={{ fontSize: FONT.sm, color: "var(--muted)", fontStyle: "italic" }}>
          No active geopolitical themes flagged.
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {themes.map((t, i) => (
            <div
              key={i}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: FONT.base,
                color: "var(--text)",
              }}
            >
              <span
                aria-hidden
                style={{
                  width: 8,
                  height: 8,
                  borderRadius: RADIUS.pill,
                  background: SEVERITY_COLOR[t.severity] || SEVERITY_COLOR.med,
                  flexShrink: 0,
                }}
              />
              <span style={{ flex: 1 }}>{t.theme}</span>
              {t.severity && (
                <span
                  style={{
                    fontSize: "0.6rem",
                    fontWeight: 700,
                    letterSpacing: "0.05em",
                    color: SEVERITY_COLOR[t.severity] || SEVERITY_COLOR.med,
                    textTransform: "uppercase",
                  }}
                >
                  {t.severity}
                </span>
              )}
              {t.regions.length > 0 && (
                <span style={{ fontSize: FONT.xs, color: "var(--muted)" }}>
                  {t.regions.slice(0, 3).join(", ")}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
