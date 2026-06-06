"use client";

/**
 * SynthesisCard — structured conclusion emitted by `finalize_analysis`.
 *
 * Phase 8.1 (2026-05-15). Replaces the "stacked tool cards + prose"
 * pattern with a single readable conclusion the user can act on.
 *
 * Three slots:
 *   - bottom_line     — 1-2 sentence verdict, biggest type, lead with it
 *   - action_items    — 2-4 concrete imperative actions
 *   - watch_next      — 1-2 signals to monitor that would shift the view
 *
 * Optional:
 *   - continuation_questions — clickable chips for "what should I ask next?"
 *
 * Uses RichText so URLs / [label](url) / [^N] citations render correctly.
 */

import React from "react";
import { RichText } from "@/components/shared/RichText";

export type SynthesisData = {
  bottom_line?: string;
  action_items?: string[];
  watch_next?: string[];
  continuation_questions?: string[];
};

type Props = {
  data: SynthesisData;
  /** Optional handler for clicking a continuation chip — fires sendMessage
   *  with the chip's text. When omitted, chips render but don't dispatch. */
  onContinuationClick?: (question: string) => void;
};

export function SynthesisCard({ data, onContinuationClick }: Props) {
  if (!data || typeof data !== "object") return null;
  const bottomLine = typeof data.bottom_line === "string" ? data.bottom_line.trim() : "";
  const actions = Array.isArray(data.action_items)
    ? data.action_items.filter((x) => typeof x === "string" && x.trim())
    : [];
  const watch = Array.isArray(data.watch_next)
    ? data.watch_next.filter((x) => typeof x === "string" && x.trim())
    : [];
  const continuations = Array.isArray(data.continuation_questions)
    ? data.continuation_questions.filter((x) => typeof x === "string" && x.trim())
    : [];

  if (!bottomLine && actions.length === 0 && watch.length === 0) return null;

  return (
    <div
      style={{
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: "3px solid var(--border-strong, var(--border))",
        borderRadius: 8,
        padding: "10px 12px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
        marginTop: 4,
      }}
    >
      <div
        style={{
          fontSize: "0.62rem",
          fontWeight: 700,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}
      >
        Bottom line
      </div>

      {bottomLine && (
        <div
          style={{
            fontSize: "0.86rem",
            color: "var(--text)",
            lineHeight: 1.45,
            fontWeight: 500,
          }}
        >
          <RichText text={bottomLine} />
        </div>
      )}

      {actions.length > 0 && (
        <Block label={`Action items · ${actions.length}`}>
          <ul style={listStyle}>
            {actions.map((a, i) => (
              <li key={i} style={liStyle}>
                <span
                  aria-hidden="true"
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: "center",
                    width: 18,
                    minWidth: 18,
                    height: 18,
                    borderRadius: 4,
                    background: "var(--card2)",
                    color: "var(--text-2)",
                    border: "1px solid var(--border)",
                    fontSize: "0.66rem",
                    fontWeight: 700,
                    marginTop: 1,
                  }}
                >
                  {i + 1}
                </span>
                <span>
                  <RichText text={a} />
                </span>
              </li>
            ))}
          </ul>
        </Block>
      )}

      {watch.length > 0 && (
        <Block label="Watch next">
          <ul style={listStyle}>
            {watch.map((w, i) => (
              <li key={i} style={liStyle}>
                <span aria-hidden="true" style={{ marginTop: 2, fontSize: "0.7rem" }}>
                  ⚡
                </span>
                <span>
                  <RichText text={w} />
                </span>
              </li>
            ))}
          </ul>
        </Block>
      )}

      {continuations.length > 0 && (
        <Block label="Ask next">
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {continuations.map((q, i) => (
              <button
                key={i}
                type="button"
                onClick={onContinuationClick ? () => onContinuationClick(q) : undefined}
                disabled={!onContinuationClick}
                style={{
                  padding: "4px 10px",
                  borderRadius: 16,
                  fontSize: "0.74rem",
                  fontWeight: 500,
                  border: "1px solid var(--border, rgba(255,255,255,0.12))",
                  background: "var(--bg-inset)",
                  color: "var(--text)",
                  cursor: onContinuationClick ? "pointer" : "default",
                  fontFamily: "inherit",
                }}
              >
                {q}
              </button>
            ))}
          </div>
        </Block>
      )}
    </div>
  );
}

function Block({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <div
        style={{
          fontSize: "0.56rem",
          fontWeight: 700,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}
      >
        {label}
      </div>
      {children}
    </div>
  );
}

const listStyle: React.CSSProperties = {
  margin: 0,
  padding: 0,
  listStyle: "none",
  display: "flex",
  flexDirection: "column",
  gap: 4,
};

const liStyle: React.CSSProperties = {
  display: "flex",
  gap: 6,
  alignItems: "flex-start",
  fontSize: "0.78rem",
  color: "var(--text)",
  lineHeight: 1.4,
};
