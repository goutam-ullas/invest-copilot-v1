"use client";

/**
 * AnalysisProgressChecklist — Phase B of the deep-research UX rework
 * (2026-05-20).
 *
 * Renders the 7 stages of the Lead Analyst loop as a vertical checklist
 * inside the AnalysisProgressPanel. Stages below the current index get
 * a checkmark; the current stage shows a spinning ring; upcoming stages
 * are gray. When the backend reports status:'failed', the current stage
 * shows a red exclamation icon and an error sub-line appears below.
 *
 * Stage labels are fetched once from `/analyst/progress/stages` and
 * cached in the client module (see lib/client.ts:analystProgressStages).
 * The component falls back to a hardcoded list if the reference
 * endpoint is unreachable.
 */

import { useEffect, useState } from "react";
import { analystProgressStages, type AnalystProgressStage } from "@/lib/client";

export type AnalysisProgressChecklistProps = {
  /** 0-based index of the stage currently running. null when the run
   *  hasn't dispatched its first tool yet (still "queued"). */
  currentStageIndex: number | null;
  /** Indices of stages already completed. Used to render checkmarks
   *  even when the current stage skipped ahead (out-of-order tools). */
  completedStageIndices: number[];
  /** "running" | "complete" | "failed" — drives the visual treatment
   *  of the current stage (spinning vs check vs cross). */
  status: "queued" | "running" | "complete" | "failed";
  /** Error reason to display under the failed stage. Ignored unless
   *  status === "failed". */
  errorReason?: string | null;
};

export function AnalysisProgressChecklist({
  currentStageIndex,
  completedStageIndices,
  status,
  errorReason,
}: AnalysisProgressChecklistProps) {
  const [stages, setStages] = useState<AnalystProgressStage[] | null>(null);

  useEffect(() => {
    let cancelled = false;
    analystProgressStages().then((s) => {
      if (!cancelled) setStages(s);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!stages || stages.length === 0) {
    // Reference fetch still in flight or returned empty — render
    // nothing here; the parent panel's spinner / heading carry the
    // load until the labels arrive.
    return null;
  }

  const completedSet = new Set(completedStageIndices);

  return (
    <ol
      style={{
        listStyle: "none",
        padding: 0,
        margin: "8px 0 0",
        display: "flex",
        flexDirection: "column",
        gap: 6,
        width: "100%",
        maxWidth: 420,
        textAlign: "left",
      }}
    >
      {stages.map((s) => {
        const isCompleted = completedSet.has(s.index);
        const isCurrent = currentStageIndex === s.index;
        const isFailed = isCurrent && status === "failed";
        const isUpcoming =
          !isCompleted && !isCurrent && (currentStageIndex == null || s.index > currentStageIndex);

        let icon: React.ReactNode;
        let labelColor: string;
        let labelWeight: number;
        if (isFailed) {
          icon = <StageIconFailed />;
          labelColor = "var(--tone-bad, #f87171)";
          labelWeight = 600;
        } else if (isCurrent && status === "running") {
          icon = <StageIconSpinner />;
          labelColor = "var(--text)";
          labelWeight = 600;
        } else if (isCompleted || status === "complete") {
          icon = <StageIconCheck />;
          labelColor = "var(--text)";
          labelWeight = 400;
        } else if (isUpcoming) {
          icon = <StageIconDot />;
          labelColor = "var(--muted, rgba(255,255,255,0.55))";
          labelWeight = 400;
        } else {
          // Queued state — no stage has fired yet
          icon = <StageIconDot />;
          labelColor = "var(--muted, rgba(255,255,255,0.55))";
          labelWeight = 400;
        }

        return (
          <li
            key={s.index}
            style={{
              display: "flex",
              alignItems: "center",
              gap: 10,
              fontSize: "0.82rem",
              fontWeight: labelWeight,
              color: labelColor,
              lineHeight: 1.4,
            }}
          >
            <span
              style={{
                width: 18,
                height: 18,
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                flexShrink: 0,
              }}
            >
              {icon}
            </span>
            <span>{s.label}</span>
          </li>
        );
      })}
      {status === "failed" && errorReason && (
        <li
          style={{
            marginTop: 8,
            fontSize: "0.74rem",
            color: "var(--tone-bad, #f87171)",
            lineHeight: 1.4,
            paddingLeft: 28,
          }}
        >
          {errorReason}
        </li>
      )}
    </ol>
  );
}

// ── Stage icons ───────────────────────────────────────────────────────

function StageIconCheck() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
      <circle cx="12" cy="12" r="11" fill="var(--tone-good, #4ade80)" opacity="0.18" />
      <path
        d="M7 12.5L10.5 16L17 9"
        stroke="var(--tone-good, #4ade80)"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function StageIconSpinner() {
  return (
    <div
      aria-hidden
      style={{
        width: 14,
        height: 14,
        borderRadius: "50%",
        border: "2px solid rgba(26, 143, 212, 0.25)",
        borderTopColor: "var(--accent, #1A8FD4)",
        animation: "dawoSpin 0.9s linear infinite",
      }}
    />
  );
}

function StageIconFailed() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
      <circle cx="12" cy="12" r="11" fill="var(--tone-bad, #f87171)" opacity="0.18" />
      <path d="M8 8L16 16M16 8L8 16" stroke="var(--tone-bad, #f87171)" strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}

function StageIconDot() {
  return (
    <span
      aria-hidden
      style={{
        width: 8,
        height: 8,
        borderRadius: "50%",
        background: "var(--muted, rgba(255,255,255,0.35))",
        opacity: 0.6,
      }}
    />
  );
}
