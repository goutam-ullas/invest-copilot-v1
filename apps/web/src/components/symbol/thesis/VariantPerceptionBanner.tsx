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
};

export function VariantPerceptionBanner(props: VariantPerceptionBannerProps) {
  const {
    variantPerception,
    upsidePct,
    downsidePct,
    riskRewardRatio,
    timeToCatalystDays,
    scenarioCatalysts,
  } = props;
  if (!variantPerception) return null;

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
        padding: "16px 18px 16px 22px",
        background: "var(--card2, #1a1c20)",
        borderLeft: "3px solid var(--accent, #1A8FD4)",
        borderRadius: 10,
        alignItems: "center",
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
          <div
            style={{
              fontSize: "0.88rem",
              color: "var(--text)",
              lineHeight: 1.5,
            }}
          >
            {variantPerception}
          </div>
          {catalystEntries.length > 0 && (
            <div
              style={{
                display: "flex",
                flexWrap: "wrap",
                gap: 6,
                marginTop: 10,
              }}
            >
              {catalystEntries.map((e) => (
                <ScenarioCatalystChip key={e.scen} scen={e.scen} text={e.text} />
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

function ScenarioCatalystChip({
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
    <span
      title={text}
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        maxWidth: "100%",
        fontSize: "0.7rem",
        padding: "3px 9px 3px 7px",
        borderRadius: 999,
        border: `1px solid color-mix(in srgb, ${color} 35%, transparent)`,
        background: `color-mix(in srgb, ${color} 8%, transparent)`,
        color: "var(--text)",
        lineHeight: 1.3,
      }}
    >
      <span
        style={{
          fontSize: "0.58rem",
          fontWeight: 700,
          color,
          textTransform: "uppercase",
          letterSpacing: "0.06em",
        }}
      >
        {scen}
      </span>
      <span
        style={{
          color: "var(--muted)",
          whiteSpace: "nowrap",
          overflow: "hidden",
          textOverflow: "ellipsis",
          maxWidth: 260,
        }}
      >
        {text}
      </span>
    </span>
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
