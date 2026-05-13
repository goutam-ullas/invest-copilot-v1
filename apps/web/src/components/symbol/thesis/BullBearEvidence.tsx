"use client";

/**
 * BullBearEvidence — parallel two-column bull / bear cases.
 *
 * Sources per case, in preference order:
 *   1. ck.bull_champion.items[] / ck.adversarial_challenge.items[]
 *      (enriched with peer_analog + source_line filing quote)
 *   2. narrative.bull_cases[] / narrative.bear_cases[] (plain
 *      {title, body} structures)
 *
 * Each bullet shows title + body, plus inline pills for peer_analog
 * and a clickable filing-quote pill that opens EvidenceDrawer in PR3.
 * For PR2 the pill just shows a tooltip with the source_line.
 */

import React from "react";
import { CitationPill } from "../shared/CitationPill";
import { useIsMobile } from "@/lib/useIsMobile";

export type BullBearCase = {
  title?: string | null;
  body?: string | null;
  peer_analog?: string | null;
  source_line?: string | null;
  /** Phase 7.24/Bug 8 follow-up — direct EDGAR link built from the
   *  filing's accession_no in the backend. When present, the "filing
   *  excerpt" pill becomes a clickable <a> that opens in a new tab;
   *  otherwise it stays as a tooltip-only span. */
  source_url?: string | null;
  /** Phase 7.24/Bug 8 follow-up — Item 1A / Item 7 category tag
   *  (technology_risk, regulatory_tailwind, …). Rendered as a small
   *  prefix on the filing-excerpt pill so readers see WHAT kind of
   *  disclosure they're looking at without opening EDGAR. */
  category?: string | null;
};

export type BullBearEvidenceProps = {
  bullCases?: BullBearCase[];
  bearCases?: BullBearCase[];
  primaryRisk?: string | null;
  keyDisagreements?: string[];
};

