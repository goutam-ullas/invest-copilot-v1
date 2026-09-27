"use client";

import React from "react";
import {
  SAVED_REVISIT_TRIGGER_EVENT,
  classifySavedRevisitTriggers,
  readSavedRevisitTriggers,
  type ClassifiedRevisitTrigger,
} from "@/lib/manualConcentration";
import {
  DECISION_WORKSPACE_EVENT,
  readDecisionWorkspace,
  type DecisionWorkspace,
} from "@/lib/decisionWorkspace";

function loadTriggers(): ClassifiedRevisitTrigger[] {
  try {
    return classifySavedRevisitTriggers(readSavedRevisitTriggers(window.localStorage));
  } catch {
    return [];
  }
}

function stateTone(state: ClassifiedRevisitTrigger["state"]) {
  if (state === "due") return "due";
  if (state === "upcoming") return "upcoming";
  return "watching";
}

export function RevisitTriggerCenter({ compact = false }: { compact?: boolean }) {
  const [triggers, setTriggers] = React.useState<ClassifiedRevisitTrigger[]>([]);
  const [decision, setDecision] = React.useState<DecisionWorkspace | null>(null);

  React.useEffect(() => {
    const refresh = () => {
      setTriggers(loadTriggers());
      setDecision(readDecisionWorkspace());
    };
    refresh();
    window.addEventListener(SAVED_REVISIT_TRIGGER_EVENT, refresh);
    window.addEventListener(DECISION_WORKSPACE_EVENT, refresh);
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener(SAVED_REVISIT_TRIGGER_EVENT, refresh);
      window.removeEventListener(DECISION_WORKSPACE_EVENT, refresh);
      window.removeEventListener("storage", refresh);
    };
  }, []);

  const activeDecision = decision?.hasRecord ? decision : null;
  if (triggers.length === 0 && !activeDecision) return null;

  const dueCount = triggers.filter((trigger) => trigger.state === "due").length;
  const upcomingCount = triggers.filter((trigger) => trigger.state === "upcoming").length;
  const shown = compact ? triggers.slice(0, activeDecision ? 2 : 3) : triggers.slice(0, 5);
  const decisionSymbol = activeDecision?.symbol ?? activeDecision?.symbols[0] ?? null;
  const currentWeight = activeDecision?.currentWeight == null ? null : `${(activeDecision.currentWeight * 100).toFixed(1)}%`;
  const targetWeight = activeDecision?.targetWeight == null ? null : `${(activeDecision.targetWeight * 100).toFixed(1)}%`;
  const decisionTiming = targetWeight ? `target ${targetWeight}` : "record saved";

  return (
    <section className={`revisitCenter ${compact ? "revisitCenterCompact" : ""}`} aria-label="revisit triggers">
      <div className="revisitCenterHeader">
        <div>
          <div className="revisitCenterKicker">Revisit loop</div>
          <h3>What Dawo is watching for you</h3>
        </div>
        <div className="revisitCenterSummary" aria-label={`${dueCount} due, ${upcomingCount} upcoming`}>
          {activeDecision && <span>1 active decision</span>}
          <span className={dueCount > 0 ? "is-hot" : ""}>{dueCount} due</span>
          <span>{upcomingCount} upcoming</span>
        </div>
      </div>

      <div className="revisitCenterList">
        {activeDecision && (
          <div className="revisitCenterItem revisitCenterItem-active">
            <div className="revisitCenterItemTop">
              <strong>{decisionSymbol ? `${decisionSymbol} decision` : activeDecision.title}</strong>
              <span>Watching · {decisionTiming}</span>
            </div>
            <p>
              {activeDecision.question || activeDecision.title}
              {currentWeight && targetWeight ? ` Recorded from ${currentWeight} to ${targetWeight}.` : ""}
            </p>
            <button
              type="button"
              className="revisitCenterAction"
              onClick={() => { window.location.hash = "strategy"; }}
            >
              Open decision
            </button>
          </div>
        )}
        {shown.map((trigger) => (
          <div key={trigger.id} className={`revisitCenterItem revisitCenterItem-${stateTone(trigger.state)}`}>
            <div className="revisitCenterItemTop">
              <strong>{trigger.symbol}: {trigger.label}</strong>
              <span>{trigger.stateLabel} · {trigger.timingLabel}</span>
            </div>
            <p>
              {trigger.note} At save time, all-in exposure was {trigger.exposurePct.toFixed(1)}%
              {" "}against a {trigger.targetWeightPct.toFixed(0)}% target.
            </p>
          </div>
        ))}
      </div>
    </section>
  );
}
