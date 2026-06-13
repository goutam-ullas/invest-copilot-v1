"use client";

/**
 * AnalysisProgressPanel — Phase A of the deep-research UX rework
 * (2026-05-20).
 *
 * Full-page progress card for the first-run Lead Analyst flow. Replaces
 * the old static "Refresh shortly" LoadingState that left the user with
 * no live feedback during a 2–7 minute wait.
 *
 * Driven by the same reanalysis state machine that StaleVerdictBanner
 * uses for the re-analysis path:
 *   queued  → "Queued — your analysis will start in a moment"
 *   polling → live elapsed time + "page will refresh automatically"
 *   ready   → "Analysis complete." (parent swaps to full card on next tick)
 *   timeout → 10-min hard stop, manual refresh CTA
 *   blocked → backend `reason` string + retry CTA
 *
 * Phase B will swap the simple spinner inside for a 7-stage checklist
 * when progress data is available. The component shape is designed to
 * accept that future addition without breaking callers.
 */

import { useEffect, useState } from "react";
import type { AnalystProgressResponse } from "@/lib/client";
import { AnalysisProgressChecklist } from "./AnalysisProgressChecklist";

type ReanalysisState = {
  status: "idle" | "queued" | "polling" | "ready" | "timeout" | "blocked";
  startedAt: number | null;
  runId: string | null;
  error: string | null;
};

export type AnalysisProgressPanelProps = {
  symbol: string;
  reanalysis: ReanalysisState;
  /** When provided, the timeout/blocked retry button calls this. */
  triggerReanalysis?: () => Promise<void>;
  /** 2026-05-20 Phase B — per-run progress snapshot. When present,
   *  renders the 7-stage checklist in place of the simple spinner.
   *  Null (pre-Phase-B runs or before the row materialises) → spinner
   *  fallback. */
  progress?: AnalystProgressResponse | null;
};

