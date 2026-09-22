"use client";

import React from "react";
import {
  SAVED_REVISIT_TRIGGER_EVENT,
  classifySavedRevisitTriggers,
  readSavedRevisitTriggers,
  type ClassifiedRevisitTrigger,
} from "@/lib/manualConcentration";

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

  React.useEffect(() => {
    const refresh = () => setTriggers(loadTriggers());
    refresh();
    window.addEventListener(SAVED_REVISIT_TRIGGER_EVENT, refresh);
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener(SAVED_REVISIT_TRIGGER_EVENT, refresh);
      window.removeEventListener("storage", refresh);
    };
  }, []);

  if (triggers.length === 0) return null;

  const dueCount = triggers.filter((trigger) => trigger.state === "due").length;
  const upcomingCount = triggers.filter((trigger) => trigger.state === "upcoming").length;
  const shown = compact ? triggers.slice(0, 3) : triggers.slice(0, 5);

  return (
    <section className={`revisitCenter ${compact ? "revisitCenterCompact" : ""}`} aria-label="revisit triggers">
      <div className="revisitCenterHeader">
        <div>
          <div className="revisitCenterKicker">Revisit loop</div>
          <h3>What Dawo is watching for you</h3>
        </div>
        <div className="revisitCenterSummary" aria-label={`${dueCount} due, ${upcomingCount} upcoming`}>
          <span className={dueCount > 0 ? "is-hot" : ""}>{dueCount} due</span>
          <span>{upcomingCount} upcoming</span>
        </div>
      </div>

      <div className="revisitCenterList">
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
