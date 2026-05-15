"use client";

/**
 * AskUserCard — interactive prompt emitted by `ask_user`.
 *
 * Phase 8.1 / Day 2 (2026-05-15). The LLM calls this when it needs the
 * user to answer a question. Two flavors:
 *
 *   1. OPEN QUESTION (no suggested_replies) — the card shows the
 *      question + a hint telling the user to type a free-text reply
 *      in the chat input. Used when the answer space is genuinely
 *      open ("What's your target return for the next 3 years?").
 *
 *   2. MULTIPLE CHOICE (with 2-4 suggested_replies) — the card shows
 *      the question + tap-to-answer chips. Used for disambiguation
 *      and finite-choice gates ("Which tech basket — MAANG or QQQ?").
 *
 * Submitting (either via chip click or by typing in the chat input)
 * is just a regular user message — no special pause/resume protocol.
 * After answering, chips disable so the user doesn't double-click on
 * scroll-back.
 */

import React, { useState } from "react";
import { RichText } from "@/components/shared/RichText";

export type AskUserData = {
  question?: string;
  suggested_replies?: string[];
  rationale?: string;
};

type Props = {
  data: AskUserData;
  /** Called when the user clicks a suggested-reply chip. Sends the
   *  chip text as a user message. Free-text replies go through the
   *  normal chat input — no handler needed for those. */
  onAnswer?: (reply: string) => void;
};

export function AskUserCard({ data, onAnswer }: Props) {
  const [answered, setAnswered] = useState<string | null>(null);

  const question = typeof data.question === "string" ? data.question.trim() : "";
  const rationale = typeof data.rationale === "string" ? data.rationale.trim() : "";
  const suggestedReplies = Array.isArray(data.suggested_replies)
    ? data.suggested_replies.filter((o) => typeof o === "string" && o.trim())
    : [];

  if (!question) return null;

  const isMultipleChoice = suggestedReplies.length > 0;

  const handlePick = (reply: string) => {
    if (answered) return;
    setAnswered(reply);
    if (onAnswer) onAnswer(reply);
  };

  return (
    <div
      role="dialog"
      aria-label="Dawo question"
      style={{
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.10))",
        borderLeft: "3px solid var(--tone-warn, #fbbf24)",
        borderRadius: 8,
        padding: "12px 14px",
        display: "flex",
        flexDirection: "column",
        gap: 10,
        marginBottom: 4,
      }}
    >
      <div
        style={{
          fontSize: "0.62rem",
          fontWeight: 800,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          color: "var(--tone-warn, #fbbf24)",
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
        }}
      >
        <span aria-hidden>?</span>
        Dawo needs your input
      </div>

      <div
        style={{
          fontSize: "0.9rem",
          color: "var(--text)",
          lineHeight: 1.5,
          fontWeight: 500,
        }}
      >
        <RichText text={question} />
      </div>

      {rationale && (
        <div style={{ fontSize: "0.76rem", color: "var(--muted)", lineHeight: 1.5, fontStyle: "italic" }}>
          <RichText text={rationale} />
        </div>
      )}

      {/* Multiple-choice mode: tap-to-answer chips */}
      {isMultipleChoice && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
          {suggestedReplies.map((opt, i) => {
            const isSelected = answered === opt;
            const isDimmed = answered !== null && !isSelected;
            return (
              <button
                key={i}
                type="button"
                onClick={() => handlePick(opt)}
                disabled={answered !== null}
                style={{
                  padding: "6px 12px",
                  borderRadius: 16,
                  fontSize: "0.78rem",
                  fontWeight: 600,
                  border: isSelected
                    ? "1px solid var(--accent, #1A8FD4)"
                    : "1px solid var(--border, rgba(255,255,255,0.16))",
                  background: isSelected
                    ? "var(--accent, #1A8FD4)"
                    : isDimmed
                    ? "transparent"
                    : "rgba(255,255,255,0.04)",
                  color: isSelected ? "#fff" : isDimmed ? "var(--muted)" : "var(--text)",
                  cursor: answered !== null ? "default" : "pointer",
                  opacity: isDimmed ? 0.55 : 1,
                  fontFamily: "inherit",
                  transition: "all 0.12s ease",
                }}
              >
                {opt}
              </button>
            );
          })}
        </div>
      )}

      {/* Open-question mode: hint pointing at the chat input */}
      {!isMultipleChoice && !answered && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            fontSize: "0.74rem",
            color: "var(--muted)",
            background: "rgba(255,255,255,0.025)",
            border: "1px dashed var(--border, rgba(255,255,255,0.14))",
            borderRadius: 6,
            padding: "6px 10px",
          }}
        >
          <span aria-hidden style={{ fontSize: "0.8rem" }}>↓</span>
          Type your answer in the chat below.
        </div>
      )}

      {answered && (
        <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontStyle: "italic" }}>
          Sent — Dawo is continuing with your answer.
        </div>
      )}
    </div>
  );
}
