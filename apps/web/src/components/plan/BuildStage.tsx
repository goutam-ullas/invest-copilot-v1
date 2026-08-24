"use client";

/**
 * Stage three: move the sleeves and watch where it lands.
 *
 * The frontier ships seven points, and anyone looking at them immediately
 * wants what sits between and around them. This is that surface: six sliders,
 * and the mix plotted against the researched curve so you can see whether you
 * have wandered off it or found a spot on it nobody happened to publish.
 *
 * Two honesty properties do most of the work here, and both are visible on
 * screen rather than buried in a footnote.
 *
 * **The modern column is empty for a mix nobody ran.** Those figures come from
 * running the actual sleeve instruments with real turnover and cost, at seven
 * points. This mix has no such run, and interpolating between neighbours would
 * put an unmeasured number beside measured ones. The neighbours are shown with
 * their real figures either side, so the gap is a visible absence rather than
 * a silent one.
 *
 * **The century layer cannot see gold.** Its proxy has three legs, and gold,
 * commodities and cash share the third — no gold series reaches back to 1870.
 * So moving weight between those three changes nothing in the century numbers
 * and a great deal in reality. The screen says so, next to the sliders that
 * do it.
 *
 * Nothing here scores or ranks a mix, and there is no optimise button. The
 * numbers are consequences of what you set.
 */

import React from "react";
import {
  evaluateCustomMix,
  getFrontier,
  getFrontierScatter,
  type Frontier,
  type ScatterPoint,
} from "@/lib/client";
import { TYPE, SPACE } from "@/components/ds/tokens";
import { Card, Caveat, ErrorNote, SectionHeading, Stat, pct, signedPct } from "./shared";
import { FrontierScatter, LAYER_COLOUR } from "./FrontierCharts";
import { SLEEVE_COLOURS, SleeveBar } from "./FrontierStage";
import { primaryButton } from "./PositionStage";

const SLEEVES = [
  "global_equity",
  "nominal_bonds",
  "inflation_linked_bonds",
  "gold",
  "broad_commodities",
  "cash",
] as const;

/** Sleeves the century proxy folds into one leg. Flagged at the slider, not
 *  in a footnote, because that is where the misconception forms. */
const PROXY_BLIND = new Set(["gold", "broad_commodities", "cash"]);

