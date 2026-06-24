"use client";

/**
 * CoherentThesisNarrative — single flowing thesis section.
 *
 *   • WhyNowCallout (inline "Why now" kicker)
 *   • thesis-prose ResearchSection (CitedProse body)
 *
 * The variant perception ("what consensus is missing") used to lead this
 * section too, but it's the hero's job now (AnalystVoiceLede: "What I think
 * consensus is missing") — rendering it here as well ("Where we differ from
 * consensus") was a duplicate, so it was removed (2026-06-23). The thesis now
 * opens on Why-now + the prose:
 *
 *   ┌────────────────────────────────────────────────┐
 *   │ OUR THESIS                                     │
 *   │ Why now — the [N-day] catalyst window…         │  ← why-now graf
 *   │ POSITIVE — at current price our scenario       │  ← body
 *   │ triad screens as POSITIVE [^1]. The DCF        │    (CitedProse)
 *   │ blends 5y revenue CAGR of 14%[^2] with…        │
 *   └────────────────────────────────────────────────┘
 *
 * Citations are pooled — the body scans the why-now `[^N]` markers via
 * extraCitedIds. Graceful degradation: why_now / body being empty omits that
 * paragraph; if both are empty, returns null and the parent suppresses the
 * section header.
 */

import React from "react";
import { CitedProse, type Citation } from "./CitedProse";
import { ResearchSection } from "@/components/research/ResearchSection";
import { TYPE, tone, toneTint } from "../system/tokens";

export type CoherentThesisNarrativeProps = {
  whyNow?: string | null;
  /** Body thesis prose (post-rebase). */
  thesis?: string | null;
  citations?: Citation[] | null;
  symbol: string;
  /** Days until next catalyst (drives the "Why now — Nd" inline header). */
  timeToCatalystDays?: number | null;
  /** When true, render the prose WITHOUT the "Our thesis" ResearchSection
   *  chrome — the caller supplies its own (collapsible) wrapper, so this
   *  prevents a double title (e.g. "The full thesis" + "Our thesis"). */
  hideTitle?: boolean;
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
  const whyNow = typeof props.whyNow === "string" ? props.whyNow.trim() : "";
  const body = typeof props.thesis === "string" ? props.thesis.trim() : "";
  const citations = Array.isArray(props.citations) ? props.citations : [];

  if (!whyNow && !body) return null;

  const extraIds = scanCitedIds(whyNow);

  const days =
    typeof props.timeToCatalystDays === "number" &&
    Number.isFinite(props.timeToCatalystDays) &&
    props.timeToCatalystDays >= 0
      ? props.timeToCatalystDays
      : null;

  const inner = (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {/* The variant perception ("what consensus is missing") leads the hero
            (AnalystVoiceLede) — rendering it here too duplicated it, so the
            thesis opens directly on Why-now + the prose. */}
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
            hideBibliography
          />
        )}

        {/* Inline [^N] chips carry their own source popover (CitationPill);
            the full source cards live once in the canonical "Sources &
            independence" section below. We deliberately do NOT render a
            per-thesis bibliography here — that duplicated the same cards. */}
      </div>
  );

  if (props.hideTitle) return inner;
  return (
    <ResearchSection id="thesis-narrative" title="Our thesis">
      {inner}
    </ResearchSection>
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
          ...TYPE.microLabel,
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
          color: tone("caution"),
        }}
      >
        <span aria-hidden>⚡</span>
        Why now
        {days != null && (
          <span
            style={{
              fontVariantNumeric: "tabular-nums",
              padding: "1px 6px",
              borderRadius: 4,
              background: toneTint("caution", 12),
              border: `1px solid ${toneTint("caution", 30)}`,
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
