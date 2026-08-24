"use client";

/**
 * The forward surfaces: scenario, dispersion, analogue.
 *
 * Everything here is one careless label away from becoming a forecast, so the
 * framing is built into the component rather than added as a disclaimer.
 *
 * **Scenario** is arithmetic on numbers the user typed. The heading says "if",
 * every input is theirs, and assets they did not mention are shown as held
 * flat rather than silently zeroed. Its historical analogue sits beneath, so a
 * hypothetical is always next to a fact — a −16% crash scenario reads
 * differently beside a −9.5% worst actual year.
 *
 * **Dispersion** asks for the user's assumed return before it will run. That
 * refusal is the design: the engine removes the historical level and supplies
 * only the shape, so without an assumption there is nothing to put a shape
 * around. It draws a band, never a central line, because the line is the thing
 * people remember and the one thing this cannot give them.
 *
 * **Analogue** leads with distinct episodes rather than matching windows.
 * Ten overlapping views of the 1970s is one observation.
 */

import React from "react";
import {
  findAnalogues,
  getLabConditions,
  getScenarioTemplates,
  runDispersion,
  runScenario,
  type AnalogueResult,
  type DispersionResult,
  type LabAsset,
  type ScenarioResult,
  type ScenarioTemplate,
} from "@/lib/client";
import { TYPE, SPACE } from "@/components/ds/tokens";
import { Card, Caveat, ErrorNote, Stat, pct, signedPct } from "./shared";
import { DispersionBand } from "./LabCharts";

type Mode = "scenario" | "dispersion" | "analogue";

