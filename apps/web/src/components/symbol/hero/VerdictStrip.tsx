"use client";

/**
 * VerdictStrip — right column of the Phase 7 hero.
 *
 * Shows the conviction + risk/reward + next catalyst + guidance
 * trajectory as a compact vertical stack. The compass on the left
 * handles the "is this lopsided?" framing; this strip answers
 * "what's coming up and how confident are we?"
 *
 * All fields degrade gracefully — missing values render as "—".
 */

import React from "react";
import type { StressSummary, GuidanceTrajectory } from "@/lib/symbolTypes";

export type VerdictStripProps = {
  conviction?: number | null;
  riskReward?: number | null;
  expectedPrice?: number | null; // from stress_summary.expected_price (probability-weighted)
  currentPrice?: number | null; // for the % vs current on expected price
  timeToCatalystDays?: number | null;
  nextCatalystTitle?: string | null; // First item from ck.catalysts[]
  guidanceTrajectory?: GuidanceTrajectory | null;
  stressSummary?: StressSummary | null;

  /** Click handler for the catalyst pill — should scroll / switch to Catalysts tab. */
  onCatalystClick?: () => void;
};

export function VerdictStrip(props: VerdictStripProps) {
  const {
    conviction,
    riskReward,
    expectedPrice,
    currentPrice,
    timeToCatalystDays,
    nextCatalystTitle,
    guidanceTrajectory,
    stressSummary,
    onCatalystClick,
  } = props;

  const convictionLabel =
    typeof conviction === "number" ? Math.round(conviction).toString() : "—";
  const convictionBand =
    typeof conviction === "number"
      ? conviction >= 70
        ? "High"
        : conviction >= 50
        ? "Moderate"
        : "Low"
      : "—";

  const expectedUpsidePct =
    typeof expectedPrice === "number" &&
    typeof currentPrice === "number" &&
    currentPrice > 0
      ? ((expectedPrice - currentPrice) / currentPrice) * 100
      : null;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 14,
        padding: "4px 2px",
      }}
    >
      {/* ----- Conviction + Risk/Reward ----- */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1fr 1fr",
          gap: 10,
        }}
      >
        <Stat label="Conviction" primary={convictionLabel} secondary={convictionBand} />
        <Stat
          label="Risk / Reward"
          primary={
            typeof riskReward === "number" ? `${riskReward.toFixed(1)} : 1` : "—"
          }
          secondary={
            typeof riskReward === "number"
              ? riskReward >= 2.0
                ? "Attractive"
                : riskReward >= 1.0
                ? "Fair"
                : "Skewed"
              : "—"
          }
          secondaryTone={
            typeof riskReward === "number"
              ? riskReward >= 2.0
                ? "good"
                : riskReward >= 1.0
                ? "warn"
                : "bad"
              : undefined
          }
        />
      </div>

      {/* ----- Expected price (probability-weighted) ----- */}
      <Stat
        label="Expected price"
        primary={
          typeof expectedPrice === "number" ? `$${expectedPrice.toFixed(2)}` : "—"
        }
        secondary={
          typeof expectedUpsidePct === "number"
            ? `${expectedUpsidePct >= 0 ? "+" : ""}${expectedUpsidePct.toFixed(1)}% prob-weighted`
            : stressSummary?.probability_source === "default_prior_25_50_25"
            ? "default 25/50/25 prior"
            : "—"
        }
        hint="Weighted by bull/base/bear probabilities"
      />

      {/* ----- Next catalyst pill ----- */}
      <button
        type="button"
        onClick={onCatalystClick}
        disabled={!onCatalystClick}
        style={{
          background: "var(--card2, #1a1c20)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          padding: "10px 12px",
          textAlign: "left",
          cursor: onCatalystClick ? "pointer" : "default",
          display: "flex",
          flexDirection: "column",
          gap: 4,
          fontFamily: "inherit",
          color: "inherit",
        }}
      >
        <div
          style={{
            fontSize: "0.6rem",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
            color: "var(--muted, #9ca3af)",
          }}
        >
          Next catalyst
        </div>
        <div
          style={{
            fontSize: "0.88rem",
            fontWeight: 600,
            color: "var(--text, #e8eaed)",
          }}
        >
          {typeof timeToCatalystDays === "number"
            ? `in ${timeToCatalystDays} day${timeToCatalystDays === 1 ? "" : "s"}`
            : "None scheduled"}
        </div>
        {nextCatalystTitle && (
          <div
            style={{
              fontSize: "0.72rem",
              color: "var(--muted)",
              lineHeight: 1.35,
              overflow: "hidden",
              display: "-webkit-box",
              WebkitLineClamp: 2,
              WebkitBoxOrient: "vertical",
            }}
          >
            {nextCatalystTitle}
          </div>
        )}
      </button>

      {/* ----- Guidance trajectory sparkline (Phase 6.1f) ----- */}
      {guidanceTrajectory && guidanceTrajectory.n_quarters >= 2 && (
        <GuidanceSparkline trajectory={guidanceTrajectory} />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Stat tile
// ---------------------------------------------------------------------------

function Stat({
  label,
  primary,
  secondary,
  secondaryTone,
  hint,
}: {
  label: string;
  primary: string;
  secondary: string;
  secondaryTone?: "good" | "warn" | "bad";
  hint?: string;
}) {
  const toneColor =
    secondaryTone === "good"
      ? "var(--tone-good, #4ade80)"
      : secondaryTone === "bad"
      ? "var(--tone-bad, #f87171)"
      : secondaryTone === "warn"
      ? "var(--tone-warn, #fbbf24)"
      : "var(--muted, #9ca3af)";

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 3,
        padding: "2px 4px",
      }}
      title={hint}
    >
      <div
        style={{
          fontSize: "0.58rem",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          color: "var(--muted, #9ca3af)",
        }}
      >
        {label}
      </div>
      <div
        style={{
          fontSize: "1.1rem",
          fontWeight: 700,
          color: "var(--text, #e8eaed)",
          lineHeight: 1.1,
          fontVariantNumeric: "tabular-nums",
        }}
      >
        {primary}
      </div>
      <div
        style={{
          fontSize: "0.68rem",
          color: toneColor,
          lineHeight: 1.3,
        }}
      >
        {secondary}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Guidance Sparkline (Phase 6.1f)
// ---------------------------------------------------------------------------

function GuidanceSparkline({ trajectory }: { trajectory: GuidanceTrajectory }) {
  const { directions, pattern, n_quarters } = trajectory;

  const patternLabel =
    pattern === "durable_raise"
      ? "Durable raise"
      : pattern === "durable_cut"
      ? "Durable cut"
      : pattern === "mixed"
      ? "Mixed"
      : "Insufficient data";
  const patternColor =
    pattern === "durable_raise"
      ? "var(--tone-good, #4ade80)"
      : pattern === "durable_cut"
      ? "var(--tone-bad, #f87171)"
      : pattern === "mixed"
      ? "var(--tone-warn, #fbbf24)"
      : "var(--muted, #9ca3af)";

  return (
    <div
      style={{
        padding: "8px 10px",
        background: "var(--card2, #1a1c20)",
        border: "1px solid var(--border, rgba(255,255,255,0.06))",
        borderRadius: 10,
        display: "flex",
        alignItems: "center",
        gap: 10,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
        {[...directions].reverse().map((d, i) => (
          <DirectionArrow key={i} dir={d} />
        ))}
      </div>
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          flex: 1,
          minWidth: 0,
        }}
      >
        <div
          style={{
            fontSize: "0.68rem",
            fontWeight: 600,
            color: patternColor,
            lineHeight: 1.2,
          }}
        >
          {patternLabel}
        </div>
        <div
          style={{
            fontSize: "0.6rem",
            color: "var(--muted, #9ca3af)",
          }}
        >
          {`Last ${n_quarters}Q guidance`}
        </div>
      </div>
    </div>
  );
}

function DirectionArrow({ dir }: { dir: string }) {
  let symbol = "→";
  let color = "var(--muted, #9ca3af)";
  if (dir === "raised") {
    symbol = "↑";
    color = "var(--tone-good, #4ade80)";
  } else if (dir === "lowered") {
    symbol = "↓";
    color = "var(--tone-bad, #f87171)";
  } else if (dir === "maintained") {
    symbol = "→";
    color = "var(--tone-warn, #fbbf24)";
  }
  return (
    <span
      style={{
        display: "inline-block",
        width: 14,
        height: 14,
        lineHeight: "14px",
        textAlign: "center",
        fontSize: "0.78rem",
        fontWeight: 700,
        color,
      }}
    >
      {symbol}
    </span>
  );
}
