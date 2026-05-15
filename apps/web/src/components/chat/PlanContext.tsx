"use client";

/**
 * PlanContext — shared state for the agentic Plan card.
 *
 * Phase 8.1 (2026-05-15). When the LLM emits `propose_plan`, the
 * Plan card is mounted with all steps as ● pending. Subsequent
 * `update_plan_step` tool calls advance individual step statuses.
 * This context exists so the tool-result router (RiskToolResultCard)
 * can dispatch updates to the most recent active plan without prop-
 * drilling through every chat message.
 *
 * Each ChatProvider session owns one plan at a time. New plans
 * replace old ones (the LLM might emit a new propose_plan if the
 * user pivots mid-conversation).
 */

import React, { createContext, useCallback, useContext, useState } from "react";

export type PlanStepStatus = "pending" | "running" | "done" | "skipped";

export type PlanStep = {
  /** Original step text from the LLM (becomes the visible bullet). */
  text: string;
  status: PlanStepStatus;
  /** Optional 1-sentence note from `update_plan_step` — shown alongside the status pill. */
  note?: string;
};

export type PlanState = {
  /** ID of the assistant message that emitted propose_plan. Lets us
   *  associate the plan with the right card on re-render. */
  messageId: string | null;
  title: string;
  steps: PlanStep[];
};

type PlanContextValue = {
  plan: PlanState | null;
  /** Called by ChatProvider when a propose_plan tool_complete arrives. */
  startPlan: (args: { messageId: string; title: string; steps: string[] }) => void;
  /** Called by ChatProvider when an update_plan_step tool_complete arrives. */
  advanceStep: (args: { index: number; status: PlanStepStatus; note?: string }) => void;
  /** Called by ChatProvider when the stream finishes. Walks remaining
   *  pending steps and marks them as done with an "auto-finalized" note.
   *  Safety net for the case where the LLM ran tools but forgot to
   *  emit update_plan_step — without this the user would see a "stuck"
   *  plan card forever. */
  autoFinalize: () => void;
  /** Reset on session change. */
  resetPlan: () => void;
};

const defaultValue: PlanContextValue = {
  plan: null,
  startPlan: () => {},
  advanceStep: () => {},
  autoFinalize: () => {},
  resetPlan: () => {},
};

const PlanContext = createContext<PlanContextValue>(defaultValue);

export function PlanProvider({ children }: { children: React.ReactNode }) {
  const [plan, setPlan] = useState<PlanState | null>(null);
  // Note: when a new propose_plan arrives, startPlan replaces the
  // active plan wholesale — natural reset without watching session
  // changes. Older plans in scroll-back render from message data
  // (no PlanContext dependency).

  const startPlan = useCallback(
    ({ messageId, title, steps }: { messageId: string; title: string; steps: string[] }) => {
      setPlan({
        messageId,
        title,
        steps: steps.map((text) => ({ text, status: "pending" as PlanStepStatus })),
      });
    },
    [],
  );

  const advanceStep = useCallback(
    ({ index, status, note }: { index: number; status: PlanStepStatus; note?: string }) => {
      setPlan((prev) => {
        if (!prev) return prev;
        if (index < 0 || index >= prev.steps.length) return prev;
        const nextSteps = prev.steps.map((s, i) =>
          i === index ? { ...s, status, note: note ?? s.note } : s,
        );
        return { ...prev, steps: nextSteps };
      });
    },
    [],
  );

  // 2026-05-15 — safety net for the case where the LLM ran analytical
  // tools but forgot to call update_plan_step (or finalize_analysis).
  // Walks any pending steps and marks them as `done` so the user
  // doesn't see a "0/N stuck" plan card. Called by ChatProvider in
  // onDone after a turn completes.
  const autoFinalize = useCallback(() => {
    setPlan((prev) => {
      if (!prev) return prev;
      const hasPending = prev.steps.some((s) => s.status === "pending" || s.status === "running");
      if (!hasPending) return prev;
      const nextSteps = prev.steps.map((s) =>
        s.status === "pending" || s.status === "running"
          ? { ...s, status: "done" as PlanStepStatus, note: s.note }
          : s,
      );
      return { ...prev, steps: nextSteps };
    });
  }, []);

  const resetPlan = useCallback(() => setPlan(null), []);

  return (
    <PlanContext.Provider value={{ plan, startPlan, advanceStep, autoFinalize, resetPlan }}>
      {children}
    </PlanContext.Provider>
  );
}

export function usePlan(): PlanContextValue {
  return useContext(PlanContext);
}
