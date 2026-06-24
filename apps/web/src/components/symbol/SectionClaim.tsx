"use client";

/**
 * SectionClaim — the verdict-first one-liner that leads a flowing-brief section
 * (redesign). The hero is already verdict-first; the section BODIES used to open
 * with dense analyst prose. This surfaces a single plain-English claim at the
 * top of a section, with the full prose demoted to an expandable "the detail"
 * below (see QualityTab / ScenariosTab). The claim is the analyst's own first
 * sentence — faithful, never fabricated — so it can't drift from the evidence.
 */

import React from "react";

/**
 * First sentence of an analyst prose block, citation-markers stripped. A period
 * between digits ($290.30) is part of a number, not a sentence end, so the
 * terminator must be .!? followed by whitespace or end-of-string.
 */
export function firstSentence(s?: string | null): string {
  const t = (s || "")
    .replace(/\[\^[^\]]*\]/g, "") // drop [^N] citation anchors
    .replace(/\s+/g, " ")
    .trim();
  if (!t) return "";
  const m = t.match(/^[\s\S]*?[.!?](?=\s|$)/);
  return (m ? m[0] : t).trim();
}

export function SectionClaim({ text }: { text?: string | null }) {
  const claim = (text || "").trim();
  if (!claim) return null;
  return (
    <div
      style={{
        fontSize: "1.02rem",
        fontWeight: 650,
        lineHeight: 1.45,
        letterSpacing: "-0.01em",
        color: "var(--text)",
      }}
    >
      {claim}
    </div>
  );
}