export function ForwardPanel({
  weights,
  assets,
  balanced,
}: {
  weights: Record<string, number>;
  assets: LabAsset[];
  balanced: boolean;
}) {
  const [mode, setMode] = React.useState<Mode>("scenario");

  const fractional = React.useMemo(
    () => Object.fromEntries(
      Object.entries(weights).filter(([, v]) => v > 0).map(([k, v]) => [k, v / 100])
    ),
    [weights]
  );

  if (!balanced) {
    return (
      <Card>
        <div style={TYPE.caption}>Set the weights to 100% before looking forward.</div>
      </Card>
    );
  }

  return (
    <div style={{ display: "grid", gap: SPACE.xl }}>
      <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
        {([
          ["scenario", "If this happens", "You set the returns; the lab computes the consequence"],
          ["dispersion", "How wide", "The spread around a return you assume"],
          ["analogue", "When it happened before", "Stretches in the record that met a condition"],
        ] as [Mode, string, string][]).map(([key, label, gist]) => (
          <button
            key={key}
            type="button"
            onClick={() => setMode(key)}
            title={gist}
            style={{
              appearance: "none",
              background: mode === key ? "var(--accent)" : "transparent",
              color: mode === key ? "#fff" : "var(--text-2)",
              border: `1px solid ${mode === key ? "var(--accent)" : "var(--border)"}`,
              borderRadius: 999, padding: "4px 12px",
              fontSize: "0.74rem", fontWeight: 550, cursor: "pointer",
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {mode === "scenario" && <ScenarioTab weights={fractional} assets={assets} />}
      {mode === "dispersion" && <DispersionTab weights={fractional} />}
      {mode === "analogue" && <AnalogueTab weights={fractional} />}
    </div>
  );
}

function ScenarioTab({ weights, assets }: { weights: Record<string, number>; assets: LabAsset[] }) {
  const [templates, setTemplates] = React.useState<ScenarioTemplate[]>([]);
  const [shocks, setShocks] = React.useState<Record<string, number>>({});
  const [horizon, setHorizon] = React.useState(1);
  const [inflation, setInflation] = React.useState(2);
  const [result, setResult] = React.useState<ScenarioResult | null>(null);
  const [error, setError] = React.useState<any>(null);

  const held = assets.filter((a) => (weights[a.asset_id] ?? 0) > 0);

  React.useEffect(() => {
    getScenarioTemplates().then((r) => setTemplates(r.templates)).catch(() => undefined);
  }, []);

  React.useEffect(() => {
    if (!Object.keys(shocks).length) {
      setResult(null);
      return;
    }
    let cancelled = false;
    runScenario({
      weights,
      shocks: Object.fromEntries(Object.entries(shocks).map(([k, v]) => [k, v / 100])),
      horizon_years: horizon,
      inflation: inflation / 100,
      rates_are_annualised: horizon > 1,
    })
      .then((r) => !cancelled && (setResult(r), setError(null)))
      .catch((err) => !cancelled && setError(err));
    return () => { cancelled = true; };
  }, [weights, shocks, horizon, inflation]);

  return (
    <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "minmax(250px, 310px) 1fr" }}>
      <div style={{ display: "grid", gap: SPACE.md, alignContent: "start" }}>
        <Card>
          <div style={{ display: "grid", gap: SPACE.md }}>
            <div style={TYPE.microLabel}>Start from a shape</div>
            <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
              {templates.map((t) => (
                <button
                  key={t.key}
                  type="button"
                  title={t.gist}
                  onClick={() => {
                    setShocks(Object.fromEntries(
                      held.map((a) => [a.asset_id, Math.round((t.shocks[a.asset_id] ?? 0) * 100)])
                    ));
                    setHorizon(t.horizon_years);
                    setInflation(Math.round(t.inflation * 100));
                  }}
                  style={chip}
                >
                  {t.label}
                </button>
              ))}
              <button type="button" onClick={() => setShocks({})} style={{ ...chip, borderStyle: "dashed" }}>
                clear
              </button>
            </div>
            <Caveat>
              Each is roughly a real episode's shape, offered to edit. None is a forecast
              and none carries a probability.
            </Caveat>
          </div>
        </Card>

        <Card>
          <div style={{ display: "grid", gap: SPACE.md }}>
            <div style={TYPE.microLabel}>Your assumptions</div>
            {held.map((asset) => (
              <label key={asset.asset_id} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                <span style={{ ...TYPE.body, flex: 1 }}>{asset.label}</span>
                <span style={{ display: "flex", alignItems: "center", gap: 3 }}>
                  <input
                    type="number"
                    value={shocks[asset.asset_id] ?? ""}
                    placeholder="0"
                    step={1}
                    onChange={(e) => {
                      const v = e.target.value;
                      setShocks((prev) => {
                        const next = { ...prev };
                        if (v === "") delete next[asset.asset_id];
                        else next[asset.asset_id] = Number(v);
                        return next;
                      });
                    }}
                    style={numberInput}
                    aria-label={`${asset.label} return`}
                  />
                  <span style={TYPE.caption}>%</span>
                </span>
              </label>
            ))}
            <div style={{ borderTop: "1px solid var(--border-soft)", paddingTop: SPACE.md, display: "grid", gap: SPACE.sm }}>
              <label style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ ...TYPE.body, flex: 1 }}>Over</span>
                <span style={{ display: "flex", alignItems: "center", gap: 3 }}>
                  <input type="number" min={1} max={30} value={horizon}
                    onChange={(e) => setHorizon(Math.max(1, Number(e.target.value) || 1))}
                    style={numberInput} aria-label="Horizon in years" />
                  <span style={TYPE.caption}>years</span>
                </span>
              </label>
              <label style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span style={{ ...TYPE.body, flex: 1 }}>Inflation</span>
                <span style={{ display: "flex", alignItems: "center", gap: 3 }}>
                  <input type="number" value={inflation} step={0.5}
                    onChange={(e) => setInflation(Number(e.target.value) || 0)}
                    style={numberInput} aria-label="Annual inflation" />
                  <span style={TYPE.caption}>%</span>
                </span>
              </label>
              <div style={TYPE.caption}>
                {horizon > 1 ? "Returns read as annual rates." : "Returns read as the whole-period move."}
              </div>
            </div>
          </div>
        </Card>
      </div>

      <div style={{ display: "grid", gap: SPACE.xl, alignContent: "start" }}>
        {error ? (
          <ErrorNote detail={error} />
        ) : !result ? (
          <Card>
            <div style={TYPE.caption}>Set a return, or pick a shape, to see what it would do.</div>
          </Card>
        ) : (
          <>
            <Card>
              <div style={{ display: "grid", gap: SPACE.md }}>
                <div style={TYPE.cardTitle}>
                  If that happens over {result.horizon_years} year{result.horizon_years > 1 ? "s" : ""}
                </div>
                <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(115px, 1fr))" }}>
                  <Stat label="Nominal" value={signedPct(result.nominal_return, 1)}
                    tone={result.nominal_return >= 0 ? "good" : "bad"} />
                  <Stat label="After inflation"
                    value={result.real_return === null ? "—" : signedPct(result.real_return, 1)}
                    tone={(result.real_return ?? 0) >= 0 ? "good" : "bad"} />
                  <Stat label="Per year" value={signedPct(result.annualised_nominal, 2)} hint="nominal" />
                </div>
                <Caveat>{result.what_this_is}</Caveat>
              </div>
            </Card>

            <Card>
              <div style={{ display: "grid", gap: SPACE.md }}>
                <div style={TYPE.microLabel}>Where it comes from</div>
                {result.legs.map((leg) => (
                  <div key={leg.asset_id} style={{ display: "grid", gap: 3 }}>
                    <div style={{ display: "flex", justifyContent: "space-between", ...TYPE.caption }}>
                      <span style={{ color: "var(--text-2)" }}>
                        {leg.label} · {pct(leg.weight, 0)}
                        {leg.assumed_flat && <span style={{ color: "var(--tone-warn)" }}> · held flat</span>}
                      </span>
                      <span style={{ ...TYPE.numeric, color: leg.contribution >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                        {signedPct(leg.contribution, 2)}
                      </span>
                    </div>
                    <div style={{ position: "relative", height: 6, background: "var(--card2)", borderRadius: 3 }}>
                      <div style={{ position: "absolute", top: 0, bottom: 0, left: "50%", width: 1, background: "var(--border-strong)" }} />
                      <div style={{
                        position: "absolute", top: 0, bottom: 0,
                        left: leg.contribution >= 0 ? "50%" : `${50 - Math.min(50, Math.abs(leg.contribution) * 180)}%`,
                        width: `${Math.min(50, Math.abs(leg.contribution) * 180)}%`,
                        background: leg.contribution >= 0 ? "#16a34a" : "#c2410c",
                        opacity: 0.75, borderRadius: 3,
                      }} />
                    </div>
                  </div>
                ))}
                {result.assumed_flat.length > 0 && (
                  <Caveat>
                    Nothing was assumed for {result.assumed_flat.length} holding
                    {result.assumed_flat.length > 1 ? "s" : ""}, so they are held flat — a
                    scenario you have not described rather than one where they do nothing.
                  </Caveat>
                )}
              </div>
            </Card>

            {result.historical_analogue?.ok && result.historical_analogue.worst && (
              <Card>
                <div style={{ display: "grid", gap: SPACE.md }}>
                  <div style={TYPE.cardTitle}>Beside what actually happened</div>
                  <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "1fr 1fr" }}>
                    <Stat label={`Worst actual ${result.historical_analogue.months}mo`}
                      value={signedPct(result.historical_analogue.worst.return, 1)} tone="bad"
                      hint={`${result.historical_analogue.worst.first_month}–${result.historical_analogue.worst.last_month}`} />
                    <Stat label="Your scenario" value={signedPct(result.nominal_return, 1)}
                      tone={result.nominal_return >= 0 ? "good" : "bad"} />
                  </div>
                  <Caveat>{result.historical_analogue.note}</Caveat>
                </div>
              </Card>
            )}
            {result.historical_analogue && !result.historical_analogue.ok && (
              <Caveat>{result.historical_analogue.detail}</Caveat>
            )}

            <Card>
              <div style={{ display: "grid", gap: SPACE.sm }}>
                <div style={TYPE.microLabel}>What this deliberately does not do</div>
                {result.refusals.map((r) => <Caveat key={r}>{r}</Caveat>)}
              </div>
            </Card>
          </>
        )}
      </div>
    </div>
  );
}

