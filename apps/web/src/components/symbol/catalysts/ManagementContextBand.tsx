"use client";

/**
 * ManagementContextBand — Phase N2.
 *
 * Synthesizes credibility + trajectory into a single LA-style narrative
 * band at the top of the Catalysts tab. Replaces the previous pattern
 * where Credibility (beat/met/miss tally) and Trajectory (raise/maintain/
 * cut sequence) were rendered as two independent panels — readers had
 * to mentally combine them to draw a "treat upcoming guidance with X
 * confidence" conclusion. This band does the synthesis explicitly.
 *
 * Tone-coded background:
 *   green  — credibility HIGH × trajectory durable_raise
 *   amber  — mixed signals
 *   red    — credibility LOW × durable_cut
 *
 * When either source is sparse (INSUFFICIENT band), render a single
 * muted "limited multi-quarter coverage" line rather than empty shells.
 */

import React from "react";
import type { GuidanceTrackRecord, GuidanceTrajectory } from "@/lib/symbolTypes";

export type ManagementContextBandProps = {
  record?: GuidanceTrackRecord | null;
  trajectory?: GuidanceTrajectory | null;
};

const BAND_COLOR_BY_TONE = {
  good: { fg: "var(--tone-good, #4ade80)", bg: "rgba(74,222,128,0.07)", border: "rgba(74,222,128,0.25)" },
  warn: { fg: "var(--tone-warn, #fbbf24)", bg: "rgba(251,191,36,0.07)", border: "rgba(251,191,36,0.25)" },
  bad: { fg: "var(--tone-bad, #f87171)", bg: "rgba(248,113,113,0.07)", border: "rgba(248,113,113,0.25)" },
  muted: { fg: "var(--muted, #9ca3af)", bg: "rgba(255,255,255,0.03)", border: "rgba(255,255,255,0.08)" },
} as const;

type Tone = keyof typeof BAND_COLOR_BY_TONE;

function deriveTone(
  band: string | undefined | null,
  pattern: string | undefined | null,
): Tone {
  const b = String(band || "").toUpperCase();
  const p = String(pattern || "").toLowerCase();
  if (b === "INSUFFICIENT" || p === "insufficient") return "muted";
  if (b === "HIGH" && (p === "durable_raise" || p === "mixed_raise" || p === "raised"))
    return "good";
  if (b === "LOW" && (p === "durable_cut" || p === "mixed_cut" || p === "lowered"))
    return "bad";
  if (b === "HIGH" && (p === "mixed" || p === "maintained")) return "good";
  if (b === "LOW") return "bad";
  return "warn";
}

function patternLabel(pattern: string | undefined | null): string {
  const p = String(pattern || "").toLowerCase();
  if (p === "durable_raise") return "durable raise";
  if (p === "durable_cut") return "durable cut";
  if (p === "mixed") return "mixed";
  if (p === "insufficient") return "insufficient history";
  if (p === "raised") return "raised";
  if (p === "lowered") return "lowered";
  if (p === "maintained") return "maintained";
  return p || "—";
}

function buildImplication(
  band: string | undefined | null,
  pattern: string | undefined | null,
): string | null {
  const b = String(band || "").toUpperCase();
  const p = String(pattern || "").toLowerCase();
  if (b === "INSUFFICIENT" || p === "insufficient") return null;
  if (b === "HIGH" && p === "durable_raise") {
    return "Treat upcoming guidance as elevated-confidence; guide-raise streak is more directional than the absolute beat count.";
  }
  if (b === "HIGH" && p === "durable_cut") {
    return "High beat reliability but a durable-cut trajectory — management is meeting their own lowered bar. Watch for the outright miss.";
  }
  if (b === "HIGH") {
    return "High historical credibility; trust upcoming guidance as a near-baseline.";
  }
  if (b === "LOW" && p === "durable_raise") {
    return "Trajectory raises mask a low beat rate — guidance has been raised then missed. Discount the next raise.";
  }
  if (b === "LOW" && p === "durable_cut") {
    return "Both credibility AND trajectory are negative. Treat any guidance as a ceiling, not a floor.";
  }
  if (b === "LOW") {
    return "Low historical credibility; discount the next guide vs analyst consensus.";
  }
  // MEDIUM / mixed
  return "Mixed signals — stay neutral on the next guide; prioritize the actual report numbers over commentary.";
}

