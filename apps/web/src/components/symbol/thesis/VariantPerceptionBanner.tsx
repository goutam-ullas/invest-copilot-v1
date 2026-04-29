"use client";

/**
 * VariantPerceptionBanner — top-of-tab callout that articulates what
 * consensus is missing. Required field on every finalize_report per
 * Phase 5.5a, so this is always present when the LA has run.
 *
 * Accent-left-border + lightbulb icon + inline numeric chips.
 */

import React from "react";
import { JargonTerm } from "../shared/JargonTerm";
import { CitedProse, type Citation } from "./CitedProse";

export type VariantPerceptionBannerProps = {
  variantPerception?: string | null;
  upsidePct?: number | null;
  downsidePct?: number | null;
  riskRewardRatio?: number | null;
  timeToCatalystDays?: number | null;
  /**
   * Phase 7.7d — named catalysts per scenario from
   * `per_scenario_assumptions.{bear,base,bull}.catalyst`. Rendered as
   * compact color-coded chips below the prose so the reader can trace
   * the phrases referenced in `variant_perception` back to a concrete
   * scenario event. Optional; pre-Phase-7.5 rows pass null/empty.
   */
  scenarioCatalysts?: {
    bear?: string | null;
    base?: string | null;
    bull?: string | null;
  } | null;
  /** Phase 7.26/D5 — inline citations referenced by [^N] markers in
   *  variant_perception prose. Shares the same pool as the thesis. */
  citations?: Citation[] | null;
  /** Phase 7.26/D5 — symbol for anchor-hash scoping. Optional; if
   *  absent CitedProse still renders but anchor links target "cite-N-". */
  symbol?: string;
};