export function BuildStage({
  seedPoint,
  onUseMix,
  onNext,
}: {
  seedPoint?: string | null;
  onUseMix: (sleeves: Record<string, number>) => void;
  onNext: () => void;
}) {
  const [frontier, setFrontier] = React.useState<Frontier | null>(null);
  const [scatter, setScatter] = React.useState<{ modern: ScatterPoint[]; deep: ScatterPoint[]; axes: any } | null>(null);
  const [weights, setWeights] = React.useState<Record<string, number> | null>(null);
  const [result, setResult] = React.useState<any>(null);
  const [error, setError] = React.useState<any>(null);

  React.useEffect(() => {
    let cancelled = false;
    Promise.all([getFrontier(), getFrontierScatter()])
      .then(([f, s]) => {
        if (cancelled) return;
        setFrontier(f);
        setScatter(s);
        const seed = f.points.find((p) => p.point === (seedPoint ?? "R10")) ?? f.points[3];
        setWeights(
          Object.fromEntries(SLEEVES.map((k) => [k, Math.round((seed.sleeves[k] ?? 0) * 100)]))
        );
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [seedPoint]);

  const total = weights ? SLEEVES.reduce((sum, k) => sum + (weights[k] ?? 0), 0) : 0;
  const balanced = total === 100;

  React.useEffect(() => {
    if (!weights || !balanced) return;
    let cancelled = false;
    const fractional = Object.fromEntries(SLEEVES.map((k) => [k, (weights[k] ?? 0) / 100]));
    evaluateCustomMix({ sleeves: fractional, label: "Your mix" })
      .then((res) => !cancelled && (setResult(res), setError(null)))
      .catch((err) => !cancelled && setError(err));
    return () => {
      cancelled = true;
    };
  }, [weights, balanced]);

  if (!frontier || !weights) return <div style={{ ...TYPE.caption, padding: 40 }}>Loading…</div>;

  const custom = result?.deep_history?.ok
    ? {
        label: "Your mix",
        volatility: result.deep_history.volatility,
        annualised_return: result.deep_history.annualised_return,
      }
    : null;

  return (
    <div style={{ display: "grid", gap: SPACE.xl }}>
      <SectionHeading
        eyebrow="Stage three"
        title="Build your own"
        lede="Move the sleeves and watch where the mix lands against the researched curve. Nothing here scores it, and there is no optimise button — the numbers are consequences of what you set."
      />

      {scatter && (
        <FrontierScatter
          modern={scatter.modern}
          deep={scatter.deep}
          custom={custom}
          note={
            "Your mix appears on the century panel only. It has no modern figures because " +
            "nobody ran it on the sleeve instruments, and drawing an interpolated point " +
            "beside measured ones would be inventing evidence."
          }
        />
      )}

      <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))" }}>
        <Card>
          <div style={{ display: "grid", gap: SPACE.xl }}>
            {SLEEVES.map((key) => {
              const label = frontier.sleeves.find((s) => s.key === key)?.label ?? key;
              return (
                <label key={key} style={{ display: "grid", gap: 5 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
                    <span style={{ display: "flex", alignItems: "center", gap: 7, ...TYPE.body }}>
                      <span
                        aria-hidden
                        style={{ width: 8, height: 8, borderRadius: 2, background: SLEEVE_COLOURS[key] }}
                      />
                      {label}
                      {PROXY_BLIND.has(key) && (
                        <span
                          title="The century layer folds gold, commodities and cash into one leg — moving weight between them changes nothing in those figures."
                          style={{ ...TYPE.caption, cursor: "help" }}
                        >
                          ˙
                        </span>
                      )}
                    </span>
                    <span style={{ ...TYPE.bodyStrong, ...TYPE.numeric }}>{weights[key] ?? 0}%</span>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    step={1}
                    value={weights[key] ?? 0}
                    onChange={(e) => setWeights((prev) => ({ ...prev!, [key]: Number(e.target.value) }))}
                    style={{ width: "100%", accentColor: SLEEVE_COLOURS[key] }}
                  />
                </label>
              );
            })}

            <div style={{ display: "grid", gap: SPACE.sm }}>
              <SleeveBar
                sleeves={Object.fromEntries(SLEEVES.map((k) => [k, (weights[k] ?? 0) / 100]))}
                order={frontier.sleeves}
                height={9}
              />
              <div
                style={{
                  ...TYPE.caption,
                  ...TYPE.numeric,
                  color: balanced ? "var(--muted)" : "var(--tone-warn)",
                }}
              >
                {balanced ? "Adds to 100%" : `Adds to ${total}% — adjust to 100% to see the outcome`}
              </div>
              <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
                {frontier.points.map((p) => (
                  <button
                    key={p.point}
                    type="button"
                    onClick={() =>
                      setWeights(Object.fromEntries(SLEEVES.map((k) => [k, Math.round((p.sleeves[k] ?? 0) * 100)])))
                    }
                    style={{
                      appearance: "none", background: "transparent", border: "1px solid var(--border)",
                      borderRadius: 999, padding: "3px 9px", fontSize: "0.68rem",
                      color: "var(--text-2)", cursor: "pointer", fontVariantNumeric: "tabular-nums",
                    }}
                  >
                    {p.point}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </Card>

        <Card>
          <div style={{ display: "grid", gap: SPACE.xl, alignContent: "start" }}>
            <div style={TYPE.microLabel}>What this mix would have lived through</div>
            {!balanced ? (
              <div style={TYPE.caption}>Set the sleeves to 100% to see the record.</div>
            ) : error ? (
              <ErrorNote detail={error} />
            ) : result?.deep_history?.ok ? (
              <>
                <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "1fr 1fr" }}>
                  <Stat label="Return per year" value={signedPct(result.deep_history.annualised_return, 2)} hint="real, century" />
                  <Stat label="Year-to-year swing" value={pct(result.deep_history.volatility, 1)} />
                  <Stat
                    label="Deepest real fall"
                    value={signedPct(result.deep_history.drawdown.max_drawdown, 0)}
                    tone="bad"
                    hint={
                      result.deep_history.drawdown.recovered
                        ? `${result.deep_history.drawdown.years_to_recover} years back to even`
                        : "never recovered in this record"
                    }
                  />
                  <Stat
                    label="Modern figures"
                    value="not measured"
                    hint="this mix was never run"
                  />
                </div>

                <div style={{ display: "grid", gap: SPACE.sm }}>
                  <div style={TYPE.microLabel}>Nearest researched points</div>
                  {result.nearest_points.map((n: any) => (
                    <div key={n.point} style={{ display: "flex", justifyContent: "space-between", ...TYPE.caption }}>
                      <span style={{ color: "var(--text-2)" }}>
                        {n.point} · {pct(n.equity_share, 0)} equity
                      </span>
                      <span style={TYPE.numeric}>
                        {n.modern ? `${signedPct(n.modern.annualised_return, 2)} modern` : "—"}
                      </span>
                    </div>
                  ))}
                </div>

                <Caveat>{result.modern_absence_reason}</Caveat>
                <Caveat>{result.proxy_note}</Caveat>
              </>
            ) : (
              <div style={TYPE.caption}>…</div>
            )}
          </div>
        </Card>
      </div>

      <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
        <button
          type="button"
          onClick={onNext}
          style={primaryButton}
        >
          Choose your target →
        </button>
        <span style={TYPE.caption}>
          A target is committed on the next screen, with the reason for it.
        </span>
      </div>
    </div>
  );
}
