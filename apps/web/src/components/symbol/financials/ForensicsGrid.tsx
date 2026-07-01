"use client";

/**
 * ForensicsGrid — Phase H5
 *
 * 4-card glanceable summary of accounting-quality forensic checks:
 *   • Piotroski F-Score (financial strength, 0-9)
 *   • Beneish M-Score (earnings manipulation likelihood)
 *   • Altman Z-Score (bankruptcy distance)
 *   • FCF Quality (cash conversion of reported earnings)
 *
 * Renders only cards for which we have data; missing checks fall through
 * with a muted "—" placeholder so the grid stays balanced. Each card is
 * a quick pass/concern read; deeper interpretation lives in the full
 * forensic deep-dive on the symbol detail card.
 *
 * Source: `forensic` payload from useSymbolData (lazy-loaded via
 * `lazyLoad("forensic")`).
 */

import React from "react";
import { useIsMobile } from "@/lib/useIsMobile";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

export type ForensicsGridProps = {
  forensic: any | null;
};

type CardTone = "good" | "warn" | "bad" | "muted";

function toneColor(tone: CardTone): string {
  switch (tone) {
    case "good":
      return "var(--tone-good, #4ade80)";
    case "warn":
      return "var(--tone-warn, #fbbf24)";
    case "bad":
      return "var(--tone-bad, #f87171)";
    default:
      return "var(--muted, #9ca3af)";
  }
}

function ForensicCard({
  label,
  value,
  status,
  tone,
  hint,
  term,
}: {
  label: string;
  value: string;
  status: string;
  tone: CardTone;
  hint?: string;
  term?: GlossaryTerm;
}) {
  // Phase I6 — V3 import: neutral card background (was tone-tinted) +
  // status tag relocated to the top-right corner. The tone-tinted bg
  // made every card scream — neutral lets the big mono numeric carry
  // the read, and the corner tag delivers the verdict at a glance.
  const color = toneColor(tone);
  return (
    <div
      style={{
        position: "relative",
        padding: "14px 16px",
        background: "var(--bg-inset)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
        display: "flex",
        flexDirection: "column",
        gap: 8,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 10,
        }}
      >
        <div
          style={{
            fontSize: "0.66rem",
            fontWeight: 700,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            color: "var(--muted)",
            display: "flex",
            alignItems: "center",
            gap: 4,
          }}
        >
          <span>{label}</span>
          {term && <Jargon term={term} iconOnly />}
        </div>
        <span
          style={{
            fontSize: "0.56rem",
            fontWeight: 800,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            color,
            padding: "2px 7px",
            borderRadius: 4,
            background: `${color}1a`,
            border: `1px solid ${color}40`,
            whiteSpace: "nowrap",
          }}
        >
          {status}
        </span>
      </div>
      <div
        className="rd-num"
        style={{
          fontSize: "1.75rem",
          fontWeight: 700,
          color,
          fontFamily: "var(--mono, ui-monospace, monospace)",
          lineHeight: 1,
        }}
      >
        {value}
      </div>
      {hint && (
        <div
          style={{
            fontSize: "0.7rem",
            color: "var(--muted)",
            lineHeight: 1.45,
          }}
        >
          {hint}
        </div>
      )}
    </div>
  );
}

