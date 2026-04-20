"use client";

/**
 * ThreeViewsPanel — Seeking-Alpha-style disagreement panel.
 *
 * Three parallel mini radial gauges showing implied upside % for
 *   Dawo       (view-colored)
 *   Consensus  (muted)
 *   Wall St hi (muted, outlined)
 *
 * When all 3 converge within 5 pp → "aligned" badge.
 * When Dawo diverges >15 pp from the max of the other two → "contrarian" badge.
 */

import React from "react";

export type ThreeViewsPanelProps = {
  view?: string | null;
  dawoUpsidePct?: number | null;
  consensusUpsidePct?: number | null;
  streetUpsidePct?: number | null;
  // Phase 7.7b — price targets rendered as secondary labels below each
  // ring. Users complained the three circles showed "+53%" / "+36%" /
  // "+57%" but never the dollar targets ($496 / $444 / $510) anchoring
  // them. The prices are already in the response; just thread them here.
  dawoTargetPrice?: number | null;
  consensusTargetPrice?: number | null;
  streetTargetPrice?: number | null;
  /**
   * Phase 7.7d — triad source for the Dawo target. When
   * "blended_multi_method" / "segment_weighted" / etc. we append a
   * short method tag under the "Dawo" ring label so users understand
   * what the $ anchor represents (multi-method blend vs single DCF).
   */
  dawoTriadSource?: string | null;
};

export function ThreeViewsPanel(props: ThreeViewsPanelProps) {
  const {
    view,
    dawoUpsidePct,
    consensusUpsidePct,
    streetUpsidePct,
    dawoTargetPrice,
    consensusTargetPrice,
    streetTargetPrice,
    dawoTriadSource,
  } = props;

  const dawoMethodTag =
    dawoTriadSource === "blended_multi_method"
      ? "multi-method"
      : dawoTriadSource === "segment_weighted"
      ? "segment SOTP"
      : dawoTriadSource === "aggregate_dcf"
      ? "DCF"
      : dawoTriadSource === "forward_pe_only"
      ? "forward P/E"
      : null;

  const viewColor =
    String(view || "").toUpperCase() === "POSITIVE"
      ? "var(--tone-good, #4ade80)"
      : String(view || "").toUpperCase() === "NEGATIVE"
      ? "var(--tone-bad, #f87171)"
      : "var(--tone-warn, #fbbf24)";

  // Disagreement badges. "Aligned" when all defined upsides cluster within
  // 5 pp; "Contrarian" when Dawo diverges ≥15 pp from the stronger of
  // consensus / street. Tooltip on each explains the threshold so the
  // badge doesn't read as an opaque label.
  const defined = [dawoUpsidePct, consensusUpsidePct, streetUpsidePct].filter(
    (v): v is number => typeof v === "number",
  );
  let badge: { label: string; color: string; tooltip: string } | null = null;
  if (defined.length >= 2) {
    const max = Math.max(...defined);
    const min = Math.min(...defined);
    if (max - min <= 5) {
      badge = {
        label: "Aligned",
        color: "var(--muted)",
        tooltip: "Dawo, consensus, and Wall St high cluster within 5 percentage points of upside — market agrees on direction and magnitude.",
      };
    } else if (typeof dawoUpsidePct === "number") {
      const otherMax = Math.max(
        ...[consensusUpsidePct, streetUpsidePct].filter((v): v is number => typeof v === "number"),
      );
      if (Math.abs(dawoUpsidePct - otherMax) >= 15) {
        const direction = dawoUpsidePct > otherMax ? "more bullish" : "more cautious";
        badge = {
          label: "Contrarian",
          color: viewColor,
          tooltip: `Dawo is ${direction} than the Street by ≥15 percentage points. See the variant perception callout above for what consensus is missing.`,
        };
      }
    }
  }

  return (
    <div
      style={{
        padding: "14px 16px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
      }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          marginBottom: 12,
        }}
      >
        <div
          style={{
            fontSize: "0.62rem",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
            color: "var(--muted)",
            fontWeight: 700,
          }}
        >
          Who sees what
        </div>
        {badge && (
          <span
            title={badge.tooltip}
            style={{
              fontSize: "0.58rem",
              fontWeight: 700,
              padding: "2px 8px",
              borderRadius: 999,
              background: `${badge.color === "var(--muted)" ? "rgba(255,255,255,0.08)" : "rgba(26,143,212,0.12)"}`,
              color: badge.color,
              textTransform: "uppercase",
              letterSpacing: "0.06em",
              cursor: "help",
            }}
          >
            {badge.label}
          </span>
        )}
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12 }}>
        <Gauge
          label="Dawo"
          sublabel={dawoMethodTag}
          value={dawoUpsidePct}
          priceTarget={dawoTargetPrice}
          color={viewColor}
          primary
        />
        <Gauge label="Consensus" value={consensusUpsidePct} priceTarget={consensusTargetPrice} color="var(--muted)" />
        <Gauge label="Wall St hi" value={streetUpsidePct} priceTarget={streetTargetPrice} color="var(--muted)" dashed />
      </div>
    </div>
  );
}

