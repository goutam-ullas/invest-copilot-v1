"use client";

/**
 * Stage two: the investment policy statement.
 *
 * The rebalancing path expires — it is this quarter's execution against
 * today's lots at today's prices. The policy does not: what you hold, why,
 * what would take you out of it, and how you rebalance when it drifts. It is
 * the document worth re-reading in two years, or handing to someone who has
 * to decide on your behalf.
 *
 * Every field is authored by the user. The lab supplied evidence and checked
 * arithmetic; nothing here proposes a mix, a band or a cadence. That is why a
 * policy statement is the right final artifact for this product — one written
 * *by* an adviser *for* a client is advice, and one a person writes for
 * themselves with the numbers checked is a record.
 *
 * Versions are kept rather than overwritten, so a policy that changed in March
 * and again in September shows both.
 */

import React from "react";
import {
  commitIps,
  getIps,
  setTransitionTarget,
  type IpsVersion,
  type TransitionPlan,
} from "@/lib/client";
import { TYPE, SPACE } from "@/components/ds/tokens";
import { Card, Caveat, ErrorNote, SectionHeading, pct } from "./shared";
import { primaryButton } from "./PositionStage";

const CADENCES: [string, string][] = [
  ["quarterly", "Every quarter"],
  ["semiannual", "Twice a year"],
  ["annual", "Once a year"],
  ["on_drift_only", "Only when it drifts"],
];

const REVISIT_SUGGESTIONS = [
  "My income stops depending on the same companies my savings do.",
  "I need this money sooner than I planned.",
  "The reason I wrote above stops being true.",
  "A holding grows past a share I am comfortable with.",
];

