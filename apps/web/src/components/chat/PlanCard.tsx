"use client";

/**
 * PlanCard — visible plan rendered when the LLM emits `propose_plan`.
 *
 * Phase 8.1 (2026-05-15) — first agentic-structure piece. The card
 * shows the title + a list of steps, each with a status pill that
 * advances ● → ◐ → ✓ as `update_plan_step` events arrive.
 *
 * Renders inline inside the chat, anchored to the assistant message
 * whose tool_complete emitted the `propose_plan` event. Subsequent
 * agentic structural tools (update_plan_step) drive step transitions
 * via `PlanContext` — the card reads from that context so it stays
 * in sync without prop-drilling.
 */

import React, { useState } from "react";
import { usePlan, type PlanStepStatus } from "./PlanContext";
import { useChat } from "@/providers/ChatProvider";

type Props = {
  /** The plan payload from `propose_plan` (echoed by the backend
   *  pass-through). Used only for the INITIAL render of this card —
   *  subsequent step advances come through PlanContext. */
  data: { title?: string; steps?: string[] };
  /** Message ID this card was emitted on. Lets us tie the card to the
   *  right plan when multiple messages exist in scroll-back. */
  messageId?: string | null;
};

const TONE = {
  pending: "var(--muted)",
  running: "var(--accent, #1A8FD4)",
  done: "var(--tone-good, #4ade80)",
  skipped: "var(--tone-warn, #fbbf24)",
} as const;

function statusGlyph(status: PlanStepStatus): string {
  // Filled dot for pending, spinner-like half for running, check for done,
  // dash for skipped. All keyboard / screen-reader accessible via aria-label.
  if (status === "running") return "◐";
  if (status === "done") return "✓";
  if (status === "skipped") return "–";
  return "●";
}

function statusLabel(status: PlanStepStatus): string {
  if (status === "running") return "Running";
  if (status === "done") return "Done";
  if (status === "skipped") return "Skipped";
  return "Pending";
}