export function VariantPerceptionBanner(props: VariantPerceptionBannerProps) {
  const {
    variantPerception,
    upsidePct,
    downsidePct,
    riskRewardRatio,
    timeToCatalystDays,
    scenarioCatalysts,
    citations,
    symbol,
  } = props;
  if (!variantPerception) return null;
  const hasMarkers = /\[\^\d/.test(variantPerception);

  const catalystEntries = (["bull", "base", "bear"] as const)
    .map((k) => ({ scen: k, text: scenarioCatalysts?.[k] ?? null }))
    .filter((e): e is { scen: "bull" | "base" | "bear"; text: string } => {
      return typeof e.text === "string" && e.text.trim().length > 0;
    });

  const chips: { label: string; value: string; tone?: "good" | "bad" | "warn" }[] = [];
  if (typeof upsidePct === "number") {
    chips.push({
      label: "Upside",
      value: `${upsidePct >= 0 ? "+" : ""}${upsidePct.toFixed(1)}%`,
      tone: upsidePct >= 0 ? "good" : "bad",
    });
  }
  if (typeof downsidePct === "number") {
    chips.push({
      label: "Downside",
      value: `-${Math.abs(downsidePct).toFixed(1)}%`,
      tone: "bad",
    });
  }
  if (typeof riskRewardRatio === "number") {
    chips.push({
      label: "R / R",
      value: `${riskRewardRatio.toFixed(1)} : 1`,
      tone: riskRewardRatio >= 2 ? "good" : riskRewardRatio >= 1 ? "warn" : "bad",
    });
  }
  if (typeof timeToCatalystDays === "number") {
    chips.push({
      label: "Next catalyst",
      value: `${timeToCatalystDays}d`,
    });
  }

  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "1fr auto",
        gap: 20,
        padding: "18px 20px 18px 22px",
        // Phase H3 — V3 import: stronger visual weight via accent-tinted
        // gradient (was plain card2). Variant perception is the
        // differentiation thesis; it should land harder.
        background:
          "linear-gradient(180deg, rgba(26,143,212,0.07) 0%, rgba(26,143,212,0.02) 100%), var(--card2, #1a1c20)",
        borderLeft: "4px solid var(--accent, #1A8FD4)",
        borderRadius: 10,
        alignItems: "center",
        boxShadow: "0 1px 0 rgba(26,143,212,0.06)",
      }}
    >
      <div style={{ display: "flex", gap: 12, alignItems: "flex-start" }}>
        <span
          style={{
            fontSize: "1.1rem",
            lineHeight: 1,
            marginTop: 2,
          }}
          aria-hidden
        >
          💡
        </span>
        <div style={{ minWidth: 0 }}>
          <div
            style={{
              fontSize: "0.58rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--muted)",
              marginBottom: 4,
              fontWeight: 700,
            }}
          >
            What consensus is missing
          </div>
          {hasMarkers && Array.isArray(citations) && citations.length > 0 ? (
            <CitedProse
              prose={variantPerception}
              citations={citations}
              symbol={symbol || ""}
              bibliographyHeading="Variant perception sources"
            />
          ) : (
            <div
              style={{
                fontSize: "0.88rem",
                color: "var(--text)",
                lineHeight: 1.5,
              }}
            >
              {variantPerception}
            </div>
          )}
          {catalystEntries.length > 0 && (
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 6,
                marginTop: 10,
              }}
            >
              {catalystEntries.map((e) => (
                <ScenarioCatalystRow key={e.scen} scen={e.scen} text={e.text} />
              ))}
            </div>
          )}
        </div>
      </div>
      {chips.length > 0 && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 6,
            minWidth: 120,
          }}
        >
          {chips.map((c) => (
            <Chip key={c.label} {...c} />
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * Phase 7.7h — scenario catalyst row re-architected from a pill to a
 * full-width left-bordered block. The pill form truncated long
 * catalyst prose at ~260px — fine for "Earnings beat" but useless for
 * "Mobility gross bookings grow 15-17% with Delivery at 18%+;
 * advertising scales to $2B+ run-rate" which was the actual shape of
 * the data on UBER. Wraps to as many lines as the catalyst needs.
 */
function ScenarioCatalystRow({
  scen,
  text,
}: {
  scen: "bull" | "base" | "bear";
  text: string;
}) {
  const color =
    scen === "bull"
      ? "var(--tone-good, #4ade80)"
      : scen === "bear"
      ? "var(--tone-bad, #f87171)"
      : "var(--tone-warn, #fbbf24)";
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "auto 1fr",
        gap: 10,
        padding: "6px 10px 6px 8px",
        borderLeft: `3px solid ${color}`,
        background: `color-mix(in srgb, ${color} 6%, transparent)`,
        borderRadius: "0 6px 6px 0",
      }}
    >
      <span
        style={{
          fontSize: "0.58rem",
          fontWeight: 700,
          color,
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          paddingTop: 3,
          whiteSpace: "nowrap",
          flexShrink: 0,
        }}
      >
        {scen}
      </span>
      <span
        style={{
          fontSize: "0.76rem",
          color: "var(--text)",
          lineHeight: 1.45,
          wordBreak: "break-word",
        }}
      >
        {text}
      </span>
    </div>
  );
}

function Chip({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "good" | "bad" | "warn";
}) {
  const color =
    tone === "good"
      ? "var(--tone-good, #4ade80)"
      : tone === "bad"
      ? "var(--tone-bad, #f87171)"
      : tone === "warn"
      ? "var(--tone-warn, #fbbf24)"
      : "var(--text)";
  // Inline glossary for the two chip labels that need it.
  const termForLabel: Record<string, string> = {
    "R / R": "R / R",
  };
  const glossKey = termForLabel[label];

  return (
    <div
      style={{
        display: "flex",
        justifyContent: "space-between",
        gap: 8,
        fontSize: "0.74rem",
      }}
    >
      <span style={{ color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
        {glossKey ? <JargonTerm term={glossKey}>{label}</JargonTerm> : label}
      </span>
      <span style={{ color, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
        {value}
      </span>
    </div>
  );
}