function formatElapsed(ms: number): string {
  const sec = Math.max(0, Math.floor(ms / 1000));
  if (sec < 60) return `${sec}s`;
  const min = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${min}m ${rem}s`;
}

export function AnalysisProgressPanel({
  symbol,
  reanalysis,
  triggerReanalysis,
  progress,
}: AnalysisProgressPanelProps) {
  // 1-second tick so the elapsed counter updates live.
  const [, setTick] = useState(0);
  useEffect(() => {
    if (reanalysis.status !== "queued" && reanalysis.status !== "polling") return;
    const id = window.setInterval(() => setTick((t) => t + 1), 1000);
    return () => window.clearInterval(id);
  }, [reanalysis.status]);

  const elapsedMs =
    reanalysis.startedAt != null ? Date.now() - reanalysis.startedAt : 0;
  const elapsedLabel = formatElapsed(elapsedMs);

  // ── Copy per status ────────────────────────────────────────────────
  let heading: string;
  let body: string;
  let sub: string | null = null;
  let tone: "neutral" | "good" | "warn" | "bad" = "neutral";
  let actionLabel: string | null = null;
  let actionHandler: (() => void) | null = null;

  if (reanalysis.status === "queued") {
    heading = `Queued — analyzing ${symbol}`;
    body = "Your analysis will start in a moment.";
    sub = "We'll check every 20 seconds and refresh the page automatically when it's ready.";
  } else if (reanalysis.status === "polling") {
    heading = `Analyzing ${symbol} · ${elapsedLabel}`;
    body = "Running the full Dawo Research pipeline.";
    sub = "Typical runs take 2–5 minutes, sometimes longer for complex names. The page will refresh automatically when it's done — feel free to leave the tab open.";
  } else if (reanalysis.status === "ready") {
    heading = "Analysis complete";
    body = `Fresh analysis for ${symbol} loaded.`;
    tone = "good";
  } else if (reanalysis.status === "timeout") {
    heading = "Still running";
    body = `The analysis has been running for over 10 minutes — it may have stalled.`;
    sub = "Refresh in a few minutes; if the new analysis landed it'll show up. Otherwise retry below.";
    tone = "warn";
    actionLabel = "Refresh page";
    actionHandler = () => {
      if (typeof window !== "undefined") window.location.reload();
    };
  } else if (reanalysis.status === "blocked") {
    heading = "Couldn't start analysis";
    body = reanalysis.error || "The analysis couldn't be queued right now.";
    tone = "bad";
    if (triggerReanalysis) {
      actionLabel = "Retry";
      actionHandler = () => {
        triggerReanalysis().catch(() => {});
      };
    }
  } else {
    // idle fallback — caller shouldn't render in this state, but be safe.
    heading = `Analyzing ${symbol}`;
    body = "Preparing the deep research pipeline…";
  }

  // ── Visual treatment ─────────────────────────────────────────────
  const toneColors: Record<typeof tone, { bg: string; border: string; accent: string }> = {
    neutral: {
      bg: "rgba(26, 143, 212, 0.06)",
      border: "rgba(26, 143, 212, 0.25)",
      accent: "var(--accent, #1A8FD4)",
    },
    good: {
      bg: "rgba(74, 222, 128, 0.10)",
      border: "rgba(74, 222, 128, 0.40)",
      accent: "var(--tone-good, #4ade80)",
    },
    warn: {
      bg: "rgba(251, 191, 36, 0.08)",
      border: "rgba(251, 191, 36, 0.35)",
      accent: "var(--tone-warn, #fbbf24)",
    },
    bad: {
      bg: "rgba(248, 113, 113, 0.08)",
      border: "rgba(248, 113, 113, 0.40)",
      accent: "var(--tone-bad, #f87171)",
    },
  };
  const c = toneColors[tone];

  const showSpinner =
    reanalysis.status === "queued" || reanalysis.status === "polling";
  // When backend progress data is present, render the stage checklist
  // INSTEAD of the standalone spinner — the checklist's current-stage
  // icon carries the spinner. Falls back to the standalone spinner when
  // progress is null (e.g. run pre-dates Phase B instrumentation, or
  // the row hasn't been written yet during the queued→running flip).
  const hasProgress = !!progress && progress.status !== undefined;

  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        margin: "32px auto",
        maxWidth: 560,
        padding: "28px 32px",
        background: c.bg,
        border: `1px solid ${c.border}`,
        borderRadius: 12,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 12,
        textAlign: "center",
      }}
    >
      {showSpinner && !hasProgress && (
        <div
          aria-hidden
          style={{
            width: 36,
            height: 36,
            borderRadius: "50%",
            border: `3px solid ${c.border}`,
            borderTopColor: c.accent,
            animation: "dawoSpin 0.9s linear infinite",
          }}
        />
      )}
      <div
        style={{
          fontSize: "1rem",
          fontWeight: 600,
          color: "var(--text)",
        }}
      >
        {heading}
      </div>
      <div
        style={{
          fontSize: "0.85rem",
          color: "var(--text)",
          opacity: 0.85,
          lineHeight: 1.5,
        }}
      >
        {body}
      </div>
      {hasProgress && progress && showSpinner && (
        <AnalysisProgressChecklist
          currentStageIndex={progress.current_stage_index}
          completedStageIndices={progress.completed_stage_indices || []}
          status={
            progress.status === "complete"
              ? "complete"
              : progress.status === "failed"
                ? "failed"
                : progress.status === "queued"
                  ? "queued"
                  : "running"
          }
          errorReason={progress.error_reason}
        />
      )}
      {sub && (
        <div
          style={{
            fontSize: "0.78rem",
            color: "var(--muted, rgba(255,255,255,0.6))",
            lineHeight: 1.5,
            maxWidth: 440,
          }}
        >
          {sub}
        </div>
      )}
      {actionLabel && actionHandler && (
        <button
          onClick={actionHandler}
          style={{
            marginTop: 6,
            padding: "8px 18px",
            fontSize: "0.82rem",
            fontWeight: 600,
            borderRadius: 6,
            border: `1px solid ${c.border}`,
            background: c.bg,
            color: c.accent,
            cursor: "pointer",
          }}
        >
          {actionLabel}
        </button>
      )}
      {/* Inline keyframes so this component doesn't depend on a global CSS edit. */}
      <style>{`@keyframes dawoSpin { to { transform: rotate(360deg); } }`}</style>
    </div>
  );
}
