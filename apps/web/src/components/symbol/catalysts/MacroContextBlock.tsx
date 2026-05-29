"use client";

/**
 * MacroContextBlock — renders the live macroeconomic context for the
 * symbol on the Catalysts tab.
 *
 * Reads `catalystsPlus.macro_context` (shaped by
 * `/engines/analyst/catalysts-plus`) and surfaces:
 *   • Regime pill (expansion / late_cycle / recession / recovery)
 *   • Recession probability (NY Fed yield-curve model)
 *   • 4 key indicators (10Y, curve 2s10s, HY credit, VIX) with direction
 *   • Geopolitics: stress score + active themes
 *   • Sector-specific implication (one-line)
 *
 * Returns null when no macro context payload — the section is hidden
 * gracefully rather than rendering an empty card.
 */

import React from "react";
import { useIsMobile } from "@/lib/useIsMobile";

type Indicator = {
  label: string;
  value: string;
  direction?: "rising" | "falling" | "stable" | null;
  tag?: string | null;
};

export type MacroContextPayload = {
  regime?: "expansion" | "late_cycle" | "recession" | "recovery" | string | null;
  recession_prob?: number | null;
  active_signals?: string[];
  key_indicators?: Indicator[];
  geopolitics?: {
    stress_score?: number | null;
    active_themes?: string[];
  } | null;
  sector_implication?: string | null;
  sector?: string | null;
};

export type MacroContextBlockProps = {
  macro: MacroContextPayload | null | undefined;
};

const REGIME_TONE: Record<string, { color: string; bg: string; label: string }> = {
  expansion:   { color: "var(--tone-good)", bg: "rgba(74,222,128,0.10)",  label: "Expansion" },
  late_cycle:  { color: "var(--tone-warn)", bg: "rgba(251,191,36,0.10)",  label: "Late cycle" },
  recession:   { color: "var(--tone-bad)", bg: "rgba(248,113,113,0.12)", label: "Recession" },
  recovery:    { color: "var(--tone-info)", bg: "rgba(34,211,238,0.10)",  label: "Recovery" },
};

function DirectionArrow({ direction }: { direction?: string | null }) {
  if (direction === "rising") return <span style={{ color: "var(--tone-warn)" }}>↑</span>;
  if (direction === "falling") return <span style={{ color: "var(--tone-good)" }}>↓</span>;
  return null;
}

export function MacroContextBlock({ macro }: MacroContextBlockProps) {
  const isMobile = useIsMobile();
  if (!macro || !macro.regime) return null;

  const tone =
    REGIME_TONE[String(macro.regime).toLowerCase()] ?? REGIME_TONE.expansion;

  const indicators = macro.key_indicators || [];
  const geo = macro.geopolitics;
  const hasGeoThemes = Boolean(geo?.active_themes && geo.active_themes.length > 0);

  return (
    <div
      style={{
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
        padding: isMobile ? "12px 14px" : "16px 18px",
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      {/* ── Header: regime pill + recession prob ── */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 10,
          flexWrap: "wrap",
        }}
      >
        <span
          style={{
            padding: "3px 10px",
            fontSize: "0.66rem",
            fontWeight: 700,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            color: tone.color,
            background: tone.bg,
            border: `1px solid ${tone.color}50`,
            borderRadius: 4,
          }}
        >
          {tone.label}
        </span>
        <span style={{ fontSize: "0.78rem", fontWeight: 600, color: "var(--text)" }}>
          Macro context
        </span>
        {typeof macro.recession_prob === "number" && (
          <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
            · Recession prob:{" "}
            <span
              style={{
                color: macro.recession_prob > 30 ? "#fbbf24" : "var(--text)",
                fontWeight: 600,
              }}
            >
              {macro.recession_prob.toFixed(0)}%
            </span>
          </span>
        )}
      </div>

      {/* ── Indicator tiles ── */}
      {indicators.length > 0 && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: isMobile
              ? "repeat(2, 1fr)"
              : "repeat(4, 1fr)",
            gap: isMobile ? 8 : 12,
          }}
        >
          {indicators.map((ind, i) => (
            <div
              key={i}
              style={{
                background: "var(--bg-inset)",
                border: "1px solid var(--border, rgba(255,255,255,0.06))",
                borderRadius: 8,
                padding: isMobile ? "8px 10px" : "10px 12px",
                display: "flex",
                flexDirection: "column",
                gap: 2,
              }}
            >
              <div
                style={{
                  fontSize: "0.62rem",
                  color: "var(--muted)",
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                  fontWeight: 600,
                }}
              >
                {ind.label}
              </div>
              <div
                style={{
                  fontSize: "0.92rem",
                  fontWeight: 700,
                  color: "var(--text)",
                  fontVariantNumeric: "tabular-nums",
                  display: "flex",
                  alignItems: "baseline",
                  gap: 4,
                }}
              >
                {ind.value}
                <DirectionArrow direction={ind.direction} />
              </div>
              {ind.tag && (
                <div
                  style={{
                    fontSize: "0.6rem",
                    color: "var(--tone-bad)",
                    fontWeight: 600,
                    textTransform: "uppercase",
                    letterSpacing: "0.04em",
                  }}
                >
                  {ind.tag}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* ── Geopolitics ── */}
      {geo && (typeof geo.stress_score === "number" || hasGeoThemes) && (
        <div
          style={{
            display: "flex",
            flexDirection: isMobile ? "column" : "row",
            alignItems: isMobile ? "flex-start" : "center",
            gap: isMobile ? 6 : 10,
            fontSize: "0.72rem",
            color: "var(--muted)",
          }}
        >
          {typeof geo.stress_score === "number" && (
            <span>
              Geopolitics:{" "}
              <span
                style={{
                  color: geo.stress_score > 60 ? "#fbbf24" : "var(--text)",
                  fontWeight: 600,
                }}
              >
                {geo.stress_score}/100
              </span>
            </span>
          )}
          {hasGeoThemes && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {geo!.active_themes!.slice(0, 4).map((theme, i) => (
                <span
                  key={i}
                  style={{
                    padding: "2px 8px",
                    fontSize: "0.66rem",
                    background: "var(--bg-inset)",
                    border: "1px solid var(--border, rgba(255,255,255,0.08))",
                    borderRadius: 999,
                    color: "var(--text)",
                  }}
                >
                  {theme}
                </span>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ── Sector-specific implication ── */}
      {macro.sector_implication && (
        <div
          style={{
            fontSize: "0.74rem",
            color: "var(--muted)",
            fontStyle: "italic",
            lineHeight: 1.45,
            paddingTop: 8,
            borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
          }}
        >
          <span style={{ color: "var(--text)", fontStyle: "normal", fontWeight: 600 }}>
            {macro.sector || "Sector"} read:
          </span>{" "}
          {macro.sector_implication}
        </div>
      )}
    </div>
  );
}
