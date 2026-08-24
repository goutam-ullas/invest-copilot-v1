"use client";

/**
 * Stage four: you choose, and you say why.
 *
 * Everything about this screen is arranged so the choice is unmistakably the
 * user's. The sliders start at whatever they currently hold rather than at a
 * suggestion, no mix is pre-selected, nothing is marked as sensible, and the
 * evidence panel updates as they move — it reports, it does not steer.
 *
 * The reason field is required and it is not a formality. In a year the
 * number alone will not tell them what they were trying to achieve, and the
 * whole point of keeping the record is that it survives the mood that
 * produced it.
 */

import React from "react";
import { evaluateAllocation, setTransitionTarget, type AllocationEvidence, type TransitionPlan } from "@/lib/client";
import { ASSET_LABELS, Card, Caveat, ErrorNote, SectionHeading, Stat, WeightBar, pct, signedPct } from "./shared";
import { primaryButton } from "./PositionStage";

const CLASSES = ["equity", "bond_long", "bill"] as const;

export function TargetStage({
  plan,
  country,
  basis,
  currentMix,
  onSaved,
}: {
  plan: TransitionPlan;
  country: string;
  basis: "real" | "nominal";
  currentMix: Record<string, number> | null;
  onSaved: (plan: TransitionPlan) => void;
}) {
  const seed = plan.target?.weights ?? currentMix ?? { equity: 1, bond_long: 0, bill: 0 };
  const [weights, setWeights] = React.useState<Record<string, number>>({
    equity: Math.round((seed.equity ?? 0) * 100),
    bond_long: Math.round((seed.bond_long ?? 0) * 100),
    bill: Math.round((seed.bill ?? 0) * 100),
  });
  const [rationale, setRationale] = React.useState(plan.rationale ?? "");
  const [evidence, setEvidence] = React.useState<AllocationEvidence | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<any>(null);

  const total = CLASSES.reduce((sum, key) => sum + (weights[key] ?? 0), 0);
  const balanced = total === 100;

  React.useEffect(() => {
    if (!balanced) return;
    let cancelled = false;
    const fractional = Object.fromEntries(
      CLASSES.map((key) => [key, (weights[key] ?? 0) / 100])
    ) as Record<string, number>;
    evaluateAllocation({ weights: fractional, country, basis })
      .then((res) => !cancelled && setEvidence(res))
      .catch(() => !cancelled && setEvidence(null));
    return () => {
      cancelled = true;
    };
  }, [weights, balanced, country, basis]);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const fractional = Object.fromEntries(
        CLASSES.map((key) => [key, (weights[key] ?? 0) / 100])
      ) as Record<string, number>;
      const res = await setTransitionTarget(plan.id, fractional, rationale.trim());
      onSaved(res.plan);
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  const rationaleTooShort = rationale.trim().length < 12;

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        eyebrow="Stage four"
        title="Where you want to get to"
        lede="Nothing here is pre-selected and nothing recommends a mix. Move the weights, watch what that mix has lived through, and write down what you are trying to achieve."
      />

      <div style={{ display: "grid", gap: 20, gridTemplateColumns: "minmax(280px, 1fr) minmax(280px, 1fr)" }}>
        <Card>
          <div style={{ padding: 20, display: "grid", gap: 20 }}>
            {CLASSES.map((key) => (
              <label key={key} style={{ display: "grid", gap: 8 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
                  <span style={{ fontSize: 13.5, color: "var(--text)", fontWeight: 500 }}>
                    {ASSET_LABELS[key]}
                  </span>
                  <span style={{ fontSize: 15, fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>
                    {weights[key] ?? 0}%
                  </span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={weights[key] ?? 0}
                  onChange={(e) =>
                    setWeights((prev) => ({ ...prev, [key]: Number(e.target.value) }))
                  }
                  style={{ width: "100%", accentColor: "var(--accent)" }}
                />
              </label>
            ))}

            <div style={{ display: "grid", gap: 10 }}>
              <WeightBar
                weights={Object.fromEntries(CLASSES.map((k) => [k, (weights[k] ?? 0) / 100]))}
              />
              <div
                style={{
                  fontSize: 12.5,
                  color: balanced ? "var(--muted)" : "var(--tone-warn)",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                {balanced ? "Adds to 100%" : `Adds to ${total}% — adjust to 100% to continue`}
              </div>
            </div>
          </div>
        </Card>

        <Card>
          <div style={{ padding: 20, display: "grid", gap: 18, alignContent: "start" }}>
            <div style={{ fontSize: 11, letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
              What this mix lived through
            </div>
            {!balanced ? (
              <div style={{ color: "var(--muted)", fontSize: 13.5 }}>
                Set the weights to 100% to see the record.
              </div>
            ) : evidence?.ok ? (
              <>
                <div style={{ display: "grid", gap: 18, gridTemplateColumns: "1fr 1fr" }}>
                  <Stat label="Return per year" value={signedPct(evidence.annualised_return, 2)} />
                  <Stat label="Year-to-year swing" value={pct(evidence.volatility, 1)} />
                  <Stat
                    label="Deepest fall"
                    value={signedPct(evidence.drawdown.max_drawdown, 0)}
                    tone="bad"
                    hint={
                      evidence.drawdown.recovered
                        ? `${evidence.drawdown.years_to_recover} years back to even`
                        : "never recovered in this record"
                    }
                  />
                  {(() => {
                    const twenty = evidence.rolling.find((w) => w.horizon_years === 20);
                    return (
                      <Stat
                        label="20-year stretches below start"
                        value={twenty ? pct(twenty.share_ending_below_start, 0) : "—"}
                        hint={twenty ? `of ${twenty.windows} windows` : undefined}
                      />
                    );
                  })()}
                </div>
                <Caveat>
                  {country}, {evidence.period.year_min}–{evidence.period.year_max},
                  {basis === "real" ? " after inflation" : " before inflation"}, before costs and tax.
                </Caveat>
              </>
            ) : (
              <div style={{ color: "var(--muted)", fontSize: 13.5 }}>…</div>
            )}
          </div>
        </Card>
      </div>

      <Card>
        <div style={{ padding: 20, display: "grid", gap: 12 }}>
          <label htmlFor="rationale" style={{ display: "grid", gap: 6 }}>
            <span style={{ fontSize: 13.5, fontWeight: 600, color: "var(--text)" }}>
              Why this mix?
            </span>
            <span style={{ fontSize: 12.5, color: "var(--muted)", lineHeight: 1.6, maxWidth: "62ch" }}>
              This is your record, not ours. In a year the percentages alone will not tell you
              what you were trying to achieve — write the sentence that will.
            </span>
          </label>
          <textarea
            id="rationale"
            value={rationale}
            onChange={(e) => setRationale(e.target.value)}
            rows={4}
            placeholder="For example: my salary and most of my savings depend on the same company, and I want to stop that being true by the time I am 45."
            style={{
              background: "var(--input-bg, var(--card2))",
              color: "var(--text)",
              border: "1px solid var(--border)",
              borderRadius: 8,
              padding: "12px 14px",
              fontSize: 14,
              lineHeight: 1.6,
              resize: "vertical",
              fontFamily: "inherit",
            }}
          />
        </div>
      </Card>

      {error && <ErrorNote detail={error} />}

      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
        <button
          type="button"
          onClick={save}
          disabled={!balanced || rationaleTooShort || saving}
          style={{
            ...primaryButton,
            opacity: !balanced || rationaleTooShort || saving ? 0.5 : 1,
            cursor: !balanced || rationaleTooShort || saving ? "not-allowed" : "pointer",
          }}
        >
          {saving ? "Saving…" : "Save this as my target →"}
        </button>
        {rationaleTooShort && balanced && (
          <span style={{ fontSize: 12.5, color: "var(--muted)" }}>
            A target is saved with the reason for it.
          </span>
        )}
      </div>
    </div>
  );
}
