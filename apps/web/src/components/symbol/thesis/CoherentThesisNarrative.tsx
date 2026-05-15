"use client";

/**
 * CoherentThesisNarrative — single flowing thesis section that absorbs
 * the three previously-parallel panels:
 *
 *   • VariantPerceptionBanner ("what consensus is missing")
 *   • WhyNowCallout
 *   • thesis-prose ResearchSection
 *
 * Phase Q2 (May 2026) redesign — those three panels used to compete for
 * visual weight (all tinted, all left-bordered, all roughly the same
 * size), so the reader couldn't tell which was the lede. Now they read
 * as one continuous narrative inside a single `ResearchSection`:
 *
 *   ┌────────────────────────────────────────────────┐
 *   │ OUR THESIS                                     │
 *   │                                                │
 *   │ │ Where we differ from consensus: the          │  ← variant lede
 *   │ │ market is pricing X but the data shows Y …   │    (italic, 3px
 *   │                                                │     accent bar)
 *   │ Why now — the [N-day] catalyst window…         │  ← why-now graf
 *   │                                                │    (inline header)
 *   │ POSITIVE — at current price our scenario       │  ← body
 *   │ triad screens as POSITIVE [^1]. The DCF        │    (CitedProse)
 *   │ blends 5y revenue CAGR of 14%[^2] with…        │
 *   │                                                │
 *   │ Cited evidence                                 │  ← consolidated
 *   │ [1] consensus_estimate · …                     │    bibliography
 *   │ [2] xbrl · …                                   │
 *   └────────────────────────────────────────────────┘
 *
 * Citations are pooled — the bibliography is rendered only on the body
 * (which scans the variant + why-now `[^N]` markers via extraCitedIds).
 *
 * Graceful degradation: any of (variant / why_now / body) being empty
 * just omits that paragraph; if all three are empty, returns null and
 * the parent should suppress the section header.
 */

import React from "react";
import { CitedProse, type Citation } from "./CitedProse";
import { ResearchSection } from "@/components/research/ResearchSection";

export type CoherentThesisNarrativeProps = {
  variantPerception?: string | null;
  whyNow?: string | null;
  /** Body thesis prose (post-rebase). */
  thesis?: string | null;
  citations?: Citation[] | null;
  symbol: string;
  /** Days until next catalyst (drives the "Why now — Nd" inline header). */
  timeToCatalystDays?: number | null;
};

const MARKER_RE = /\[\^(\d+(?:\s*,\s*\^?\d+)*)\]/g;

/** Pre-scan a prose string for [^N] markers so the body bibliography
 *  covers the full set even when N appears only in the lede / why-now. */
function scanCitedIds(prose: string | null | undefined): number[] {
  if (!prose) return [];
  const out: number[] = [];
  let m: RegExpExecArray | null;
  while ((m = MARKER_RE.exec(prose)) !== null) {
    m[1]
      .split(",")
      .map((s) => s.trim().replace(/^\^/, ""))
      .map((s) => parseInt(s, 10))
      .filter((n) => Number.isInteger(n) && n > 0)
      .forEach((n) => out.push(n));
  }
  return out;
}

