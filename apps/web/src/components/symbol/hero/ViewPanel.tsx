"use client";

/**
 * ViewPanel — right side of the Phase 7.1 hero mid-split.
 *
 * Text-led summary of Dawo's call on the symbol. Replaces the
 * retired VerdictStrip tiles. Shows, top-to-bottom:
 *
 *   - View badge (POSITIVE / NEUTRAL / NEGATIVE, color-coded)
 *   - ViewGauge + conviction band
 *   - Base target price + upside %
 *   - Next catalyst pill (days out + title → Catalysts tab)
 *
 * No R/R, no expected price, no guidance sparkline — those live
 * in the Thesis and Catalysts tabs. Lean hero per Phase 7.1 plan.
 *
 * Graceful: every field falls back to "—" when null.
 */

import React from "react";
import { ViewGauge } from "./ViewGauge";

export type ViewPanelProps = {
  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string | null;
  conviction?: number | null;
  baseTargetPrice?: number | null;
  upsidePct?: number | null;
  /**
   * True when the view (POSITIVE/NEGATIVE) disagrees with the sign of
   * upside_pct. Shown as a muted "target doesn't match view" hint so
   * the page doesn't render a green +50% next to a NEGATIVE view badge.
   */
  viewUpsideMismatch?: boolean;
  timeToCatalystDays?: number | null;
  nextCatalystTitle?: string | null;
  onCatalystClick?: () => void;
};

function viewTone(view?: string | null): { color: string; label: string } {
  const v = String(view || "").toUpperCase();
  if (v === "POSITIVE" || v === "BUY")
    return { color: "var(--tone-good, #4ade80)", label: "POSITIVE" };
  if (v === "NEGATIVE" || v === "SELL")
    return { color: "var(--tone-bad, #f87171)", label: "NEGATIVE" };
  return { color: "var(--tone-warn, #fbbf24)", label: "NEUTRAL" };
}

export function ViewPanel(props: ViewPanelProps) {
  const {
    view,
    conviction,
    baseTargetPrice,
    upsidePct,
    viewUpsideMismatch,
    timeToCatalystDays,
    nextCatalystTitle,
    onCatalystClick,
  } = props;

  const tone = viewTone(view);

  const hasUpside = typeof upsidePct === "number" && Number.isFinite(upsidePct);
  const upsideColor = !hasUpside
    ? "var(--muted)"
    : upsidePct! >= 0
    ? "var(--tone-good, #4ade80)"
    : "var(--tone-bad, #f87171)";

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 14,
        padding: "14px 16px",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
        minHeight: 200,
      }}
    >
      {/* View badge + gauge */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 10,
        }}
      >
        <div
          style={{
            display: "inline-flex",
            padding: "5px 14px",
            borderRadius: 18,
            background: `${tone.color}20`,
            border: `1px solid ${tone.color}50`,
            color: tone.color,
            fontSize: "0.78rem",
            fontWeight: 800,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
          }}
        >
          {tone.label}
        </div>
        <ViewGauge view={view} conviction={conviction} size={108} />
      </div>

      <Divider />

      {/* Base target + upside */}
      <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
        <div
          style={{
            fontSize: "0.58rem",
            fontWeight: 700,
            color: "var(--muted)",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
          }}
        >
          Dawo target
        </div>
        <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
          <span
            style={{
              fontSize: "1.35rem",
              fontWeight: 700,
              color: "var(--text)",
              lineHeight: 1.1,
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {typeof baseTargetPrice === "number"
              ? `$${baseTargetPrice.toFixed(2)}`
              : "—"}
          </span>
          {hasUpside && (
            <span
              style={{
                fontSize: "0.88rem",
                fontWeight: 700,
                color: upsideColor,
                fontVariantNumeric: "tabular-nums",
              }}
            >
              {upsidePct! >= 0 ? "+" : ""}
              {upsidePct!.toFixed(1)}% {upsidePct! >= 0 ? "upside" : "downside"}
            </span>
          )}
        </div>
        {typeof baseTargetPrice !== "number" && !viewUpsideMismatch && (
          <div style={{ fontSize: "0.7rem", color: "var(--muted)" }}>
            Dawo has not published a price target
          </div>
        )}
        {viewUpsideMismatch && (
          <div
            style={{
              fontSize: "0.68rem",
              color: "var(--tone-warn, #fbbf24)",
              marginTop: 2,
              lineHeight: 1.35,
            }}
            title="The view and the price target disagree on direction. Hiding the upside% until the model reconciles."
          >
            Target does not match view — under review
          </div>
        )}
      </div>

      <Divider />

      {/* Next catalyst */}
      <button
        type="button"
        onClick={onCatalystClick}
        disabled={!onCatalystClick}
        style={{
          background: "transparent",
          border: "none",
          padding: 0,
          textAlign: "left",
          cursor: onCatalystClick ? "pointer" : "default",
          color: "inherit",
          fontFamily: "inherit",
          display: "flex",
          flexDirection: "column",
          gap: 3,
        }}
      >
        <div
          style={{
            fontSize: "0.58rem",
            fontWeight: 700,
            color: "var(--muted)",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
          }}
        >
          {typeof timeToCatalystDays === "number"
            ? `Next in ${timeToCatalystDays} day${timeToCatalystDays === 1 ? "" : "s"}`
            : "Next catalyst"}
        </div>
        <div
          style={{
            fontSize: "0.86rem",
            fontWeight: 600,
            color: nextCatalystTitle ? "var(--text)" : "var(--muted)",
            lineHeight: 1.35,
            display: "-webkit-box",
            WebkitLineClamp: 2,
            WebkitBoxOrient: "vertical",
            overflow: "hidden",
          }}
        >
          {nextCatalystTitle ||
            (typeof timeToCatalystDays === "number" ? "Upcoming" : "None scheduled")}
          {onCatalystClick && nextCatalystTitle && (
            <span style={{ color: "var(--accent-text, #1A8FD4)", marginLeft: 4 }}>
              →
            </span>
          )}
        </div>
      </button>
    </div>
  );
}

function Divider() {
  return (
    <div
      aria-hidden="true"
      style={{
        height: 1,
        background: "var(--border, rgba(255,255,255,0.08))",
      }}
    />
  );
}
