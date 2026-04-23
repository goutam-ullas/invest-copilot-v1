"use client";

/**
 * HitRateTile — Phase 7.37 — single per-bucket stat card.
 *
 * Renders the headline metrics for one directional view (POSITIVE /
 * NEUTRAL / NEGATIVE) on the /track-record page:
 *   - Sample size (count + evaluated)
 *   - Hit rate (% directionally correct)
 *   - Median return + median S&P benchmark
 *   - Beat-S&P rate
 *
 * Honest-by-construction: every metric is null-safe; missing data
 * shows "—" rather than "0%" which would imply a real reading.
 */

import React from "react";

export type Bucket = {
  count: number;
  evaluated: number;
  hit_rate: number | null;
  median_return: number | null;
  median_sp_return: number | null;
  beat_sp_rate: number | null;
  reached_target_rate?: number | null;
};

export type HitRateTileProps = {
  view: "POSITIVE" | "NEUTRAL" | "NEGATIVE";
  bucket: Bucket | null | undefined;
};

function viewTone(view: HitRateTileProps["view"]): { color: string; label: string; subhead: string } {
  if (view === "POSITIVE") return {
    color: "var(--tone-good, #4ade80)",
    label: "POSITIVE views",
    subhead: "Calls that the stock would gain ≥ 5% over the horizon",
  };
  if (view === "NEGATIVE") return {
    color: "var(--tone-bad, #f87171)",
    label: "NEGATIVE views",
    subhead: "Calls that the stock would fall ≥ 5% over the horizon",
  };
  return {
    color: "var(--tone-warn, #fbbf24)",
    label: "NEUTRAL views",
    subhead: "Calls that the stock would stay range-bound (±10%)",
  };
}

function pct(v: number | null | undefined, decimals = 0): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  return `${(v * 100).toFixed(decimals)}%`;
}

function pctSigned(v: number | null | undefined, decimals = 1): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "—";
  const sign = v >= 0 ? "+" : "";
  return `${sign}${(v * 100).toFixed(decimals)}%`;
}

export function HitRateTile({ view, bucket }: HitRateTileProps) {
  const tone = viewTone(view);
  const empty = !bucket || (bucket.count ?? 0) === 0;

  return (
    <div
      style={{
        padding: "20px 22px",
        borderRadius: 12,
        background: "var(--card, #15171a)",
        border: `1px solid ${tone.color}40`,
        display: "flex",
        flexDirection: "column",
        gap: 16,
      }}
    >
      <div>
        <div
          style={{
            display: "inline-flex",
            padding: "4px 10px",
            borderRadius: 6,
            background: `${tone.color}18`,
            border: `1px solid ${tone.color}50`,
            color: tone.color,
            fontSize: "0.72rem",
            fontWeight: 800,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
          }}
        >
          {tone.label}
        </div>
        <div style={{ marginTop: 6, fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
          {tone.subhead}
        </div>
      </div>

      {empty ? (
        <div style={{ fontSize: "0.85rem", color: "var(--muted)", fontStyle: "italic" }}>
          No evaluated views yet for this bucket.
        </div>
      ) : (
        <>
          <div>
            <div style={{ fontSize: "0.6rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", fontWeight: 700, marginBottom: 4 }}>
              Hit rate
            </div>
            <div style={{ fontSize: "2.2rem", fontWeight: 800, color: "var(--text)", lineHeight: 1, fontVariantNumeric: "tabular-nums" }}>
              {pct(bucket!.hit_rate)}
            </div>
            <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 2 }}>
              {bucket!.evaluated} of {bucket!.count} views evaluated
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <Mini
              label="Median return"
              value={pctSigned(bucket!.median_return)}
              tone={
                bucket!.median_return == null ? "muted"
                : bucket!.median_return >= 0 ? "good"
                : "bad"
              }
            />
            <Mini
              label="vs S&P 500"
              value={pctSigned(bucket!.median_sp_return)}
              tone="muted"
            />
            <Mini
              label="Beat S&P"
              value={pct(bucket!.beat_sp_rate)}
              tone={
                bucket!.beat_sp_rate == null ? "muted"
                : bucket!.beat_sp_rate >= 0.5 ? "good"
                : "muted"
              }
            />
            {bucket!.reached_target_rate != null && (
              <Mini
                label="Reached target"
                value={pct(bucket!.reached_target_rate)}
                tone="muted"
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}

function Mini({ label, value, tone }: { label: string; value: string; tone: "good" | "bad" | "muted" }) {
  const color = tone === "good" ? "var(--tone-good, #4ade80)"
    : tone === "bad" ? "var(--tone-bad, #f87171)"
    : "var(--text)";
  return (
    <div>
      <div style={{ fontSize: "0.58rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", fontWeight: 700, marginBottom: 2 }}>
        {label}
      </div>
      <div style={{ fontSize: "1rem", fontWeight: 700, color, fontVariantNumeric: "tabular-nums" }}>
        {value}
      </div>
    </div>
  );
}
