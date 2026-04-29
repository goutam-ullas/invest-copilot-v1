"use client";

/**
 * TranscriptSignalsPanel — Pro-gated. Lead summary callout + confidence
 * counters + secular narrative bullets + analyst endorsements + Q&A
 * concerns + newly raised topics.
 *
 * Phase N2 — list rendering caps at TRUNCATE_CAP per section unless the
 * user clicks "Show all".
 *
 * Phase U — presentation upgrades:
 *   • Drop the outer SectionHeader (macro divider "Latest earnings call"
 *     above already labels the section).
 *   • Promote `summary` to a lead inset callout at the top of the panel
 *     (it's the synthesis — should read first, not be buried at the bottom).
 *   • Tone-code confidence counters by signal direction (high hedging =
 *     warn, high conviction = good, etc.) so the reader can scan health
 *     of the call without parsing raw counts.
 *   • Differentiate Q&A concerns (warn-tone pills) from Newly raised
 *     topics (neutral pills) — different signal categories, different
 *     visual weight.
 */

import React, { useState } from "react";
import type { TranscriptSignals } from "@/lib/symbolTypes";
import { EmptyState } from "../valuation/ScenarioBars";
import { CitationPill } from "../shared/CitationPill";

export type TranscriptSignalsPanelProps = {
  signals?: TranscriptSignals | null;
};

const TRUNCATE_CAP = 4;
const TRUNCATE_CAP_PILLS = 6;

type Tone = "good" | "warn" | "bad" | "muted";

const TONE_COLOR: Record<Tone, string> = {
  good: "var(--tone-good, #4ade80)",
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--text)",
};

// Tone classifier for management tone string. Defensive on free-text
// values — falls back to muted when the string doesn't match a known
// pattern.
function toneForToneString(s: string | null | undefined): Tone {
  const k = String(s || "").toLowerCase();
  if (
    k.includes("positive") ||
    k.includes("confident") ||
    k.includes("optimistic") ||
    k.includes("bull")
  )
    return "good";
  if (
    k.includes("cautious") ||
    k.includes("defensive") ||
    k.includes("negative") ||
    k.includes("concerned")
  )
    return "bad";
  if (k.includes("mixed") || k.includes("neutral")) return "warn";
  return "muted";
}

// Tone for a count signal. Direction parameter says whether higher
// counts are "good" (e.g. conviction count) or "bad" (hedging count).
function toneForCount(
  n: number | null | undefined,
  direction: "good_when_high" | "bad_when_high",
): Tone {
  if (typeof n !== "number" || !Number.isFinite(n)) return "muted";
  if (direction === "good_when_high") {
    if (n >= 3) return "good";
    if (n >= 1) return "muted";
    return "muted";
  }
  // bad_when_high
  if (n >= 3) return "bad";
  if (n >= 1) return "warn";
  return "good";
}