export function PlanCard({ data, messageId }: Props) {
  const { plan } = usePlan();
  const { streaming } = useChat();

  // 2026-05-16 — match by plan CONTENT (title + step text), not by
  // messageId. The previous messageId comparison was always false
  // because startPlan stored the SSE tool_id while PlanCard was
  // rendered with the assistant message.id — different UUIDs. As a
  // result, every PlanCard fell back to the static `data` snapshot,
  // which meant: (a) the "Working" pill never showed (isActive was
  // false), (b) autoFinalize's PlanContext updates never reached
  // the visible card, leaving "0/N done" stuck.
  const titleMatches = !!plan && !!data?.title && plan.title === data.title;
  const stepsMatch =
    !!plan &&
    Array.isArray(data?.steps) &&
    data.steps.length === plan.steps.length &&
    data.steps.every((s, i) => s === plan.steps[i].text);
  const isLatestActivePlan = titleMatches && stepsMatch;
  const live = isLatestActivePlan ? plan : null;
  // Whether THIS card is the currently-active plan being executed.
  // Used to gate the "Dawo is working…" pill so older scroll-back
  // plans don't all flash as active.
  const isActive = !!live && streaming;
  const title = live?.title || data?.title || "Analysis plan";
  const steps = live
    ? live.steps
    : (Array.isArray(data?.steps) ? data.steps : []).map((text) => ({
        text,
        status: "pending" as PlanStepStatus,
        note: undefined as string | undefined,
      }));

  if (!steps.length) return null;

  const doneCount = steps.filter((s) => s.status === "done" || s.status === "skipped").length;
  const total = steps.length;
  const allDone = doneCount === total;

  // Once every step settles, collapse the card automatically so the
  // synthesis + assistant prose below it become the canonical surface.
  // User can click to re-expand. Stays expanded while streaming or
  // when steps are still running. The user's manual toggle wins.
  const [userCollapsed, setUserCollapsed] = useState<boolean | null>(null);
  const isCollapsed = userCollapsed != null ? userCollapsed : allDone && !isActive;

  return (
    <div
      style={{
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: `3px solid ${allDone ? TONE.done : TONE.running}`,
        borderRadius: 8,
        padding: "12px 14px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
        marginBottom: 4,
      }}
    >
      {/* Header: title + status pill + progress count */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
        <div style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <div
            style={{
              fontSize: "0.62rem",
              fontWeight: 800,
              letterSpacing: "0.08em",
              textTransform: "uppercase",
              color: "var(--muted)",
            }}
          >
            {allDone ? "Plan complete" : "Plan"}
          </div>
          {/* 2026-05-16 — live status pill so the user can tell at a
              glance whether the plan is being actively worked on or
              has stopped. "Working…" while streaming, "Stopped" when
              streaming ended with steps still pending, nothing once
              all steps settle. */}
          {isActive && (
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
                fontSize: "0.6rem",
                fontWeight: 700,
                letterSpacing: "0.04em",
                textTransform: "uppercase",
                color: "var(--accent, #1A8FD4)",
                background: "rgba(26,143,212,0.10)",
                border: "1px solid rgba(26,143,212,0.3)",
                padding: "2px 7px",
                borderRadius: 4,
              }}
            >
              <span
                aria-hidden="true"
                style={{
                  width: 6,
                  height: 6,
                  borderRadius: 3,
                  background: "var(--accent, #1A8FD4)",
                  animation: "agentPulse 1.2s ease-in-out infinite",
                }}
              />
              Working
            </span>
          )}
          {!isActive && !allDone && (
            <span
              style={{
                fontSize: "0.6rem",
                fontWeight: 700,
                letterSpacing: "0.04em",
                textTransform: "uppercase",
                color: "var(--tone-warn, #fbbf24)",
                background: "rgba(251,191,36,0.10)",
                border: "1px solid rgba(251,191,36,0.3)",
                padding: "2px 7px",
                borderRadius: 4,
              }}
            >
              Stopped
            </span>
          )}
        </div>
        <div style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <span
            style={{
              fontSize: "0.66rem",
              color: "var(--muted)",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            {doneCount}/{total} done
          </span>
          <button
            type="button"
            aria-label={isCollapsed ? "Expand plan" : "Collapse plan"}
            title={isCollapsed ? "Expand plan" : "Collapse plan"}
            onClick={() => setUserCollapsed(!isCollapsed)}
            style={{
              background: "none",
              border: "none",
              color: "var(--muted)",
              cursor: "pointer",
              fontSize: "0.8rem",
              padding: "0 4px",
              fontFamily: "inherit",
            }}
          >
            {isCollapsed ? "▾" : "▴"}
          </button>
        </div>
      </div>
      <div
        style={{
          fontSize: "0.92rem",
          fontWeight: 700,
          color: "var(--text)",
          lineHeight: 1.3,
        }}
      >
        {title}
      </div>

      {/* Steps list — hidden once all steps settle, click chevron to re-expand */}
      {!isCollapsed ? (
        <ol style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 6 }}>
          {steps.map((step, i) => (
            <li
              key={i}
              style={{
                display: "flex",
                gap: 10,
                alignItems: "flex-start",
                fontSize: "0.82rem",
                color: step.status === "pending" ? "var(--muted)" : "var(--text)",
                lineHeight: 1.45,
              }}
            >
              <span
                aria-label={statusLabel(step.status)}
                role="img"
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  width: 18,
                  minWidth: 18,
                  height: 18,
                  borderRadius: 9,
                  background:
                    step.status === "running"
                      ? "rgba(26,143,212,0.16)"
                      : step.status === "done"
                      ? "rgba(74,222,128,0.14)"
                      : step.status === "skipped"
                      ? "rgba(251,191,36,0.14)"
                      : "rgba(255,255,255,0.04)",
                  color: TONE[step.status],
                  fontSize: "0.74rem",
                  fontWeight: 700,
                  flexShrink: 0,
                  marginTop: 1,
                }}
              >
                {statusGlyph(step.status)}
              </span>
              <span style={{ flex: 1, minWidth: 0 }}>
                <span
                  style={{
                    textDecoration: step.status === "skipped" ? "line-through" : "none",
                    opacity: step.status === "skipped" ? 0.65 : 1,
                  }}
                >
                  {step.text}
                </span>
                {step.note && (
                  <span style={{ display: "block", fontSize: "0.74rem", color: "var(--muted)", marginTop: 2, lineHeight: 1.45 }}>
                    {step.note}
                  </span>
                )}
              </span>
            </li>
          ))}
        </ol>
      ) : null}
    </div>
  );
}