export function ManagementContextBand({
  record,
  trajectory,
}: ManagementContextBandProps) {
  const band = record?.guidance_credibility_band;
  const pattern = trajectory?.pattern;
  const tone = deriveTone(band, pattern);
  const palette = BAND_COLOR_BY_TONE[tone];

  // Sparse-data branch — limited multi-quarter coverage. Single muted line.
  const sparse =
    !record ||
    band === "INSUFFICIENT" ||
    (!trajectory && !record);

  if (sparse) {
    return (
      <div
        style={{
          padding: "12px 14px",
          background: BAND_COLOR_BY_TONE.muted.bg,
          border: `1px solid ${BAND_COLOR_BY_TONE.muted.border}`,
          borderRadius: 10,
          fontSize: "0.78rem",
          color: "var(--muted)",
          fontStyle: "italic",
          lineHeight: 1.5,
        }}
      >
        Management context — limited multi-quarter coverage for this symbol.
        Credibility + trajectory bands populate after the Lead Analyst has
        2+ quarters of guidance history to evaluate.
      </div>
    );
  }

  const nBeat = record?.n_beat ?? 0;
  const nMet = record?.n_met ?? 0;
  const nMiss = record?.n_miss ?? 0;
  const quarters = record?.quarters_evaluated ?? nBeat + nMet + nMiss;
  const consecRaises = trajectory?.consecutive_raises ?? 0;
  const consecCuts = trajectory?.consecutive_cuts ?? 0;
  const directions = Array.isArray(trajectory?.directions) ? trajectory!.directions : [];
  const nRaised = directions.filter((d) => d === "raised").length;
  const nMaintained = directions.filter((d) => d === "maintained").length;
  const nLowered = directions.filter((d) => d === "lowered").length;
  const implication = buildImplication(band, pattern);

  return (
    <div
      style={{
        padding: "14px 16px",
        background: palette.bg,
        border: `1px solid ${palette.border}`,
        borderLeft: `3px solid ${palette.fg}`,
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 10,
      }}
    >
      <div
        style={{
          fontSize: "0.6rem",
          fontWeight: 800,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: palette.fg,
        }}
      >
        Management context
      </div>

      <ContextRow
        label="Credibility"
        accent={palette.fg}
        value={
          <>
            <strong style={{ color: palette.fg }}>{band ?? "—"}</strong>
            <span style={{ color: "var(--muted)" }}>
              {" "}
              ({quarters} quarter{quarters === 1 ? "" : "s"}: {nBeat} beat
              {nBeat === 1 ? "" : "s"} / {nMet} met / {nMiss} miss
              {nMiss === 1 ? "" : "es"})
            </span>
          </>
        }
      />

      {trajectory && pattern && (
        <ContextRow
          label="Trajectory"
          accent={palette.fg}
          value={
            <>
              <strong style={{ color: palette.fg, textTransform: "uppercase" }}>
                {patternLabel(pattern)}
              </strong>
              <span style={{ color: "var(--muted)" }}>
                {" "}
                ({nRaised} raise{nRaised === 1 ? "" : "s"}, {nMaintained} maintained,{" "}
                {nLowered} cut{nLowered === 1 ? "" : "s"} over latest{" "}
                {trajectory.n_quarters ?? directions.length})
                {consecRaises >= 2 ? ` · ${consecRaises} consecutive raises` : ""}
                {consecCuts >= 2 ? ` · ${consecCuts} consecutive cuts` : ""}
              </span>
            </>
          }
        />
      )}

      {implication && (
        <ContextRow
          label="Implication"
          accent={palette.fg}
          value={
            <span style={{ color: "var(--text)", lineHeight: 1.5 }}>{implication}</span>
          }
        />
      )}

      {record?.recent_streak && (
        <div
          style={{
            fontSize: "0.7rem",
            color: "var(--muted)",
            fontStyle: "italic",
            paddingTop: 6,
            borderTop: "1px dashed var(--border, rgba(255,255,255,0.06))",
          }}
        >
          Recent streak: {record.recent_streak}
        </div>
      )}
    </div>
  );
}

function ContextRow({
  label,
  value,
  accent,
}: {
  label: string;
  value: React.ReactNode;
  accent: string;
}) {
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "100px 1fr",
        gap: 10,
        alignItems: "baseline",
        fontSize: "0.78rem",
        lineHeight: 1.45,
      }}
    >
      <div
        style={{
          fontSize: "0.62rem",
          fontWeight: 700,
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}
      >
        {label}
      </div>
      <div style={{ color: "var(--text)" }}>{value}</div>
    </div>
  );
}
