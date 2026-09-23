"use client";

/**
 * RegimeHeaderStrip — the masthead row at the top of the Macro tab.
 *
 * Renders the current regime as a tone-pill plus headline stats
 * (recession probability, 10Y Treasury, regime score) and the list
 * of active signals (`curve_inverted`, `lei_negative`, ...).
 */

import React from "react";
import type { MacroRegime, MacroIndicator } from "@/lib/types";
import { Jargon } from "@/components/shared/Jargon";
import { episodesForRegime } from "@/lib/regimeEpisodes";

type Props = {
  regime: MacroRegime | null;
  indicators: MacroIndicator[];
  asof: { panel_date: string | null; regime_date: string | null };
  /**
   * The user's selected region. Drives which long-rate ("10Y") is
   * surfaced in the header strip and whether US-only widgets like
   * recession_prob / curve 2s10s are shown.
   */
  region?: string;
};

// Region → preferred long-rate indicator key for the "10Y" tile.
// Falls back to dgs10 when the panel doesn't have a regional series.
const LONG_RATE_BY_REGION: Record<string, { key: string; label: string }> = {
  US: { key: "dgs10",          label: "10Y" },
  EU: { key: "de_10y_monthly", label: "Bund 10Y" },
  GB: { key: "gb_10y_monthly", label: "Gilt 10Y" },
  JP: { key: "jp_10y_monthly", label: "JGB 10Y" },
};

const REGIME_TONE: Record<string, { color: string; bg: string; label: string }> = {
  expansion:  { color: "var(--tone-good)", bg: "rgba(74,222,128,0.10)",  label: "EXPANSION" },
  late_cycle: { color: "var(--tone-warn)", bg: "rgba(251,191,36,0.10)",  label: "LATE CYCLE" },
  recession:  { color: "var(--tone-bad)", bg: "rgba(248,113,113,0.12)", label: "RECESSION" },
  recovery:   { color: "var(--tone-info)", bg: "rgba(34,211,238,0.10)",  label: "RECOVERY" },
};

const SIGNAL_LABEL: Record<string, string> = {
  curve_inverted:        "Curve inverted",
  lei_negative:          "LEI negative",
  hy_widening:           "HY widening",
  vix_elevated:          "VIX elevated",
  recession_prob_high:   "Recession prob high",
  unemployment_elevated: "Unemployment elevated",
};

function formatAsof(panel: string | null, regime: string | null): string {
  const dt = panel || regime;
  if (!dt) return "warming up";
  try {
    return new Date(String(dt).slice(0, 10)).toLocaleDateString(undefined, {
      month: "short", day: "numeric", year: "numeric",
    });
  } catch {
    return String(dt).slice(0, 10);
  }
}