function DispersionTab({ weights }: { weights: Record<string, number> }) {
  const [assumed, setAssumed] = React.useState<string>("");
  const [horizon, setHorizon] = React.useState(10);
  const [result, setResult] = React.useState<DispersionResult | null>(null);
  const [error, setError] = React.useState<any>(null);
  const [busy, setBusy] = React.useState(false);

  const run = async () => {
    const value = Number(assumed);
    if (!assumed || Number.isNaN(value)) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await runDispersion({ weights, assumed_annual_return: value / 100, horizon_years: horizon }));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: "grid", gap: SPACE.xl }}>
      <Card>
        <div style={{ display: "grid", gap: SPACE.md }}>
          <div style={TYPE.cardTitle}>What return are you assuming?</div>
          <div style={{ ...TYPE.body, color: "var(--text-2)", maxWidth: "62ch" }}>
            This has no view on where the middle lands — it removes the historical level
            and supplies only the shape around whatever you assume. So it needs your
            number before it can do anything.
          </div>
          <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
            <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
              <input type="number" value={assumed} step={0.5} placeholder="5"
                onChange={(e) => setAssumed(e.target.value)}
                style={{ ...numberInput, width: 74 }} aria-label="Assumed annual return" />
              <span style={TYPE.caption}>% a year, over</span>
            </span>
            <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
              <input type="number" min={1} max={30} value={horizon}
                onChange={(e) => setHorizon(Math.max(1, Number(e.target.value) || 1))}
                style={{ ...numberInput, width: 62 }} aria-label="Horizon in years" />
              <span style={TYPE.caption}>years</span>
            </span>
            <button type="button" onClick={run} disabled={!assumed || busy}
              style={{
                appearance: "none", background: "var(--accent)", color: "#fff",
                border: "none", borderRadius: 7, padding: "6px 13px",
                fontSize: "0.76rem", fontWeight: 600,
                cursor: assumed && !busy ? "pointer" : "not-allowed",
                opacity: assumed && !busy ? 1 : 0.5,
              }}>
              {busy ? "Resampling…" : "Show the spread"}
            </button>
          </div>
        </div>
      </Card>

      {error && <ErrorNote detail={error} />}

      {result?.ok && (
        <>
          <DispersionBand result={result} />
          <Card>
            <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(125px, 1fr))" }}>
              <Stat label="Deepest fall, typical path" value={signedPct(result.worst_drawdown.p50, 0)} tone="bad" />
              <Stat label="Deepest fall, rough path" value={signedPct(result.worst_drawdown.p05, 0)} tone="bad" hint="one path in twenty" />
              <Stat label="Ended below start" value={pct(result.share_below_start, 1)} hint="of resampled paths" />
              <Stat label="Resampled from" value={`${result.method.resampled_from.months}mo`} hint={`${result.method.resampled_from.blocks} blocks`} />
            </div>
          </Card>
          <Card>
            <div style={{ display: "grid", gap: SPACE.sm }}>
              <div style={TYPE.microLabel}>How to read this</div>
              {result.refusals.map((r) => <Caveat key={r}>{r}</Caveat>)}
              <Caveat>{result.cannot_draw}</Caveat>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}