export function CoherentThesisNarrative(props: CoherentThesisNarrativeProps) {
  const variant = typeof props.variantPerception === "string" ? props.variantPerception.trim() : "";
  const whyNow = typeof props.whyNow === "string" ? props.whyNow.trim() : "";
  const body = typeof props.thesis === "string" ? props.thesis.trim() : "";
  const citations = Array.isArray(props.citations) ? props.citations : [];

  if (!variant && !whyNow && !body) return null;

  const extraIds = [
    ...scanCitedIds(variant),
    ...scanCitedIds(whyNow),
  ];

  const days =
    typeof props.timeToCatalystDays === "number" &&
    Number.isFinite(props.timeToCatalystDays) &&
    props.timeToCatalystDays >= 0
      ? props.timeToCatalystDays
      : null;

  return (
    <ResearchSection id="thesis-narrative" title="Our thesis">
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {variant && (
          <VariantLede
            text={variant}
            citations={citations}
            symbol={props.symbol}
          />
        )}

        {whyNow && (
          <WhyNowParagraph
            text={whyNow}
            citations={citations}
            symbol={props.symbol}
            days={days}
          />
        )}

        {body && (
          <CitedProse
            prose={body}
            citations={citations}
            symbol={props.symbol}
            highlightNumbers
            extraCitedIds={extraIds}
            excludeKinds={["internal scenario", "scenario_"]}
            groupBibliographyByKind
            bibliographyHeading="Cited evidence"
          />
        )}

        {/* If body is missing but we have variant/why-now with citations,
            render an orphan bibliography under the lede so cited markers
            still resolve. Rare edge — typically body is always present. */}
        {!body && (variant || whyNow) && citations.length > 0 && (
          <CitedProse
            prose=""
            citations={citations}
            symbol={props.symbol}
            extraCitedIds={extraIds}
            bibliographyHeading="Cited evidence"
          />
        )}
      </div>
    </ResearchSection>
  );
}

// ---------------------------------------------------------------------------
// VariantLede — italic lede with subtle accent left bar. Inline header is
// part of the paragraph so it reads as natural prose, NOT a banner.
// ---------------------------------------------------------------------------

function VariantLede({
  text,
  citations,
  symbol,
}: {
  text: string;
  citations: Citation[];
  symbol: string;
}) {
  const hasMarkers = /\[\^\d/.test(text);
  return (
    <div
      style={{
        paddingLeft: 14,
        borderLeft: "3px solid var(--accent, #1A8FD4)",
        display: "flex",
        flexDirection: "column",
        gap: 4,
      }}
    >
      <div
        style={{
          fontSize: "0.6rem",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          color: "var(--accent, #1A8FD4)",
          fontWeight: 700,
        }}
      >
        Where we differ from consensus
      </div>
      <div
        style={{
          fontSize: "0.92rem",
          color: "var(--text)",
          lineHeight: 1.55,
          fontStyle: "italic",
        }}
      >
        {hasMarkers && citations.length > 0 ? (
          <CitedProse
            prose={text}
            citations={citations}
            symbol={symbol}
            hideBibliography
            // 2026-05-15 — match the body's excludeKinds so markers in
            // the variant lede don't point to bibliography entries the
            // body has filtered out. Without this, clicking such a
            // marker would silently fail (URL changes, nothing scrolls).
            excludeKinds={["internal scenario", "scenario_"]}
          />
        ) : (
          text
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// WhyNowParagraph — flowing paragraph with an inline "Why now" lead-in.
// No tinted banner; the text reads as the second beat of the same
// narrative.
// ---------------------------------------------------------------------------

function WhyNowParagraph({
  text,
  citations,
  symbol,
  days,
}: {
  text: string;
  citations: Citation[];
  symbol: string;
  days: number | null;
}) {
  // Render as a small kicker (block-level "WHY NOW · 32d" label) above
  // the prose. CitedProse is block-level so an inline lead-in wouldn't
  // flow with it; a small kicker reads as a section-within-section
  // beat without becoming a banner.
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <div
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
          fontSize: "0.6rem",
          fontWeight: 800,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--tone-warn, #fbbf24)",
        }}
      >
        <span aria-hidden>⚡</span>
        Why now
        {days != null && (
          <span
            style={{
              fontFamily: "var(--mono, ui-monospace, monospace)",
              fontVariantNumeric: "tabular-nums",
              padding: "1px 6px",
              borderRadius: 4,
              background: "rgba(251, 191, 36, 0.12)",
              border: "1px solid rgba(251, 191, 36, 0.3)",
            }}
          >
            {days} {days === 1 ? "day" : "days"}
          </span>
        )}
      </div>
      <CitedProse
        prose={text}
        citations={citations}
        symbol={symbol}
        hideBibliography
        // 2026-05-15 — same exclusion as variant lede + body so all
        // three render the same marker set and no orphan anchors exist.
        excludeKinds={["internal scenario", "scenario_"]}
      />
    </div>
  );
}
