"use client";

/**
 * TranscriptSignalsPanel — Pro-gated. 4 confidence counters +
 * secular narrative bullets + qna concerns + analyst endorsements +
 * raised topics.
 *
 * Phase N2 — list rendering caps at TRUNCATE_CAP per section unless the
 * user clicks "Show all". On rich-data symbols (AAPL, MSFT post-earnings)
 * each list could surface 6-12 items, eating most of the tab. Truncation
 * keeps the panel scannable; the toggle preserves access without leaving
 * the page.
 */

import React, { useState } from "react";
import type { TranscriptSignals } from "@/lib/symbolTypes";
import { SectionHeader, EmptyState } from "../valuation/ScenarioBars";
import { CitationPill } from "../shared/CitationPill";

export type TranscriptSignalsPanelProps = {
  signals?: TranscriptSignals | null;
};

const TRUNCATE_CAP = 4;
const TRUNCATE_CAP_PILLS = 6;

export function TranscriptSignalsPanel({ signals }: TranscriptSignalsPanelProps) {
  const [expanded, setExpanded] = useState(false);
  if (!signals) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <SectionHeader title="Transcript signals" hint="Latest earnings call" />
        <EmptyState label="No recent transcript signals extracted for this symbol." />
      </div>
    );
  }

  const cs = signals.confidence_signals || {};
  const secular = signals.secular_narrative || [];
  const endorsements = signals.analyst_endorsements || [];
  const qna = signals.qna_concerns || [];
  const raised = signals.raised_topics || [];

  // Phase 7.25/B3 — earnings-call citation row. `call_date` (exact
  // transcript date) is already persisted by transcript_extraction.py
  // but the UI only exposed `quarter_label`. Surface both: the
  // quarter header for browsing + an exact-date pill the user can
  // anchor on.
  const callDateShort =
    typeof signals.call_date === "string" ? signals.call_date.slice(0, 10) : null;
  const hintParts: string[] = [];
  if (signals.quarter_label) hintParts.push(`${signals.quarter_label} earnings call`);
  else hintParts.push("Latest call");
  if (callDateShort) hintParts.push(callDateShort);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <SectionHeader title="Transcript signals" hint={hintParts.join(" · ")} />

      {callDateShort && (
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.66rem", color: "var(--muted)" }}>
          <span>Source:</span>
          <CitationPill
            label={`Earnings call · ${callDateShort}`}
            tooltip={
              signals.quarter_label
                ? `${signals.quarter_label} earnings call transcript, ${callDateShort}`
                : `Earnings call transcript, ${callDateShort}`
            }
            compact
          />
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
        {/* Confidence counters */}
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(100px, 1fr))",
            gap: 8,
          }}
        >
          <Counter label="Tone" value={cs.tone || "—"} />
          <Counter label="Hedging" value={cs.hedging_count ?? "—"} />
          <Counter label="Don't know" value={cs.dont_know_count ?? "—"} />
          <Counter label="Deflection" value={cs.deflection_count ?? "—"} />
          <Counter label="Conviction" value={cs.conviction_count ?? "—"} />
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
                <Pill key={i}>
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

        {signals.summary && (
          <div
            style={{
              padding: "10px 12px",
              background: "var(--card2, #1a1c20)",
              borderRadius: 6,
              fontSize: "0.78rem",
              color: "var(--muted)",
              lineHeight: 1.5,
            }}
          >
            {signals.summary}
          </div>
        )}
      </div>
    </div>
  );
}

function Counter({ label, value }: { label: string; value: string | number }) {
  return (
    <div
      style={{
        padding: "8px 10px",
        background: "var(--card2, #1a1c20)",
        borderRadius: 6,
        display: "flex",
        flexDirection: "column",
        gap: 2,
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
          color: "var(--text)",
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

function Pill({ children }: { children: React.ReactNode }) {
  return (
    <span
      style={{
        fontSize: "0.68rem",
        padding: "2px 8px",
        background: "var(--card2, #1a1c20)",
        color: "var(--text)",
        borderRadius: 999,
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
      }}
    >
      {children}
    </span>
  );
}