function AnalogueTab({ weights }: { weights: Record<string, number> }) {
  const [conditions, setConditions] = React.useState<any[]>([]);
  const [selected, setSelected] = React.useState("high_inflation");
  const [windowYears, setWindowYears] = React.useState(10);
  const [result, setResult] = React.useState<AnalogueResult | null>(null);
  const [error, setError] = React.useState<any>(null);

  React.useEffect(() => {
    getLabConditions().then((r) => setConditions(r.conditions)).catch(() => undefined);
  }, []);

  React.useEffect(() => {
    const condition = conditions.find((c) => c.key === selected);
    if (!condition) return;
    let cancelled = false;
    findAnalogues({
      weights, field: condition.field, operator: condition.operator,
      threshold: condition.threshold, window_years: windowYears,
    })
      .then((r) => !cancelled && (setResult(r), setError(null)))
      .catch((err) => !cancelled && setError(err));
    return () => { cancelled = true; };
  }, [weights, conditions, selected, windowYears]);

  return (
    <div style={{ display: "grid", gap: SPACE.xl }}>
      <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
        <select value={selected} onChange={(e) => setSelected(e.target.value)} style={selectStyle}>
          {conditions.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
        </select>
        <span style={{ display: "flex", alignItems: "center", gap: 4 }}>
          <span style={TYPE.caption}>over</span>
          <input type="number" min={1} max={40} value={windowYears}
            onChange={(e) => setWindowYears(Math.max(1, Number(e.target.value) || 1))}
            style={{ ...numberInput, width: 58 }} aria-label="Window length in years" />
          <span style={TYPE.caption}>year stretches</span>
        </span>
      </div>

      {error && <ErrorNote detail={error} />}

      {result?.ok && (
        <>
          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(115px, 1fr))" }}>
                <Stat label="Distinct episodes" value={result.distinct_episodes} hint="what actually counts" />
                <Stat label="Matching windows" value={result.match_count} hint="overlapping" />
                {result.summary && (
                  <>
                    <Stat label="Worst" value={signedPct(result.summary.worst_annualised, 1)} tone="bad" hint="per year" />
                    <Stat label="Median" value={signedPct(result.summary.median_annualised, 1)} hint="per year" />
                  </>
                )}
              </div>
              <Caveat>{result.independence_note}</Caveat>
              <Caveat>
                Searched {result.searched.first_year}–{result.searched.last_year}. That span is set by
                the shortest-lived holding in your mix, not by the record.
              </Caveat>
            </div>
          </Card>

          {result.matches.length > 0 && (
            <Card>
              <div style={{ display: "grid", gap: SPACE.sm }}>
                <div style={TYPE.microLabel}>The stretches themselves</div>
                {result.matches.slice(0, 12).map((m) => (
                  <div key={`${m.first_year}-${m.last_year}`}
                    style={{ display: "flex", justifyContent: "space-between", ...TYPE.caption }}>
                    <span style={{ ...TYPE.numeric, color: "var(--text-2)" }}>{m.first_year}–{m.last_year}</span>
                    <span style={TYPE.numeric}>
                      condition {pct(m.condition_average, 1)}
                      <span style={{ marginLeft: 12, color: m.annualised >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                        {signedPct(m.annualised, 2)}/yr
                      </span>
                    </span>
                  </div>
                ))}
                {result.matches.length > 12 && (
                  <div style={TYPE.caption}>and {result.matches.length - 12} more overlapping windows</div>
                )}
              </div>
            </Card>
          )}

          <Caveat>{result.what_this_is}</Caveat>
        </>
      )}
    </div>
  );
}

const chip: React.CSSProperties = {
  appearance: "none", background: "transparent",
  border: "1px solid var(--border)", borderRadius: 999,
  padding: "3px 9px", fontSize: "0.68rem",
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