export function RegimeHeaderStrip({ regime, indicators, asof, region = "US" }: Props) {
  const tone = REGIME_TONE[String(regime?.regime || "expansion").toLowerCase()] || REGIME_TONE.expansion;
  const episodes = episodesForRegime(regime?.regime);
  const longRate = LONG_RATE_BY_REGION[region] ?? LONG_RATE_BY_REGION.US;
  const ind10y =
    indicators.find((i) => i.indicator === longRate.key) ??
    indicators.find((i) => i.indicator === "dgs10");
  const indCurve = indicators.find((i) => i.indicator === "t10y2y");
  const isUS = region === "US";

  return (
    <div
      style={{
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
        padding: "16px 20px",
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <span
          style={{
            padding: "5px 12px",
            fontSize: "0.72rem",
            fontWeight: 700,
            letterSpacing: "0.08em",
            color: tone.color,
            background: tone.bg,
            border: `1px solid ${tone.color}55`,
            borderRadius: 4,
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          {tone.label}
          <Jargon term="macro_regime" iconOnly />
        </span>
        {!isUS && (
          <span
            title="The macro regime classifier is anchored on US signals (yield curve, HY credit, LEI, recession probability). For non-US regions it shows the global cycle proxy."
            style={{
              fontSize: "0.66rem",
              color: "var(--muted)",
              fontStyle: "italic",
              letterSpacing: "0.02em",
            }}
          >
            US cycle proxy
          </span>
        )}
        {isUS && regime?.recession_prob != null && (
          <span style={{ fontSize: "0.84rem", color: "var(--muted)", display: "inline-flex", alignItems: "center", gap: 4 }}>
            Recession prob:{" "}
            <strong className="rd-num" style={{ color: regime.recession_prob > 30 ? "#fbbf24" : "var(--text)" }}>
              {regime.recession_prob.toFixed(1)}%
            </strong>
            <Jargon term="macro_recproba" iconOnly />
          </span>
        )}
        {ind10y && ind10y.value != null && (
          <span style={{ fontSize: "0.84rem", color: "var(--muted)" }}>
            {longRate.label}:{" "}
            <strong className="rd-num" style={{ color: "var(--text)" }}>{ind10y.value_fmt}</strong>
            {ind10y.trend_90d?.direction && (
              <span
                className="rd-num"
                style={{
                  marginLeft: 4,
                  fontSize: "0.7rem",
                  color: ind10y.trend_90d.direction === "rising" ? "#fbbf24" : "#4ade80",
                }}
              >
                {ind10y.trend_90d.direction === "rising" ? "↑" : ind10y.trend_90d.direction === "falling" ? "↓" : "→"}
                {ind10y.trend_90d.change != null && ` ${ind10y.trend_90d.change >= 0 ? "+" : ""}${(ind10y.trend_90d.change * 100).toFixed(0)} bps 90d`}
              </span>
            )}
          </span>
        )}
        {isUS && indCurve && indCurve.value != null && (
          <span style={{ fontSize: "0.84rem", color: "var(--muted)", display: "inline-flex", alignItems: "center", gap: 4 }}>
            <Jargon term="macro_t10y2y" label="Curve 2s10s" />
            <strong className="rd-num" style={{ color: indCurve.value < 0 ? "#f87171" : "var(--text)" }}>
              {indCurve.value_fmt}
            </strong>
            {indCurve.value < 0 && (
              <span style={{ marginLeft: 4, fontSize: "0.62rem", color: "var(--tone-bad)", fontWeight: 600 }}>
                INVERTED
              </span>
            )}
          </span>
        )}
        <span style={{ marginLeft: "auto", fontSize: "0.7rem", color: "var(--muted)" }}>
          Last refresh: {formatAsof(asof.panel_date, asof.regime_date)}
        </span>
      </div>

      {isUS && regime?.active_signals && regime.active_signals.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
          <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>Active signals:</span>
          {regime.active_signals.map((s) => (
            <span
              key={s}
              style={{
                padding: "2px 8px",
                fontSize: "0.7rem",
                background: "rgba(248,113,113,0.10)",
                border: "1px solid rgba(248,113,113,0.35)",
                borderRadius: 999,
                color: "var(--tone-bad)",
                fontWeight: 600,
              }}
            >
              {SIGNAL_LABEL[s] || s.replace(/_/g, " ")}
            </span>
          ))}
        </div>
      )}

      {episodes.length > 0 && (
        <div
          aria-label="historical regime episodes"
          style={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: 6,
            paddingTop: 2,
          }}
        >
          <span style={{ fontSize: "0.7rem", color: "var(--muted)" }}>Periods to inspect:</span>
          {episodes.slice(0, 3).map((episode) => (
            <span
              key={`${episode.window}-${episode.label}`}
              title={episode.why}
              style={{
                padding: "3px 8px",
                fontSize: "0.7rem",
                background: "var(--surface, rgba(255,255,255,0.04))",
                border: "1px solid var(--border-soft, rgba(255,255,255,0.10))",
                borderRadius: 999,
                color: "var(--text)",
                fontWeight: 600,
              }}
            >
              <span className="rd-num">{episode.window}</span> {episode.label}
            </span>
          ))}
          <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>analogues, not forecasts</span>
        </div>
      )}
    </div>
  );
}
