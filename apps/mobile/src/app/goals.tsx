/**
 * Goals — set & track investment goals.
 *
 * Lists goals with progress bars + on-track badges (fed by compute_goal_progress),
 * an inline add form (name / target / timeline / type / risk), and delete with an
 * Alert confirm. Timeline tunes Dawo's bond weighting (shown as a hint). Reached
 * from the Portfolio tab.
 */
import { useState } from "react";
import {
  ScrollView, View, Pressable, TextInput, StyleSheet, Alert,
} from "react-native";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchGoals, upsertGoal, deleteGoal, type InvestmentGoal } from "@dawo/core";
import { space, radius, fontSize, type ThemeTokens } from "@dawo/tokens";
import { Screen, Card, Txt, Pill, Button, SkeletonCard, EmptyState, useTheme } from "../ui";

const GOAL_TYPES = [
  { key: "growth", label: "Growth" },
  { key: "income", label: "Income" },
  { key: "balanced", label: "Balanced" },
  { key: "retirement", label: "Retirement" },
  { key: "custom", label: "Custom" },
];
const RISKS = [
  { key: "conservative", label: "Conservative" },
  { key: "moderate", label: "Moderate" },
  { key: "aggressive", label: "Aggressive" },
];

const fmtUsd0 = (n: number) => "$" + Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
const parseNum = (s: string) => parseFloat((s || "").replace(/[^0-9.]/g, ""));

function bondHint(years: number): string {
  if (years < 3) return "<3y → ~40% bonds";
  if (years < 7) return "3–7y → ~25% bonds";
  if (years < 15) return "7–15y → ~15% bonds";
  return ">15y → ~5% bonds";
}

export default function GoalsScreen() {
  const t = useTheme();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["goals"], queryFn: () => fetchGoals() });
  const goals = q.data?.goals ?? [];
  const [showForm, setShowForm] = useState(false);

  const onDelete = (g: InvestmentGoal) => {
    Alert.alert("Delete goal?", `"${g.name}" will be removed.`, [
      { text: "Cancel", style: "cancel" },
      {
        text: "Delete",
        style: "destructive",
        onPress: () => {
          deleteGoal(g.id).then(() => qc.invalidateQueries({ queryKey: ["goals"] })).catch(() => {});
        },
      },
    ]);
  };

  return (
    <Screen edges={[]}>
      <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md, paddingBottom: space.xxl }}>
        <Txt variant="small" tone="muted">
          Set targets — Dawo tracks your progress and tunes its risk lens (shorter timelines lean to bonds).
        </Txt>

        {q.isLoading ? (
          <SkeletonCard lines={4} />
        ) : q.isError ? (
          <Card><Txt tone="bad" weight="700">Couldn't load your goals</Txt></Card>
        ) : goals.length === 0 && !showForm ? (
          <EmptyState
            icon="🎯"
            title="No goals yet"
            subtitle="Add a goal to track your progress toward a target."
            actionLabel="Add a goal"
            onAction={() => setShowForm(true)}
          />
        ) : (
          <>
            {goals.map((g) => <GoalCard key={g.id} t={t} g={g} onDelete={() => onDelete(g)} />)}
            {!showForm ? (
              <Pressable onPress={() => setShowForm(true)}>
                <Card><Txt variant="small" weight="700" tone="accent">+ Add a goal</Txt></Card>
              </Pressable>
            ) : null}
          </>
        )}

        {showForm ? (
          <GoalForm
            t={t}
            onCancel={() => setShowForm(false)}
            onCreated={() => { setShowForm(false); qc.invalidateQueries({ queryKey: ["goals"] }); }}
          />
        ) : null}
      </ScrollView>
    </Screen>
  );
}

function GoalCard({ t, g, onDelete }: { t: ThemeTokens; g: InvestmentGoal; onDelete: () => void }) {
  const pct = Math.max(0, Math.min(100, Math.round(g.pct_progress ?? 0)));
  const onTrack = g.on_track;
  const barTone = onTrack === false ? t.toneWarn : t.toneGood;
  return (
    <Card>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Txt variant="small" weight="800">{g.name}</Txt>
          <Txt variant="caption" tone="muted" style={{ marginTop: 2 }}>
            {fmtUsd0(g.target_amount)} · {g.timeline_years}y{g.goal_type ? ` · ${g.goal_type}` : ""}
          </Txt>
        </View>
        <View style={{ alignItems: "flex-end", gap: 4 }}>
          {onTrack != null ? <Pill tone={onTrack ? "good" : "warn"}>{onTrack ? "On track" : "Behind"}</Pill> : null}
          <Pressable onPress={onDelete} hitSlop={8}><Txt variant="caption" tone="muted">Delete</Txt></Pressable>
        </View>
      </View>
      {/* progress bar (flex ratios — no percentage-string typing) */}
      <View style={{ marginTop: 10, height: 6, borderRadius: 3, backgroundColor: t.bgInset, overflow: "hidden", flexDirection: "row" }}>
        <View style={{ flex: pct, backgroundColor: barTone }} />
        <View style={{ flex: 100 - pct }} />
      </View>
      <View style={{ flexDirection: "row", justifyContent: "space-between", marginTop: 4 }}>
        <Txt variant="caption" tone="muted">{pct}% · {fmtUsd0(g.current_value ?? 0)}</Txt>
        {typeof g.monthly_needed === "number" && g.monthly_needed > 0 ? (
          <Txt variant="caption" tone="muted">{fmtUsd0(g.monthly_needed)}/mo to stay on track</Txt>
        ) : null}
      </View>
    </Card>
  );
}