export function TranscriptSignalsPanel({ signals }: TranscriptSignalsPanelProps) {
  const [expanded, setExpanded] = useState(false);
  if (!signals) {
    return <EmptyState label="No recent transcript signals extracted for this symbol." />;
  }

  const cs = signals.confidence_signals || {};
  const secular = signals.secular_narrative || [];
  const endorsements = signals.analyst_endorsements || [];
  const qna = signals.qna_concerns || [];
  const raised = signals.raised_topics || [];

  const callDateShort =
    typeof signals.call_date === "string" ? signals.call_date.slice(0, 10) : null;
  const headerParts: string[] = [];
  if (signals.quarter_label) headerParts.push(signals.quarter_label);
  if (callDateShort) headerParts.push(callDateShort);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {/* Phase U — small metadata row replaces the SectionHeader.
          Quarter label + exact-date citation pill in one line. */}
      {(headerParts.length > 0 || callDateShort) && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            fontSize: "0.66rem",
            color: "var(--muted)",
          }}
        >
          {headerParts.length > 0 && (
            <span style={{ fontWeight: 600 }}>{headerParts.join(" · ")}</span>
          )}
          {callDateShort && (
            <CitationPill
              label={`Earnings call · ${callDateShort}`}
              tooltip={
                signals.quarter_label
                  ? `${signals.quarter_label} earnings call transcript, ${callDateShort}`
                  : `Earnings call transcript, ${callDateShort}`
              }
              compact
            />
          )}
        </div>
      )}

      <div
        style={{
          padding: "14px 16px",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
          borderRadius: 10,
          display: "flex",
          flexDirection: "column",
          gap: 14,
        }}
      >
        {/* Phase U — promote summary to the top as a lead callout.
            Was rendered at the bottom in muted small text; it's the
            synthesis sentence and should be the first thing read. */}
        {signals.summary && (
          <div
            style={{
              padding: "12px 14px",
              background: "rgba(255,255,255,0.025)",
              borderLeft: "2px solid var(--accent, #1A8FD4)",
              borderRadius: "0 6px 6px 0",
              fontSize: "0.84rem",
              color: "var(--text)",
              lineHeight: 1.55,
              fontStyle: "italic",
            }}
          >
            {signals.summary}
          </div>
        )}

        {/* Confidence counters with tone coding */}
        <div>
          <Heading label="Confidence signals" />
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(100px, 1fr))",
              gap: 8,
            }}
          >
            <Counter
              label="Tone"
              value={cs.tone || "—"}
              tone={toneForToneString(cs.tone)}
            />
            <Counter
              label="Conviction"
              value={cs.conviction_count ?? "—"}
              tone={toneForCount(cs.conviction_count, "good_when_high")}
              hint="Forward-looking statements with explicit confidence ('we will', 'expect to')"
            />
            <Counter
              label="Hedging"
              value={cs.hedging_count ?? "—"}
              tone={toneForCount(cs.hedging_count, "bad_when_high")}
              hint="Soft language ('may', 'could', 'subject to') — higher = less commitment"
            />
            <Counter
              label="Don't know"
              value={cs.dont_know_count ?? "—"}
              tone={toneForCount(cs.dont_know_count, "bad_when_high")}
              hint="Explicit non-answers — higher = visibility issues"
            />
            <Counter
              label="Deflection"
              value={cs.deflection_count ?? "—"}
              tone={toneForCount(cs.deflection_count, "bad_when_high")}
              hint="Pivots away from analyst questions — higher = avoidance"
            />
          </div>
        </div>

        {secular.length > 0 && (
          <BulletList
            label="Secular narrative (management-pushed themes)"
            items={secular.map((s) => ({
              primary: s.theme || "—",
              secondary: s.thesis || undefined,
              tag: s.time_horizon || undefined,
            }))}
            cap={expanded ? Infinity : TRUNCATE_CAP}
          />
        )}

        {endorsements.length > 0 && (
          <BulletList
            label="Analyst endorsements"
            items={endorsements.map((e) => ({
              primary: e.topic || "—",
              secondary: e.endorsement_summary || undefined,
              tag: e.conviction_signal || undefined,
            }))}
            cap={expanded ? Infinity : TRUNCATE_CAP}
          />
        )}

        {qna.length > 0 && (
          <div>
            <Heading label="Q&A concerns" />
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {(expanded ? qna : qna.slice(0, TRUNCATE_CAP_PILLS)).map((q: any, i) => (
                <Pill key={i} tone="warn">
                  {typeof q === "string" ? q : q?.topic || JSON.stringify(q).slice(0, 50)}
                </Pill>
              ))}
            </div>
          </div>
        )}

        {raised.length > 0 && (
          <div>
            <Heading label="Newly raised topics" />
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {(expanded ? raised : raised.slice(0, TRUNCATE_CAP_PILLS)).map((t, i) => (
                <Pill key={i}>{String(t)}</Pill>
              ))}
            </div>
          </div>
        )}

        {/* Phase N2 — single "Show all" toggle covering all four lists.
            Visible only when at least one section has more items than its
            truncation cap. */}
        {!expanded &&
          (secular.length > TRUNCATE_CAP ||
            endorsements.length > TRUNCATE_CAP ||
            qna.length > TRUNCATE_CAP_PILLS ||
            raised.length > TRUNCATE_CAP_PILLS) && (
            <button
              type="button"
              onClick={() => setExpanded(true)}
              style={{
                alignSelf: "flex-start",
                padding: "4px 10px",
                fontSize: "0.7rem",
                fontWeight: 600,
                color: "var(--accent, #1A8FD4)",
                background: "rgba(26,143,212,0.08)",
                border: "1px solid rgba(26,143,212,0.25)",
                borderRadius: 6,
                cursor: "pointer",
                fontFamily: "inherit",
              }}
            >
              Show all ({secular.length + endorsements.length + qna.length + raised.length} items)
            </button>
          )}
        {expanded && (
          <button
            type="button"
            onClick={() => setExpanded(false)}
            style={{
              alignSelf: "flex-start",
              padding: "4px 10px",
              fontSize: "0.7rem",
              fontWeight: 600,
              color: "var(--muted)",
              background: "transparent",
              border: "1px solid var(--border, rgba(255,255,255,0.1))",
              borderRadius: 6,
              cursor: "pointer",
              fontFamily: "inherit",
            }}
          >
            Show less
          </button>
        )}
      </div>
    </div>
  );
}

