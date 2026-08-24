"use client";

/**
 * Stage four: pick a point, see what fills it, say why.
 *
 * The earlier version of this screen offered three sliders and asked people
 * to hand-build a mix. That was more controls and a worse product: choosing
 * six sleeve weights well is not something most people are equipped to do,
 * and offering it is an optimiser with the labour outsourced to the customer.
 *
 * So the choice is one thing — how much variance you are willing to live
 * through — and the composition follows from the research. What this screen
 * owes in return is a straight answer to "what would I actually hold", which
 * is the translation panel: the sleeve, what fills it, and what governs it
 * where you live. Categories, never a named fund.
 */

import React from "react";
import {
  getFrontier,
  getRiskPoint,
  setTransitionTarget,
  type Frontier,
  type PointTranslation,
  type RiskPoint,
  type TransitionPlan,
} from "@/lib/client";
import { Card, Caveat, ErrorNote, SectionHeading, Stat, pct, signedPct } from "./shared";
import { SLEEVE_COLOURS, SleeveBar } from "./FrontierStage";
import { primaryButton } from "./PositionStage";

export function TargetStage({
  plan,
  initialPoint,
  onSaved,
}: {
  plan: TransitionPlan;
  initialPoint?: string | null;
  onSaved: (plan: TransitionPlan) => void;
}) {
  const [frontier, setFrontier] = React.useState<Frontier | null>(null);
  const [selected, setSelected] = React.useState(
    plan.target?.risk_point ?? initialPoint ?? "R10"
  );
  const [detail, setDetail] = React.useState<{
    point: RiskPoint;
    translation?: PointTranslation | null;
    translation_error?: any;
  } | null>(null);
  const [residence, setResidence] = React.useState<string>(plan.residence ?? "");
  const [rationale, setRationale] = React.useState(plan.rationale ?? "");
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<any>(null);

  React.useEffect(() => {
    let cancelled = false;
    getFrontier().then((res) => !cancelled && setFrontier(res)).catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  React.useEffect(() => {
    let cancelled = false;
    getRiskPoint(selected, residence || null)
      .then((res) => !cancelled && setDetail(res as any))
      .catch(() => !cancelled && setDetail(null));
    return () => {
      cancelled = true;
    };
  }, [selected, residence]);

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const res = await setTransitionTarget(plan.id, { risk_point: selected }, rationale.trim());
      onSaved(res.plan);
    } catch (err) {
      setError(err);
    } finally {
      setSaving(false);
    }
  };

  const tooShort = rationale.trim().length < 12;
  const point = detail?.point;
  const translation = detail?.translation;

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        eyebrow="Stage two"
        title="Where you want to get to"
        lede="One decision: how much variance you are willing to live through. What fills each sleeve follows from the research — nothing here recommends a point, and none of them is marked as sensible."
      />

      {frontier && (
        <Card>
          <div style={{ padding: 16, display: "grid", gap: 18 }}>
            <div
              style={{
                display: "grid",
                gap: 8,
                gridTemplateColumns: `repeat(${frontier.points.length}, 1fr)`,
              }}
            >
              {frontier.points.map((p) => {
                const isActive = p.point === selected;
                return (
                  <button
                    key={p.point}
                    type="button"
                    onClick={() => setSelected(p.point)}
                    style={{
                      appearance: "none",
                      background: isActive ? "var(--accent-bg, rgba(26,143,212,0.14))" : "transparent",
                      border: `1px solid ${isActive ? "var(--accent)" : "var(--border)"}`,
                      borderRadius: 10,
                      padding: "12px 6px",
                      cursor: "pointer",
                      display: "grid",
                      gap: 6,
                      justifyItems: "center",
                    }}
                  >
                    <span
                      style={{
                        fontSize: "0.8rem",
                        fontWeight: isActive ? 650 : 500,
                        color: isActive ? "var(--text)" : "var(--text-2)",
                        fontVariantNumeric: "tabular-nums",
                      }}
                    >
                      {p.point}
                    </span>
                    <span style={{ fontSize: "0.62rem", color: "var(--muted)" }}>
                      {Math.round(p.equity_share * 100)}%
                    </span>
                  </button>
                );
              })}
            </div>
            <div style={{ fontSize: "0.7rem", color: "var(--muted)", textAlign: "center" }}>
              less variance ← equity share → more variance
            </div>
          </div>
        </Card>
      )}

      {point && (
        <div style={{ display: "grid", gap: 20, gridTemplateColumns: "minmax(300px, 1fr) minmax(300px, 1.1fr)" }}>
          <Card>
            <div style={{ padding: 16, display: "grid", gap: 18, alignContent: "start" }}>
              <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
                What {point.point} has lived through
              </div>
              <div style={{ display: "grid", gap: 18, gridTemplateColumns: "1fr 1fr" }}>
                <Stat label="Return per year" value={signedPct(point.modern?.annualised_return, 2)} hint="modern era" />
                <Stat label="Year-to-year swing" value={pct(point.modern?.volatility, 1)} />
                <Stat
                  label="Deepest fall"
                  value={signedPct(point.modern?.max_drawdown, 1)}
                  tone="bad"
                  hint={point.modern?.recovery_months != null ? `${Math.round(point.modern.recovery_months)} months back` : undefined}
                />
                <Stat
                  label="Deepest real fall"
                  value={signedPct(point.deep_history?.deepest_real_drawdown_median, 0)}
                  tone="bad"
                  hint={`century median, ${point.deep_history?.countries ?? 0} countries`}
                />
              </div>
              <Caveat>
                The century figure is far worse than the modern one at every point on this
                axis, and barely varies across it. Those episodes destroyed bonds and cash
                too.
              </Caveat>
            </div>
          </Card>

          <Card>
            <div style={{ padding: 16, display: "grid", gap: 16, alignContent: "start" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12 }}>
                <div style={{ fontSize: "0.62rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
                  What you would hold
                </div>
                <select
                  value={residence}
                  onChange={(e) => setResidence(e.target.value)}
                  aria-label="Country of residence"
                  style={{
                    background: "var(--input-bg, var(--card2))",
                    color: "var(--text)",
                    border: "1px solid var(--border)",
                    borderRadius: 7,
                    padding: "5px 8px",
                    fontSize: "0.7rem",
                  }}
                >
                  <option value="">No country set</option>
                  <option value="us">United States</option>
                  <option value="uk">United Kingdom</option>
                  <option value="nl">Netherlands</option>
                </select>
              </div>

              {frontier && <SleeveBar sleeves={point.sleeves} order={frontier.sleeves} height={9} />}

              <div style={{ display: "grid", gap: 14 }}>
                {(translation?.sleeves ?? []).map((sleeve) => (
                  <div key={sleeve.sleeve} style={{ display: "grid", gap: 4 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "baseline" }}>
                      <span style={{ display: "flex", alignItems: "center", gap: 7, fontSize: "0.8rem", fontWeight: 550 }}>
                        <span
                          aria-hidden
                          style={{
                            width: 8, height: 8, borderRadius: 2,
                            background: SLEEVE_COLOURS[sleeve.sleeve] ?? "var(--border-strong)",
                          }}
                        />
                        {sleeve.label}
                      </span>
                      <span style={{ fontVariantNumeric: "tabular-nums", color: "var(--text-2)" }}>
                        {pct(sleeve.weight, 1)}
                      </span>
                    </div>
                    <div style={{ fontSize: "0.74rem", color: "var(--text-2)", lineHeight: 1.55 }}>
                      {sleeve.held_as}
                    </div>
                    {sleeve.friction && (
                      <div
                        style={{
                          fontSize: "0.7rem", lineHeight: 1.55, color: "var(--text-2)",
                          background: "var(--tone-warn-bg)",
                          border: "1px solid var(--tone-warn-border)",
                          borderRadius: 7, padding: "8px 10px", marginTop: 2,
                        }}
                      >
                        {sleeve.friction.detail}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              {translation?.portfolio_wide && (
                <Caveat>{translation.portfolio_wide.detail}</Caveat>
              )}
              {(translation?.notes ?? []).map((note) => (
                <Caveat key={note}>{note}</Caveat>
              ))}
            </div>
          </Card>
        </div>
      )}

      <Card>
        <div style={{ padding: 16, display: "grid", gap: 12 }}>
          <label htmlFor="rationale" style={{ display: "grid", gap: 6 }}>
            <span style={{ fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>Why this point?</span>
            <span style={{ fontSize: "0.74rem", color: "var(--muted)", lineHeight: 1.6, maxWidth: "62ch" }}>
              This is your record, not ours. In a year the letters and percentages alone
              will not tell you what you were trying to achieve — write the sentence that will.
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
              fontSize: "0.84rem",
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
          disabled={tooShort || saving}
          style={{ ...primaryButton, opacity: tooShort || saving ? 0.5 : 1, cursor: tooShort || saving ? "not-allowed" : "pointer" }}
        >
          {saving ? "Saving…" : `Save ${selected} as my target →`}
        </button>
        {tooShort && (
          <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
            A target is saved with the reason for it.
          </span>
        )}
      </div>
    </div>
  );
}