function GoalForm({ t, onCancel, onCreated }: { t: ThemeTokens; onCancel: () => void; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [target, setTarget] = useState("");
  const [timeline, setTimeline] = useState("");
  const [goalType, setGoalType] = useState("growth");
  const [risk, setRisk] = useState("moderate");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  const valid = name.trim().length > 0 && parseNum(target) > 0 && parseNum(timeline) > 0;

  const submit = () => {
    if (!valid || saving) return;
    setSaving(true);
    setErr("");
    upsertGoal({
      name: name.trim(),
      goal_type: goalType,
      target_amount: parseNum(target),
      timeline_years: parseNum(timeline),
      risk_tolerance: risk,
    })
      .then((r) => {
        if (r.ok) onCreated();
        else { setErr(r.error || "Couldn't save the goal"); setSaving(false); }
      })
      .catch(() => { setErr("Couldn't save the goal"); setSaving(false); });
  };

  const boxStyle = {
    flex: 1, flexDirection: "row" as const, alignItems: "center" as const,
    backgroundColor: t.inputBg, borderColor: t.border, borderWidth: StyleSheet.hairlineWidth,
    borderRadius: radius.md, paddingHorizontal: 12,
  };

  return (
    <Card>
      <Txt variant="small" weight="800" style={{ marginBottom: 10 }}>New goal</Txt>
      <View style={{ gap: 10 }}>
        <TextInput
          value={name}
          onChangeText={setName}
          placeholder="Goal name (e.g. House down payment)"
          placeholderTextColor={t.muted}
          style={{
            backgroundColor: t.inputBg, borderColor: t.border, borderWidth: StyleSheet.hairlineWidth,
            borderRadius: radius.md, color: t.text, paddingHorizontal: 12, paddingVertical: 11, fontSize: fontSize.body,
          }}
        />
        <View style={{ flexDirection: "row", gap: 8 }}>
          <View style={boxStyle}>
            <Txt tone="muted">$</Txt>
            <TextInput
              value={target} onChangeText={setTarget} placeholder="Target" placeholderTextColor={t.muted}
              keyboardType="decimal-pad"
              style={{ flex: 1, color: t.text, paddingVertical: 11, marginLeft: 4, fontSize: fontSize.body }}
            />
          </View>
          <View style={boxStyle}>
            <TextInput
              value={timeline} onChangeText={setTimeline} placeholder="Years" placeholderTextColor={t.muted}
              keyboardType="decimal-pad"
              style={{ flex: 1, color: t.text, paddingVertical: 11, fontSize: fontSize.body }}
            />
            <Txt tone="muted" variant="caption">yrs</Txt>
          </View>
        </View>
        <ChipRow t={t} label="Type" options={GOAL_TYPES} value={goalType} onChange={setGoalType} />
        <ChipRow t={t} label="Risk" options={RISKS} value={risk} onChange={setRisk} />
        {timeline && parseNum(timeline) > 0 ? (
          <Txt variant="caption" tone="muted">Timeline tunes bond weight: {bondHint(parseNum(timeline))}.</Txt>
        ) : null}
        {err ? <Txt variant="caption" tone="bad">{err}</Txt> : null}
        <View style={{ flexDirection: "row", gap: 8, marginTop: 2 }}>
          <View style={{ flex: 1 }}>
            <Button title={saving ? "Saving…" : "Create goal"} onPress={submit} disabled={!valid || saving} />
          </View>
          <Pressable onPress={onCancel} hitSlop={8} style={{ justifyContent: "center", paddingHorizontal: 8 }}>
            <Txt tone="muted" variant="small">Cancel</Txt>
          </Pressable>
        </View>
      </View>
    </Card>
  );
}

function ChipRow({
  t, label, options, value, onChange,
}: { t: ThemeTokens; label: string; options: { key: string; label: string }[]; value: string; onChange: (k: string) => void }) {
  return (
    <View style={{ gap: 6 }}>
      <Txt variant="caption" tone="muted">{label}</Txt>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6 }}>
        {options.map((o) => {
          const active = o.key === value;
          return (
            <Pressable key={o.key} onPress={() => onChange(o.key)}>
              <View
                style={{
                  backgroundColor: active ? t.accentBg : t.card2,
                  borderColor: active ? t.accentBorder : t.border,
                  borderWidth: StyleSheet.hairlineWidth, borderRadius: radius.pill,
                  paddingHorizontal: 12, paddingVertical: 6,
                }}
              >
                <Txt variant="caption" weight={active ? "700" : "500"} tone={active ? "accent" : "muted"}>{o.label}</Txt>
              </View>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}