function Counter({
  label,
  value,
  tone = "muted",
  hint,
}: {
  label: string;
  value: string | number;
  tone?: Tone;
  hint?: string;
}) {
  const valueColor = TONE_COLOR[tone];
  return (
    <div
      title={hint}
      style={{
        padding: "8px 10px",
        background: "var(--card2, #1a1c20)",
        borderRadius: 6,
        display: "flex",
        flexDirection: "column",
        gap: 2,
        borderTop: tone !== "muted" ? `2px solid ${valueColor}` : "2px solid transparent",
      }}
    >
      <div
        style={{
          fontSize: "0.56rem",
          textTransform: "uppercase",
          letterSpacing: "0.06em",
          color: "var(--muted)",
        }}
      >
        {label}
      </div>
      <div
        style={{
          fontSize: "0.98rem",
          fontWeight: 700,
          color: valueColor,
          fontVariantNumeric: "tabular-nums",
          textTransform: "capitalize",
        }}
      >
        {value}
      </div>
    </div>
  );
}

function Heading({ label }: { label: string }) {
  return (
    <div
      style={{
        fontSize: "0.58rem",
        textTransform: "uppercase",
        letterSpacing: "0.06em",
        color: "var(--muted)",
        fontWeight: 700,
        marginBottom: 6,
      }}
    >
      {label}
    </div>
  );
}

function BulletList({
  label,
  items,
  cap = 6,
}: {
  label: string;
  items: { primary: string; secondary?: string; tag?: string }[];
  cap?: number;
}) {
  const visible = Number.isFinite(cap) ? items.slice(0, cap as number) : items;
  return (
    <div>
      <Heading label={label} />
      <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 8 }}>
        {visible.map((it, i) => (
          <li key={i} style={{ fontSize: "0.78rem", color: "var(--text)", lineHeight: 1.45 }}>
            <span style={{ fontWeight: 600 }}>{it.primary}</span>
            {it.tag && (
              <span
                style={{
                  marginLeft: 6,
                  fontSize: "0.6rem",
                  padding: "1px 6px",
                  borderRadius: 4,
                  background: "var(--card2, #1a1c20)",
                  color: "var(--muted)",
                  textTransform: "uppercase",
                  letterSpacing: "0.04em",
                }}
              >
                {it.tag}
              </span>
            )}
            {it.secondary && (
              <div style={{ color: "var(--muted)", marginTop: 2 }}>{it.secondary}</div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Pill({
  children,
  tone = "muted",
}: {
  children: React.ReactNode;
  tone?: Tone;
}) {
  const styles =
    tone === "warn"
      ? {
          color: "var(--tone-warn, #fbbf24)",
          background: "rgba(251, 191, 36, 0.08)",
          border: "1px solid rgba(251, 191, 36, 0.25)",
        }
      : tone === "bad"
      ? {
          color: "var(--tone-bad, #f87171)",
          background: "rgba(248, 113, 113, 0.08)",
          border: "1px solid rgba(248, 113, 113, 0.25)",
        }
      : tone === "good"
      ? {
          color: "var(--tone-good, #4ade80)",
          background: "rgba(74, 222, 128, 0.08)",
          border: "1px solid rgba(74, 222, 128, 0.25)",
        }
      : {
          color: "var(--text)",
          background: "var(--card2, #1a1c20)",
          border: "1px solid var(--border, rgba(255,255,255,0.08))",
        };
  return (
    <span
      style={{
        fontSize: "0.68rem",
        padding: "2px 8px",
        borderRadius: 999,
        ...styles,
      }}
    >
      {children}
    </span>
  );
}
