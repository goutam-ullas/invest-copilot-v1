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
import { getNextStep, getTrueConcentration, type NextStep, type TaxCostMap, type TrueConcentration } from "@/lib/client";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { CostToReduce } from "./CostToReduce";
import { Card, pct } from "./shared";
import { BuildBar, Swatch } from "@/components/charts/Bars";

export function PositionHeadline({
  onAct,
  onSetLimit,
  onTaxMapReady,
  onTaxMapLoaded,
  taxMapOnly = false,
}: {
  onAct?: (step: NextStep["step"]) => void;
  onSetLimit?: (weight: number) => void;
  onTaxMapReady?: () => void;
  onTaxMapLoaded?: (map: TaxCostMap) => void;
  taxMapOnly?: boolean;
}) {
  const [conc, setConc] = React.useState<TrueConcentration | null>(null);
  const [step, setStep] = React.useState<NextStep | null>(null);
  const [loadingConc, setLoadingConc] = React.useState(true);

  React.useEffect(() => {
    let cancelled = false;
    getTrueConcentration()
      .then((r) => !cancelled && r?.ok && setConc(r))
      .catch(() => undefined)
      .finally(() => !cancelled && setLoadingConc(false));
    if (!taxMapOnly) {
      getNextStep()
        .then((r) => !cancelled && r?.ok && setStep(r))
        .catch(() => undefined);
    }
    return () => { cancelled = true; };
  }, [taxMapOnly]);

  if (taxMapOnly && loadingConc) {
    return (
      <Card>
        <div style={{ display: "grid", gap: SPACE.sm }}>
          <div style={TYPE.cardTitle}>Tax-cost map</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.55 }}>Finding the concentrated holding and its mapped lots...</div>
        </div>
      </Card>
    );
  }

  if (!conc?.ok && !step?.ok) return null;

  const understated = conc?.ok && (conc.understated_by ?? 0) > 0.005;

  return (
    <div style={{ display: "grid", gap: SPACE.md }}>
      {conc?.ok && conc.notable && !taxMapOnly && (
        <Card
          style={{
            borderColor: understated ? "var(--tone-warn-border)" : "var(--border)",
            background: understated ? "var(--tone-warn-bg)" : undefined,
          }}
        >
          <div style={{ display: "grid", gap: SPACE.sm }}>
            <div style={TYPE.microLabel}>Exposure breakdown</div>
            <div style={{ ...TYPE.bodyStrong, fontSize: "1.02rem", lineHeight: 1.5 }}>
              How {conc.symbol ?? "this company"} reaches {pct(conc.combined_weight ?? conc.broker_weight, 1)} of the portfolio.
            </div>

            {/* The parts add up on one 0–100% track (the landing draws the same
                bar). A fund look-through that could not be read is absent from
                the bar, not drawn at zero: the caption below says so. */}
            {(() => {
              const broker = conc.broker_weight ?? 0;
              const unvested = (conc.unvested_value ?? 0) > 0 ? Math.max(0, (conc.true_weight ?? broker) - broker) : 0;
              const funds = conc.lookthrough_available && conc.via_funds_weight != null ? Math.max(0, conc.via_funds_weight) : null;
              const parts = [
                { label: "Broker shows", pct: broker * 100, swatch: "var(--accent)" },
                ...(unvested > 0 ? [{ label: "Unvested grants", pct: unvested * 100, swatch: "var(--tone-warn)" }] : []),
                ...(funds != null && funds > 0 ? [{ label: "Through your funds", pct: funds * 100, swatch: "var(--bars-warn-soft)" }] : []),
              ];
              return (
                <div style={{ display: "grid", gap: SPACE.sm, borderTop: "1px solid var(--border-soft)", paddingTop: SPACE.sm }}>
                  <BuildBar
                    parts={parts}
                    total={pct(conc.combined_weight, 1)}
                    label={`${conc.symbol ?? "This company"}: ${parts.map((p) => `${p.label} ${p.pct.toFixed(1)}%`).join(", ")}, ${pct(conc.combined_weight, 1)} all in`}
                  />
                  <div style={{ display: "flex", gap: SPACE.xl, flexWrap: "wrap" }}>
                    <Figure label="Broker shows" value={pct(conc.broker_weight, 1)} swatch="var(--accent)" />
                    {unvested > 0 && (
                      <Figure label="Unvested grants" value={`+${pct(unvested, 1)}`} swatch="var(--tone-warn)" />
                    )}
                    {funds != null && (
                      <Figure label="Through your funds" value={`+${pct(funds, 1)}`} swatch="var(--bars-warn-soft)" />
                    )}
                    <Figure label="All in" value={pct(conc.combined_weight, 1)} tone="warn" />
                  </div>
                </div>
              );
            })()}

            {/* One line in secondary ink; how it is counted folds beneath (legibility pass 1). */}
            <div style={{ ...TYPE.caption, lineHeight: 1.5 }}>
              {conc.lookthrough_status === "no_funds"
                ? <>No fund look-through is added because this portfolio&apos;s largest single-company exposure comes from direct holdings and grants.</>
                : !conc.lookthrough_available
                ? <>Fund holdings could not be read for this portfolio, so nothing is counted for them: unknown, not zero.</>
                : <>Broker value, plus unvested grants you entered, plus what your funds hold of the same company.</>}
            </div>
            <details style={{ ...TYPE.caption, lineHeight: 1.5 }}>
              <summary style={{ cursor: "pointer", listStyle: "none", color: "var(--accent-text, var(--accent))", fontWeight: 600 }}>▸ how this is counted</summary>
              <div style={{ marginTop: 6 }}>{conc.basis}</div>
              {/* The read and the decision, kept apart on the surface the way they
                  are in the product: these are the figures; what to make of them
                  is written by the person, at the policy stage. */}
              <div data-testid="read-vs-decision" style={{ marginTop: 6, borderTop: "1px solid var(--border-soft)", paddingTop: SPACE.sm }}>
                <b style={{ color: "var(--text)" }}>The read:</b> what the position is and what it is made of.{" "}
                <b style={{ color: "var(--text)" }}>Your decision:</b> whether that should change, and to what — written by you at the policy stage, with the cost below in front of you.
              </div>
            </details>
          </div>
        </Card>
      )}

      {/* The tax path, reachable from the sentence that raises the question.
          Someone who has just been told 41% of their savings is one company
          asks "so what would it cost to fix that" immediately — and the answer
          is the deepest thing this product has. */}
      {conc?.ok && conc.notable && conc.symbol && (
        <CostToReduce concentration={conc} onSetLimit={onSetLimit} onReady={onTaxMapReady} onMapLoaded={onTaxMapLoaded} />
      )}

      {step?.ok && step.step !== "hold" && !taxMapOnly && (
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

      {step?.ok && step.step === "hold" && !taxMapOnly && (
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

function Figure({ label, value, tone, swatch }: { label: string; value: string; tone?: "warn"; swatch?: string }) {
  return (
    <div style={{ display: "grid", gap: 1 }}>
      <div style={{ ...TYPE.microLabel, fontSize: "0.62rem" }}>{swatch ? <Swatch color={swatch} /> : null}{label}</div>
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
