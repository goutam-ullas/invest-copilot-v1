"use client";

/**
 * What you actually own, in one sentence — and the single next thing to do.
 *
 * A broker statement reports what has vested. For the person this product is
 * built for, that is the smaller half of the number: employer equity still
 * vesting is invisible to it, and the index fund they bought for diversification
 * quietly holds more of the same company on top. Three figures already computed
 * in three different engines, never once shown together.
 *
 * Two honesty properties govern what renders here:
 *
 * The lookthrough is null rather than zero when no fund could be read. Printing
 * "your funds hold 0%" when the constituent data was simply unavailable is a
 * claim about someone's portfolio that may be false, so the clause is dropped
 * instead.
 *
 * Nothing is recommended. It says what the exposure is and what it is made of.
 * What to do about it is the user's, and lives at the next station.
 */

import React from "react";
import { getNextStep, getTrueConcentration, type NextStep, type TrueConcentration } from "@/lib/client";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { CostToReduce } from "./CostToReduce";
import { Card, pct } from "./shared";

export function PositionHeadline({ onAct, onSetLimit }: { onAct?: (step: NextStep["step"]) => void; onSetLimit?: (weight: number) => void }) {
  const [conc, setConc] = React.useState<TrueConcentration | null>(null);
  const [step, setStep] = React.useState<NextStep | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    getTrueConcentration()
      .then((r) => !cancelled && r?.ok && setConc(r))
      .catch(() => undefined);
    getNextStep()
      .then((r) => !cancelled && r?.ok && setStep(r))
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, []);

  if (!conc?.ok && !step?.ok) return null;

  const understated = conc?.ok && (conc.understated_by ?? 0) > 0.005;

  return (
    <div style={{ display: "grid", gap: SPACE.md }}>
      {conc?.ok && conc.notable && (
        <Card
          style={{
            borderColor: understated ? "var(--tone-warn-border)" : "var(--border)",
            background: understated ? "var(--tone-warn-bg)" : undefined,
          }}
        >
          <div style={{ display: "grid", gap: SPACE.sm }}>
            <div style={TYPE.microLabel}>Your largest position</div>
            <div style={{ ...TYPE.bodyStrong, fontSize: "1.02rem", lineHeight: 1.5 }}>
              {conc.headline}
            </div>

            <div
              style={{
                display: "flex", gap: SPACE.xl, flexWrap: "wrap",
                borderTop: "1px solid var(--border-soft)", paddingTop: SPACE.sm,
              }}
            >
              <Figure label="Broker" value={pct(conc.broker_weight, 1)} />
              {(conc.unvested_value ?? 0) > 0 && (
                <Figure label="With unvested" value={pct(conc.true_weight, 1)} tone="warn" />
              )}
              {conc.lookthrough_available && conc.via_funds_weight !== null && (
                <Figure label="Through your funds" value={pct(conc.via_funds_weight, 1)} />
              )}
              <Figure label="All in" value={pct(conc.combined_weight, 1)} tone="warn" />
            </div>

            <div style={{ ...TYPE.caption, fontSize: "0.72rem", lineHeight: 1.5 }}>
              {conc.basis}
              {!conc.lookthrough_available && (
                <> Fund holdings could not be read for this portfolio, so nothing is
                   counted for them — that is unknown, not zero.</>
              )}
            </div>
            {/* The read and the decision, kept apart on the surface the way they
                are in the product: these are the figures; what to make of them
                is written by the person, at the policy stage. */}
            <div data-testid="read-vs-decision" style={{ ...TYPE.caption, fontSize: "0.72rem", lineHeight: 1.5, borderTop: "1px solid var(--border-soft)", paddingTop: SPACE.sm, color: "var(--muted)" }}>
              <b style={{ color: "var(--text)" }}>The read:</b> what the position is and what it is made of.{" "}
              <b style={{ color: "var(--text)" }}>Your decision:</b> whether that should change, and to what — written by you at the policy stage, with the cost below in front of you.
            </div>
          </div>
        </Card>
      )}

      {/* The tax path, reachable from the sentence that raises the question.
          Someone who has just been told 41% of their savings is one company
          asks "so what would it cost to fix that" immediately — and the answer
          is the deepest thing this product has. */}
      {conc?.ok && conc.notable && conc.symbol && (
        <CostToReduce concentration={conc} onSetLimit={onSetLimit} />
      )}

      {step?.ok && step.step !== "hold" && (
        <Card>
          <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
            <div style={{ display: "grid", gap: 2, flex: "1 1 260px" }}>
              <div style={TYPE.microLabel}>Next</div>
              <div style={TYPE.bodyStrong}>{step.title}</div>
              <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>{step.why}</div>
            </div>
            {step.cta && onAct && (
              <button
                type="button"
                onClick={() => onAct(step.step)}
                style={{
                  appearance: "none", background: "var(--accent)", color: "#fff",
                  border: "none", borderRadius: 8, padding: "8px 14px",
                  fontSize: "0.82rem", fontWeight: 600, cursor: "pointer", whiteSpace: "nowrap",
                }}
              >
                {step.cta} →
              </button>
            )}
          </div>
        </Card>
      )}

      {step?.ok && step.step === "hold" && (
        <Card>
          <div style={{ display: "grid", gap: 3 }}>
            <div style={{ ...TYPE.bodyStrong, color: "var(--tone-good)" }}>{step.title}</div>
            <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>{step.why}</div>
          </div>
        </Card>
      )}
    </div>
  );
}

function Figure({ label, value, tone }: { label: string; value: string; tone?: "warn" }) {
  return (
    <div style={{ display: "grid", gap: 1 }}>
      <div style={{ ...TYPE.microLabel, fontSize: "0.62rem" }}>{label}</div>
      <div
        style={{
          ...TYPE.numeric, fontSize: "1.02rem", fontWeight: 600,
          color: tone === "warn" ? "var(--tone-warn)" : "var(--text)",
        }}
      >
        {value}
      </div>
    </div>
  );
}
