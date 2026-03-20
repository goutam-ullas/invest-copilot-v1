"use client";

import { useCallback, useEffect, useState } from "react";
import {
  fetchGoals,
  createGoal,
  deleteGoal,
} from "@/lib/client";
import type { InvestmentGoal } from "@/lib/types";

/* ── Helpers ── */

function fmtDollars(v: number): string {
  const abs = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(0)}K`;
  return `${sign}$${abs.toFixed(0)}`;
}

const GOAL_TYPES = [
  { value: "retirement", label: "Retirement" },
  { value: "house", label: "House Down Payment" },
  { value: "education", label: "Education" },
  { value: "emergency", label: "Emergency Fund" },
  { value: "custom", label: "Custom" },
] as const;

/* ── Progress Bar ── */

function ProgressBar({ pct, onTrack }: { pct: number; onTrack: boolean }) {
  const clamped = Math.min(Math.max(pct, 0), 100);
  return (
    <div
      style={{
        width: "100%",
        height: 8,
        borderRadius: 4,
        background: "var(--bg-secondary, #1a1a1a)",
        overflow: "hidden",
      }}
    >
      <div
        style={{
          width: `${clamped}%`,
          height: "100%",
          borderRadius: 4,
          background: onTrack
            ? "var(--tone-good, #22c55e)"
            : "var(--tone-warn, #f59e0b)",
          transition: "width 0.4s ease",
        }}
      />
    </div>
  );
}

/* ── Goal Item ── */

function GoalItem({
  goal,
  onDelete,
}: {
  goal: InvestmentGoal;
  onDelete: (id: number) => void;
}) {
  const pct = goal.pct_progress ?? 0;
  const onTrack = goal.on_track ?? false;

  return (
    <div
      style={{
        border: "1px solid var(--border, #333)",
        borderRadius: 8,
        padding: "12px 16px",
        marginBottom: 8,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
        <div>
          <span style={{ fontWeight: 600, fontSize: 14 }}>{goal.name}</span>
          <span
            style={{
              marginLeft: 8,
              fontSize: 11,
              padding: "2px 6px",
              borderRadius: 4,
              background: onTrack ? "rgba(34,197,94,0.15)" : "rgba(245,158,11,0.15)",
              color: onTrack ? "var(--tone-good, #22c55e)" : "var(--tone-warn, #f59e0b)",
              fontWeight: 500,
            }}
          >
            {onTrack ? "On track" : "Behind"}
          </span>
        </div>
        <button
          onClick={() => onDelete(goal.id)}
          style={{
            background: "none",
            border: "none",
            color: "var(--muted, #888)",
            cursor: "pointer",
            fontSize: 14,
            padding: "2px 6px",
          }}
          title="Remove goal"
        >
          &times;
        </button>
      </div>

      <ProgressBar pct={pct} onTrack={onTrack} />

      <div style={{ display: "flex", justifyContent: "space-between", marginTop: 6, fontSize: 12, color: "var(--muted, #888)" }}>
        <span>{pct.toFixed(0)}% of {fmtDollars(goal.target_amount)}</span>
        <span>{goal.timeline_years}y horizon</span>
      </div>

      {!onTrack && goal.monthly_needed != null && (
        <div style={{ marginTop: 6, fontSize: 12, color: "var(--tone-warn, #f59e0b)" }}>
          Need ~{fmtDollars(goal.monthly_needed)}/mo to stay on track
          {goal.monthly_contribution > 0 && (
            <span style={{ color: "var(--muted, #888)" }}>
              {" "}(currently {fmtDollars(goal.monthly_contribution)}/mo)
            </span>
          )}
        </div>
      )}
    </div>
  );
}

/* ── Add Goal Form ── */

function AddGoalForm({ onCreated }: { onCreated: () => void }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [goalType, setGoalType] = useState("retirement");
  const [targetAmount, setTargetAmount] = useState("");
  const [timelineYears, setTimelineYears] = useState("");
  const [monthlyContribution, setMonthlyContribution] = useState("");
  const [saving, setSaving] = useState(false);

  const handleSubmit = async () => {
    if (!name || !targetAmount || !timelineYears) return;
    setSaving(true);
    try {
      await createGoal({
        name,
        goal_type: goalType,
        target_amount: parseFloat(targetAmount),
        timeline_years: parseFloat(timelineYears),
        monthly_contribution: monthlyContribution ? parseFloat(monthlyContribution) : 0,
      });
      setName("");
      setTargetAmount("");
      setTimelineYears("");
      setMonthlyContribution("");
      setOpen(false);
      onCreated();
    } finally {
      setSaving(false);
    }
  };

  if (!open) {
    return (
      <button
        onClick={() => setOpen(true)}
        style={{
          width: "100%",
          padding: "10px",
          border: "1px dashed var(--border, #333)",
          borderRadius: 8,
          background: "none",
          color: "var(--accent, #4a9eff)",
          cursor: "pointer",
          fontSize: 13,
          fontWeight: 500,
        }}
      >
        + Add a goal
      </button>
    );
  }

  const inputStyle: React.CSSProperties = {
    width: "100%",
    padding: "8px 10px",
    border: "1px solid var(--border, #333)",
    borderRadius: 6,
    background: "var(--bg-secondary, #1a1a1a)",
    color: "inherit",
    fontSize: 13,
    marginBottom: 8,
  };

  return (
    <div
      style={{
        border: "1px solid var(--border, #333)",
        borderRadius: 8,
        padding: 16,
      }}
    >
      <input
        style={inputStyle}
        placeholder="Goal name (e.g., Retirement)"
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <select
        style={inputStyle}
        value={goalType}
        onChange={(e) => setGoalType(e.target.value)}
      >
        {GOAL_TYPES.map((t) => (
          <option key={t.value} value={t.value}>
            {t.label}
          </option>
        ))}
      </select>
      <input
        style={inputStyle}
        type="number"
        placeholder="Target amount ($)"
        value={targetAmount}
        onChange={(e) => setTargetAmount(e.target.value)}
      />
      <input
        style={inputStyle}
        type="number"
        placeholder="Timeline (years)"
        value={timelineYears}
        onChange={(e) => setTimelineYears(e.target.value)}
      />
      <input
        style={inputStyle}
        type="number"
        placeholder="Monthly contribution ($, optional)"
        value={monthlyContribution}
        onChange={(e) => setMonthlyContribution(e.target.value)}
      />
      <div style={{ display: "flex", gap: 8, marginTop: 4 }}>
        <button
          onClick={handleSubmit}
          disabled={saving || !name || !targetAmount || !timelineYears}
          style={{
            flex: 1,
            padding: "8px",
            border: "none",
            borderRadius: 6,
            background: "var(--accent, #4a9eff)",
            color: "#fff",
            fontSize: 13,
            fontWeight: 600,
            cursor: saving ? "wait" : "pointer",
            opacity: saving ? 0.6 : 1,
          }}
        >
          {saving ? "Saving..." : "Save Goal"}
        </button>
        <button
          onClick={() => setOpen(false)}
          style={{
            padding: "8px 16px",
            border: "1px solid var(--border, #333)",
            borderRadius: 6,
            background: "none",
            color: "var(--muted, #888)",
            fontSize: 13,
            cursor: "pointer",
          }}
        >
          Cancel
        </button>
      </div>
    </div>
  );
}

/* ── Main Card ── */

export default function GoalCard() {
  const [goals, setGoals] = useState<InvestmentGoal[]>([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const res = await fetchGoals();
      if (res.ok) setGoals(res.goals);
    } catch {
      // silent
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleDelete = async (id: number) => {
    await deleteGoal(id);
    load();
  };

  const onTrackCount = goals.filter((g) => g.on_track).length;
  const behindCount = goals.filter((g) => !g.on_track).length;

  return (
    <div
      style={{
        borderRadius: 12,
        border: "1px solid var(--border, #333)",
        padding: 20,
        background: "var(--bg-card, #111)",
        maxWidth: 480,
      }}
    >
      {/* Header */}
      <div style={{ marginBottom: 16 }}>
        <h3 style={{ fontSize: 16, fontWeight: 700, margin: 0 }}>
          Investment Goals
        </h3>
        {goals.length > 0 && (
          <p style={{ fontSize: 12, color: "var(--muted, #888)", margin: "4px 0 0" }}>
            {onTrackCount > 0 && (
              <span style={{ color: "var(--tone-good, #22c55e)" }}>
                {onTrackCount} on track
              </span>
            )}
            {onTrackCount > 0 && behindCount > 0 && " · "}
            {behindCount > 0 && (
              <span style={{ color: "var(--tone-warn, #f59e0b)" }}>
                {behindCount} behind
              </span>
            )}
          </p>
        )}
      </div>

      {/* Loading state */}
      {loading && (
        <p style={{ fontSize: 13, color: "var(--muted, #888)" }}>Loading goals...</p>
      )}

      {/* Empty state */}
      {!loading && goals.length === 0 && (
        <p style={{ fontSize: 13, color: "var(--muted, #888)", marginBottom: 12 }}>
          Set a financial goal to get personalized allocation advice tied to your timeline.
        </p>
      )}

      {/* Goal list */}
      {goals.map((g) => (
        <GoalItem key={g.id} goal={g} onDelete={handleDelete} />
      ))}

      {/* Add goal */}
      <div style={{ marginTop: goals.length > 0 ? 8 : 0 }}>
        <AddGoalForm onCreated={load} />
      </div>
    </div>
  );
}