export function ForensicsGrid({ forensic }: ForensicsGridProps) {
  const isMobile = useIsMobile();
  if (!forensic) {
    return (
      <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "12px 0" }}>
        Loading forensic checks…
      </div>
    );
  }

  // Piotroski F-Score (0-9). 7+ strong, 4-6 moderate, <4 weak.
  const pf: number | null =
    typeof forensic.piotroski_f === "number" ? forensic.piotroski_f : null;
  const piotroski =
    pf == null
      ? { value: "—", status: "no data", tone: "muted" as CardTone }
      : pf >= 7
      ? { value: `${pf}/9`, status: "Strong", tone: "good" as CardTone }
      : pf >= 4
      ? { value: `${pf}/9`, status: "Moderate", tone: "warn" as CardTone }
      : { value: `${pf}/9`, status: "Weak", tone: "bad" as CardTone };

  // Beneish M-Score: > -2.22 flags higher risk of earnings manipulation.
  const bm: number | null =
    typeof forensic.beneish_m === "number" ? forensic.beneish_m : null;
  const bf: boolean | null =
    typeof forensic.beneish_flag === "boolean" ? forensic.beneish_flag : null;
  const bBand = typeof forensic.beneish_band === "string" ? forensic.beneish_band : null;
  const bCoverage =
    forensic.beneish_coverage && typeof forensic.beneish_coverage === "object"
      ? forensic.beneish_coverage
      : null;
  const bComplete =
    bCoverage && "complete" in bCoverage
      ? Boolean((bCoverage as Record<string, unknown>).complete)
      : true;
  const beneish =
    bm == null
      ? { value: "—", status: "no data", tone: "muted" as CardTone }
      : bBand === "watch" || (bBand && bBand.startsWith("clipped"))
      ? { value: bm.toFixed(2), status: "Watch", tone: "warn" as CardTone }
      : !bComplete || (bBand && bBand.startsWith("partial"))
      ? {
          value: bm.toFixed(2),
          status: bBand === "partial_clean" ? "Partial" : "Partial watch",
          tone: "warn" as CardTone,
        }
      : bf
      ? { value: bm.toFixed(2), status: "Flag", tone: "bad" as CardTone }
      : { value: bm.toFixed(2), status: "Clean", tone: "good" as CardTone };

  // Altman Z-Score: > 2.99 safe, 1.81-2.99 grey zone, < 1.81 distress.
  const az: number | null =
    typeof forensic.altman_z === "number"
      ? forensic.altman_z
      : typeof forensic.altman === "number"
      ? forensic.altman
      : null;
  const altman =
    az == null
      ? { value: "—", status: "no data", tone: "muted" as CardTone }
      : az >= 2.99
      ? { value: az.toFixed(2), status: "Safe", tone: "good" as CardTone }
      : az >= 1.81
      ? { value: az.toFixed(2), status: "Grey zone", tone: "warn" as CardTone }
      : { value: az.toFixed(2), status: "Distress", tone: "bad" as CardTone };

  // FCF Quality: ratio of FCF to net income / operating income.
  // Looks up several aliased column names in priority order. The
  // canonical column today is `fcf_conversion` (forensic_signals,
  // populated by migration 0060 as FCF / operating_income). The
  // older `fcf_quality` / `fcf_to_ni` names were never persisted
  // but kept in the fallback chain in case downstream code injects
  // them. Threshold for "healthy" is the same regardless of which
  // denominator is used.
  const fcfq: number | null =
    typeof forensic.fcf_quality === "number"
      ? forensic.fcf_quality
      : typeof forensic.fcf_to_ni === "number"
      ? forensic.fcf_to_ni
      : typeof forensic.fcf_conversion === "number"
      ? forensic.fcf_conversion
      : typeof forensic.cash_conversion_ratio === "number"
      ? forensic.cash_conversion_ratio
      : null;
  const fcfQuality =
    fcfq == null
      ? { value: "—", status: "no data", tone: "muted" as CardTone }
      : fcfq >= 0.8
      ? { value: fcfq.toFixed(2), status: "Healthy", tone: "good" as CardTone }
      : fcfq >= 0.5
      ? { value: fcfq.toFixed(2), status: "Moderate", tone: "warn" as CardTone }
      : { value: fcfq.toFixed(2), status: "Weak", tone: "bad" as CardTone };

  return (
    <div>
      <div
        style={{
          fontSize: "0.66rem",
          fontWeight: 700,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--muted)",
          marginBottom: 10,
        }}
      >
        Forensic checks · accounting quality at a glance
      </div>
      <div
        style={{
          display: "grid",
          // 2x2 on mobile (was auto-fit, which could collapse to 1 col
          // on the narrowest phones). 4 columns on desktop.
          gridTemplateColumns: isMobile
            ? "repeat(2, 1fr)"
            : "repeat(auto-fit, minmax(180px, 1fr))",
          gap: isMobile ? 8 : 12,
        }}
      >
        <ForensicCard
          label="Piotroski F"
          value={piotroski.value}
          status={piotroski.status}
          tone={piotroski.tone}
          term="piotroski_f"
        />
        <ForensicCard
          label="Beneish M"
          value={beneish.value}
          status={beneish.status}
          tone={beneish.tone}
          term="beneish_m"
        />
        <ForensicCard
          label="Altman Z"
          value={altman.value}
          status={altman.status}
          tone={altman.tone}
          term="altman_z"
        />
        <ForensicCard
          label="FCF Quality"
          value={fcfQuality.value}
          status={fcfQuality.status}
          tone={fcfQuality.tone}
          term="cash_conversion"
        />
      </div>
    </div>
  );
}
