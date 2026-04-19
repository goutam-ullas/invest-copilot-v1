"use client";

/**
 * VariantPerceptionBanner — top-of-tab callout that articulates what
 * consensus is missing. Required field on every finalize_report per
 * Phase 5.5a, so this is always present when the LA has run.
 *
 * Accent-left-border + lightbulb icon + inline numeric chips.
 */

import React from "react";

export type VariantPerceptionBannerProps = {
  variantPerception?: string | null;
  upsidePct?: number | null;
  downsidePct?: number | null;
  riskRewardRatio?: number | null;
  timeToCatalystDays?: number | null;
};

export function VariantPerceptionBanner(props: VariantPerceptionBannerProps) {
  const { variantPerception, upsidePct, downsidePct, riskRewardRatio, timeToCatalystDays } = props;
  if (!variantPerception) return null;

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
        <div>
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
        {label}
      </span>
      <span style={{ color, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
        {value}
      </span>
    </div>
  );
}