export function BullBearEvidence(props: BullBearEvidenceProps) {
  const isMobile = useIsMobile();
  const bull = props.bullCases || [];
  const bear = props.bearCases || [];

  // Phase 7.34/Bug 3b — when BOTH columns are empty, the panel
  // previously rendered "No bull cases articulated." × 2 with no
  // explanation, which read as broken UI. Replace with a single
  // explicit limited-coverage caveat for low-coverage names like
  // LCID where the LA pipeline didn't produce evidence bundles.
  const allEmpty = bull.length === 0 && bear.length === 0;
  if (allEmpty) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div
          style={{
            padding: "14px 16px",
            background: "var(--card2, #1a1c20)",
            border: "1px dashed var(--border, rgba(255,255,255,0.12))",
            borderRadius: 8,
            display: "flex",
            flexDirection: "column",
            gap: 6,
          }}
        >
          <div
            style={{
              fontSize: "0.6rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--muted)",
              fontWeight: 700,
            }}
          >
            Bull / bear evidence
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.5 }}>
            Limited coverage — no bull or bear cases have been authored for this name yet.
            The research view above reflects the scenario triad and reconciled valuation; thesis
            details are pending the next refresh.
          </div>
        </div>

        {props.primaryRisk && (
          <div
            style={{
              padding: "12px 14px",
              background: "rgba(248, 113, 113, 0.08)",
              border: "1px solid rgba(248, 113, 113, 0.25)",
              borderRadius: 8,
            }}
          >
            <div
              style={{
                fontSize: "0.58rem",
                textTransform: "uppercase",
                letterSpacing: "0.08em",
                color: "var(--tone-bad, #f87171)",
                fontWeight: 700,
                marginBottom: 4,
              }}
            >
              Primary risk
            </div>
            <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.5 }}>
              {props.primaryRisk}
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr",
          gap: 14,
        }}
      >
        <CaseColumn side="bull" cases={bull} />
        <CaseColumn side="bear" cases={bear} />
      </div>

      {props.primaryRisk && (
        <div
          style={{
            padding: "12px 14px",
            background: "rgba(248, 113, 113, 0.08)",
            border: "1px solid rgba(248, 113, 113, 0.25)",
            borderRadius: 8,
          }}
        >
          <div
            style={{
              fontSize: "0.58rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--tone-bad, #f87171)",
              fontWeight: 700,
              marginBottom: 4,
            }}
          >
            Primary risk
          </div>
          <div style={{ fontSize: "0.82rem", color: "var(--text)", lineHeight: 1.5 }}>
            {props.primaryRisk}
          </div>
        </div>
      )}

      {props.keyDisagreements && props.keyDisagreements.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
          <span
            style={{
              fontSize: "0.58rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--muted)",
              fontWeight: 700,
              marginRight: 4,
            }}
          >
            Key disagreements
          </span>
          {props.keyDisagreements.slice(0, 6).map((kd, i) => (
            <span
              key={i}
              style={{
                fontSize: "0.7rem",
                padding: "3px 8px",
                background: "var(--card2, #1a1c20)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
                borderRadius: 999,
                color: "var(--text)",
              }}
            >
              {kd}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function CaseColumn({
  side,
  cases,
}: {
  side: "bull" | "bear";
  cases: BullBearCase[];
}) {
  const color = side === "bull" ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)";
  const label = side === "bull" ? "Bull cases" : "Bear cases";

  return (
    <div
      style={{
        padding: "14px 16px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
      }}
    >
      <div
        style={{
          fontSize: "0.62rem",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          color,
          fontWeight: 700,
          marginBottom: 12,
          display: "flex",
          alignItems: "center",
          gap: 7,
        }}
      >
        <span
          aria-hidden
          style={{
            width: 6,
            height: 6,
            borderRadius: 999,
            background: color,
            display: "inline-block",
          }}
        />
        {label}
      </div>
      {cases.length === 0 ? (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--muted)",
            fontStyle: "italic",
          }}
        >
          No {side} cases articulated.
        </div>
      ) : (
        <ul style={{ margin: 0, paddingLeft: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 12 }}>
          {cases.map((c, i) => (
            <li key={i}>
              <CaseBullet bullet={c} sideColor={color} side={side} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CaseBullet({
  bullet,
  sideColor,
  side,
}: {
  bullet: BullBearCase;
  sideColor: string;
  side: "bull" | "bear";
}) {
  const prefix = side === "bull" ? "+" : "−";
  const categoryLabel = bullet.category
    ? bullet.category
        .replace(/_/g, " ")
        .replace(/\b\w/g, (c) => c.toUpperCase())
    : null;

  return (
    // Phase I1 — V3 card design: each case is a card with its own subtle
    // background + border, title with +/− prefix, body, pills row, then
    // a separate category tag, then an italicized filing-quote block in
    // an inset muted background.
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 8,
        padding: "12px 14px",
        background: "rgba(255,255,255,0.02)",
        border: "1px solid rgba(255,255,255,0.06)",
        borderRadius: 8,
      }}
    >
      {bullet.title && (
        <div
          style={{
            fontSize: "0.86rem",
            fontWeight: 700,
            color: "var(--text)",
            lineHeight: 1.35,
            display: "flex",
            gap: 8,
            alignItems: "baseline",
          }}
        >
          <span
            aria-hidden
            style={{
              color: sideColor,
              fontFamily: "var(--mono, ui-monospace, monospace)",
              fontWeight: 700,
              fontSize: "1rem",
              lineHeight: 1,
              flexShrink: 0,
              marginTop: 1,
            }}
          >
            {prefix}
          </span>
          <span>{bullet.title}</span>
        </div>
      )}
      {bullet.body && (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--muted)",
            lineHeight: 1.55,
          }}
        >
          {formatDirectionalNumerics(bullet.body, side)}
        </div>
      )}
      {(bullet.peer_analog || bullet.source_line) && (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {bullet.peer_analog && (
            <span
              title={bullet.peer_analog}
              style={{
                fontSize: "0.68rem",
                padding: "3px 8px",
                background: "rgba(255,255,255,0.04)",
                color: "var(--muted)",
                borderRadius: 4,
                fontFamily: "var(--mono, ui-monospace, monospace)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
              }}
            >
              Analog · {truncate(bullet.peer_analog, 50)}
            </span>
          )}
          {bullet.source_line && (
            // Phase 7.25/A2 — unified through CitationPill. The category
            // is now rendered as a SEPARATE tag below; this pill stays
            // generic ("10-Q excerpt") so it reads as the source-doc link
            // not the disclosure-category label.
            <CitationPill
              label="10-Q excerpt"
              tooltip={bullet.source_line}
              url={bullet.source_url || undefined}
            />
          )}
        </div>
      )}
      {categoryLabel && (
        <div
          style={{
            fontSize: "0.7rem",
            color: "var(--muted)",
            display: "flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          <span
            aria-hidden
            style={{
              width: 3,
              height: 3,
              borderRadius: 999,
              background: "var(--muted)",
            }}
          />
          {categoryLabel}
        </div>
      )}
      {bullet.source_line && (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--muted)",
            fontStyle: "italic",
            lineHeight: 1.55,
            padding: "10px 12px",
            background: "rgba(255,255,255,0.025)",
            borderLeft: `2px solid ${sideColor}`,
            borderRadius: "0 6px 6px 0",
            marginTop: 2,
          }}
        >
          “{bullet.source_line}”
        </div>
      )}
    </div>
  );
}

function truncate(s: string, n: number): string {
  if (s.length <= n) return s;
  return s.slice(0, n - 1).trimEnd() + "…";
}

// ---------------------------------------------------------------------------
// Phase Q (2026-05) — Directional sign formatting for bullet bodies.
//
// Bull-case prose like "expand revenue by 14% over the next three years"
// previously rendered without a `+` prefix on the 14%, so readers had to
// infer direction from the surrounding verb. The user flagged this on AIG.
//
// Solution: regex-match digit-percent tokens that immediately follow a
// directional verb (within ~3 words of bridging) and prefix `+` on the
// bull side, `−` on the bear side. The verb list is hand-curated so we
// don't accidentally add `+` to "100% of revenue" or other unambiguous
// level-mentions.
//
// Returns React.ReactNode (mix of string + <span> for the highlighted
// tokens). Falls through to plain text on no-match — same visual result.
// ---------------------------------------------------------------------------

const _UPSIDE_VERBS = String.raw`
  (?:grow(?:s|ing|n|th)?|expand(?:s|ed|ing|sion)?|increas(?:e|ed|ing)|
     improv(?:e|ed|ing|ement)?|rais(?:e|ed|ing)|jump(?:s|ed|ing)?|
     surge(?:s|d|ing)?|accelerat(?:e|ed|ing|ion)|gain(?:s|ed|ing)?|
     outperform(?:s|ed|ing)?|rise|rising|rose|risen|climb(?:s|ed|ing)?|
     up\s+by|increasing|advancing|tailwind)
`.replace(/\s+/g, "");

const _DOWNSIDE_VERBS = String.raw`
  (?:declin(?:e|ed|ing)|fall(?:s|ing)?|fell|drop(?:s|ped|ping)?|
     contract(?:s|ed|ing|ion)?|shrink(?:s|ing|age)?|shrank|shrunk|
     erod(?:e|ed|ing|sion)?|weaken(?:s|ed|ing)?|loss(?:es)?|losing|
     headwind|deteriorat(?:e|ed|ing|ion)?|down\s+by|reduce[d]?)
`.replace(/\s+/g, "");

// Match: <verb> <up-to-3-bridge-words> <number>%
// Bridge words are common prepositional connectors: "by", "of", "to",
// "about", "roughly", etc. Limit to short bridges to avoid spanning
// across clause boundaries.
const _BRIDGE = String.raw`(?:\s+(?:by|of|to|approximately|about|roughly|nearly|over|up\s+to))?`;
const _NUMBER_PCT = String.raw`(\d+(?:\.\d+)?)%`;

const _RE_UPSIDE = new RegExp(
  `(${_UPSIDE_VERBS})${_BRIDGE}\\s+${_NUMBER_PCT}`,
  "gi",
);
const _RE_DOWNSIDE = new RegExp(
  `(${_DOWNSIDE_VERBS})${_BRIDGE}\\s+${_NUMBER_PCT}`,
  "gi",
);

function formatDirectionalNumerics(
  text: string,
  side: "bull" | "bear",
): React.ReactNode {
  if (!text) return text;
  // Two passes: first the same-side verbs (bull → +, bear → −).
  // Cross-side matches are NOT formatted (e.g., a bear word inside a
  // bull-case body is a hedge / counter-acknowledgement; leave neutral).
  const re = side === "bull" ? _RE_UPSIDE : _RE_DOWNSIDE;
  const sign = side === "bull" ? "+" : "−";
  const color = side === "bull" ? "var(--tone-good, #4ade80)" : "var(--tone-bad, #f87171)";

  const parts: React.ReactNode[] = [];
  let lastEnd = 0;
  let m: RegExpExecArray | null;
  // Reset state — the regex is /g so it carries state across calls.
  re.lastIndex = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > lastEnd) parts.push(text.slice(lastEnd, m.index));
    const verb = m[1];
    const num = m[2];
    // Compose: keep the verb + bridge text as-is, replace just the
    // percent token with a colored signed version.
    const matchedSegment = m[0]; // full match from verb to %
    const pctTokenStart = matchedSegment.length - (num.length + 1); // - len("X.Y%")
    const verbAndBridge = matchedSegment.slice(0, pctTokenStart);
    parts.push(verbAndBridge);
    parts.push(
      <span
        key={`pct-${m.index}`}
        style={{ color, fontWeight: 600 }}
      >
        {sign}
        {num}%
      </span>,
    );
    lastEnd = m.index + matchedSegment.length;
    // Defensive: if zero-width match somehow, advance to avoid infinite loop.
    if (m.index === re.lastIndex) re.lastIndex++;
    // suppress unused warning for verb
    void verb;
  }
  if (lastEnd < text.length) parts.push(text.slice(lastEnd));
  // No matches → return plain string (avoids React array wrapper for the
  // overwhelmingly common case).
  return parts.length === 0 ? text : <>{parts}</>;
}