export function PolicyStage({
  plan,
  pendingMix,
  onSaved,
  onNext,
}: {
  plan: TransitionPlan;
  pendingMix?: { weights: Record<string, number>; label?: string } | null;
  onSaved: (plan: TransitionPlan) => void;
  onNext: () => void;
}) {
  const [rationale, setRationale] = React.useState(plan.rationale ?? "");
  const [drift, setDrift] = React.useState(5);
  const [cadence, setCadence] = React.useState("annual");
  const [revisit, setRevisit] = React.useState<string[]>([]);
  const [draftLine, setDraftLine] = React.useState("");
  const [ips, setIps] = React.useState<{ current: IpsVersion; history: IpsVersion[]; note: string } | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<any>(null);

  React.useEffect(() => {
    let cancelled = false;
    getIps(plan.id)
      .then((res) => {
        if (cancelled) return;
        setIps(res);
        setRationale(res.current.rationale);
        setDrift(res.current.drift_band_pct ?? 5);
        setCadence(res.current.review_cadence);
        setRevisit(res.current.revisit ?? []);
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [plan.id]);

  const target = plan.target;
  const hasTarget = Boolean(target?.weights);
  const tooShort = rationale.trim().length < 12;

  const commit = async () => {
    setSaving(true);
    setError(null);
    try {
      // A mix carried in from the lab becomes the plan's target first —
      // otherwise the statement would describe a mix the plan never recorded.
      if (pendingMix?.weights) {
        const saved = await setTransitionTarget(
          plan.id,
          { weights: pendingMix.weights, label: pendingMix.label ?? "My mix" },
          rationale.trim(),
        );
        onSaved(saved.plan);
      }
      setIps(await commitIps(plan.id, {
        rationale: rationale.trim(),
        drift_band_pct: drift,
        review_cadence: cadence,
        revisit,
      }));
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  if (!hasTarget && !pendingMix) {
    return (
      <div style={{ display: "grid", gap: SPACE.xl }}>
        <SectionHeading
          eyebrow="Stage two"
          title="Your policy"
          lede="A policy needs a mix. Build one in the lab and bring it here."
        />
      </div>
    );
  }

  const weights = pendingMix?.weights ?? target?.weights ?? {};

  return (
    <div style={{ display: "grid", gap: SPACE.xl }}>
      <SectionHeading
        eyebrow="Stage two"
        title="Your policy"
        lede="What you hold, why, when you rebalance, and what would change your mind. Written by you — the lab supplied the evidence and checked the arithmetic."
      />

      <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))" }}>
        <div style={{ display: "grid", gap: SPACE.md, alignContent: "start" }}>
          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>What I will hold</div>
              <div style={{ display: "grid", gap: 5 }}>
                {Object.entries(weights)
                  .sort(([, a], [, b]) => (b as number) - (a as number))
                  .map(([asset, weight]) => (
                    <div key={asset} style={{ display: "flex", justifyContent: "space-between", ...TYPE.caption }}>
                      <span style={{ color: "var(--text-2)" }}>{asset.replace(/_/g, " ")}</span>
                      <span style={TYPE.numeric}>{pct(weight as number, 0)}</span>
                    </div>
                  ))}
              </div>
              {target?.source === "researched_point" && target.name && (
                <Caveat>Taken from the researched point “{target.name}”.</Caveat>
              )}
              {(pendingMix || target?.source === "lab_mix") && (
                <Caveat>Built by you in the lab, not taken from the research.</Caveat>
              )}
            </div>
          </Card>

          <Card>
            <div style={{ display: "grid", gap: SPACE.sm }}>
              <label htmlFor="policy-why" style={{ display: "grid", gap: 4 }}>
                <span style={TYPE.microLabel}>Why this, and not something else</span>
                <span style={{ ...TYPE.caption, maxWidth: "58ch" }}>
                  The sentence that will still make sense in two years, when the
                  percentages alone will not.
                </span>
              </label>
              <textarea
                id="policy-why"
                value={rationale}
                onChange={(e) => setRationale(e.target.value)}
                rows={4}
                placeholder="For example: my salary and most of my savings depend on the same company, and I want that to stop being true by the time I am 45."
                style={{
                  background: "var(--input-bg, var(--card2))", color: "var(--text)",
                  border: "1px solid var(--border)", borderRadius: 8,
                  padding: "10px 12px", fontSize: "0.8rem", lineHeight: 1.6,
                  resize: "vertical", fontFamily: "inherit",
                }}
              />
            </div>
          </Card>
        </div>

        <div style={{ display: "grid", gap: SPACE.md, alignContent: "start" }}>
          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>When I will rebalance</div>
              <label style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span style={{ ...TYPE.body, flex: 1 }}>When any holding drifts by</span>
                <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
                  <input type="number" min={0.5} max={25} step={0.5} value={drift}
                    onChange={(e) => setDrift(Number(e.target.value) || 5)}
                    style={numberInput} aria-label="Drift band in percentage points" />
                  <span style={TYPE.caption}>points</span>
                </span>
              </label>
              <label style={{ display: "grid", gap: 4 }}>
                <span style={TYPE.body}>And I will look</span>
                <select value={cadence} onChange={(e) => setCadence(e.target.value)}
                  style={selectStyle} aria-label="Review cadence">
                  {CADENCES.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </label>
              <Caveat>
                A band is not a rule you must obey — it is the point at which the plan
                you wrote stops being the plan you are holding.
              </Caveat>
            </div>
          </Card>

          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>What would change my mind</div>
              <div style={{ ...TYPE.caption, maxWidth: "58ch" }}>
                Written now, while none of it is happening — the only time it can be
                written honestly.
              </div>
              {revisit.map((line, index) => (
                <div key={index} style={{ display: "flex", gap: 6, alignItems: "flex-start" }}>
                  <span style={{ ...TYPE.body, flex: 1 }}>{line}</span>
                  <button type="button"
                    onClick={() => setRevisit((prev) => prev.filter((_, i) => i !== index))}
                    aria-label={`Remove: ${line}`}
                    style={{ appearance: "none", background: "none", border: "none", color: "var(--muted)", cursor: "pointer" }}>
                    ×
                  </button>
                </div>
              ))}
              <div style={{ display: "flex", gap: 6 }}>
                <input
                  value={draftLine}
                  onChange={(e) => setDraftLine(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && draftLine.trim()) {
                      setRevisit((prev) => [...prev, draftLine.trim()]);
                      setDraftLine("");
                    }
                  }}
                  placeholder="Add a condition"
                  style={{
                    flex: 1, minWidth: 0,
                    background: "var(--input-bg, var(--card2))", color: "var(--text)",
                    border: "1px solid var(--border)", borderRadius: 7,
                    padding: "5px 9px", fontSize: "0.76rem",
                  }}
                />
                <button type="button"
                  onClick={() => {
                    if (!draftLine.trim()) return;
                    setRevisit((prev) => [...prev, draftLine.trim()]);
                    setDraftLine("");
                  }}
                  style={{ ...chip, borderStyle: "solid" }}>
                  Add
                </button>
              </div>
              <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                {REVISIT_SUGGESTIONS.filter((s) => !revisit.includes(s)).map((s) => (
                  <button key={s} type="button"
                    onClick={() => setRevisit((prev) => [...prev, s])}
                    style={{ ...chip, textAlign: "left", maxWidth: 250 }}>
                    + {s}
                  </button>
                ))}
              </div>
            </div>
          </Card>
        </div>
      </div>

      {error && <ErrorNote detail={error} />}

      <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
        <button type="button" onClick={commit} disabled={tooShort || saving}
          style={{ ...primaryButton, opacity: tooShort || saving ? 0.5 : 1, cursor: tooShort || saving ? "not-allowed" : "pointer" }}>
          {saving ? "Recording…" : ips ? "Record a new version" : "Record this policy"}
        </button>
        {tooShort && <span style={TYPE.caption}>A policy is recorded with the reason for it.</span>}
        {ips && (
          <button type="button" onClick={onNext} style={{ ...chip, borderStyle: "solid", padding: "7px 13px" }}>
            See what getting there costs →
          </button>
        )}
      </div>

      {ips && (
        <Card>
          <div style={{ display: "grid", gap: SPACE.md }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 10 }}>
              <div style={TYPE.cardTitle}>Recorded</div>
              <span style={TYPE.caption}>
                version {ips.current.version} · {new Date(ips.current.created_at).toLocaleDateString()}
              </span>
            </div>
            <blockquote style={{
              margin: 0, ...TYPE.body, color: "var(--text)",
              borderLeft: "3px solid var(--accent)", paddingLeft: 14, maxWidth: "62ch",
            }}>
              {ips.current.rationale}
            </blockquote>
            <div style={{ display: "flex", gap: SPACE.xl, flexWrap: "wrap", ...TYPE.caption }}>
              <span>Rebalance at {ips.current.drift_band_pct} points</span>
              <span>Reviewing {CADENCES.find(([k]) => k === ips.current.review_cadence)?.[1]?.toLowerCase()}</span>
              <span>{ips.current.revisit.length} condition{ips.current.revisit.length === 1 ? "" : "s"}</span>
            </div>
            <Caveat>{ips.note}</Caveat>
            {ips.history.length > 0 && (
              <div style={{ display: "grid", gap: 4, borderTop: "1px solid var(--border-soft)", paddingTop: SPACE.md }}>
                <div style={TYPE.microLabel}>Earlier versions</div>
                {ips.history.map((version) => (
                  <div key={version.id} style={{ ...TYPE.caption, display: "flex", justifyContent: "space-between", gap: 10 }}>
                    <span style={{ color: "var(--text-2)", flex: 1 }}>
                      v{version.version} · {version.rationale.slice(0, 80)}
                      {version.rationale.length > 80 ? "…" : ""}
                    </span>
                    <span style={TYPE.numeric}>{new Date(version.created_at).toLocaleDateString()}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

const chip: React.CSSProperties = {
  appearance: "none", background: "transparent",
  border: "1px solid var(--border)", borderRadius: 999,
  padding: "3px 9px", fontSize: "0.7rem",
  color: "var(--text-2)", cursor: "pointer",
};

const numberInput: React.CSSProperties = {
  width: 58,
  background: "var(--input-bg, var(--card2))",
  color: "var(--text)",
  border: "1px solid var(--border)",
  borderRadius: 6,
  padding: "3px 7px",
  fontSize: "0.76rem",
  fontVariantNumeric: "tabular-nums",
  textAlign: "right",
};

const selectStyle: React.CSSProperties = {
  background: "var(--input-bg, var(--card2))",
  color: "var(--text)",
  border: "1px solid var(--border)",
  borderRadius: 7,
  padding: "5px 9px",
  fontSize: "0.76rem",
};