function Gauge({
  label,
  sublabel,
  value,
  priceTarget,
  color,
  primary,
  dashed,
}: {
  label: string;
  /** Optional method tag rendered under the label (e.g. "multi-method"). */
  sublabel?: string | null;
  value: number | null | undefined;
  /** Phase 7.7b — $ target shown beneath the ring. */
  priceTarget?: number | null;
  color: string;
  primary?: boolean;
  dashed?: boolean;
}) {
  const size = 88;
  const radius = 36;
  const circ = 2 * Math.PI * radius;
  const clamped =
    typeof value === "number" ? Math.max(-100, Math.min(100, value)) : null;
  // Map the percent to the fraction of the circle filled. ±50 % = half ring.
  const fillFraction = clamped !== null ? Math.abs(clamped) / 100 : 0;
  const dashArray = clamped !== null ? `${fillFraction * circ} ${circ}` : `0 ${circ}`;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 6,
      }}
    >
      <div style={{ position: "relative", width: size, height: size }}>
        <svg width={size} height={size} style={{ transform: "rotate(-90deg)" }}>
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="var(--border, rgba(255,255,255,0.12))"
            strokeWidth={5}
          />
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke={color}
            strokeWidth={5}
            strokeLinecap="round"
            strokeDasharray={dashed ? "3 3" : dashArray}
            strokeDashoffset={dashed ? 0 : circ / 4}
          />
        </svg>
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <div
            style={{
              fontSize: primary ? "0.95rem" : "0.82rem",
              fontWeight: 700,
              color,
              fontVariantNumeric: "tabular-nums",
              lineHeight: 1,
            }}
          >
            {clamped !== null ? `${clamped >= 0 ? "+" : ""}${clamped.toFixed(0)}%` : "—"}
          </div>
        </div>
      </div>
      {/* Phase 7.7b \u2014 $ target below the ring, above the label. Formatted
          compactly with no decimals for values \u2265$100, 2 decimals below.
          Falls back to em-dash when price is null (graceful fallback for
          symbols missing sell_side_pt / sell_side_pt_high). */}
      <div
        style={{
          fontSize: "0.8rem",
          fontWeight: 700,
          color: "var(--text)",
          fontVariantNumeric: "tabular-nums",
          lineHeight: 1,
        }}
      >
        {formatPrice(priceTarget)}
      </div>
      <div
        style={{
          fontSize: "0.62rem",
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          fontWeight: 600,
          textAlign: "center",
          lineHeight: 1.3,
        }}
      >
        {label}
        {sublabel && (
          <div
            style={{
              fontSize: "0.56rem",
              fontWeight: 500,
              color: "var(--muted)",
              opacity: 0.75,
              letterSpacing: "0.02em",
              textTransform: "none",
              marginTop: 1,
            }}
          >
            {sublabel}
          </div>
        )}
      </div>
    </div>
  );
}

function formatPrice(p: number | null | undefined): string {
  if (typeof p !== "number" || !Number.isFinite(p)) return "—";
  if (p >= 100) return `$${Math.round(p).toLocaleString("en-US")}`;
  return `$${p.toFixed(2)}`;
}
