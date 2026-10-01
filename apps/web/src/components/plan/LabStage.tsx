"use client";

/**
 * The strategy lab.
 *
 * Eleven asset classes, any weights, and the measurements a portfolio
 * decision actually turns on: compound return, volatility, Sharpe, the
 * deepest fall and how long it took to come back — plus what the mix did
 * through named stretches that really happened.
 *
 * The most important element on this screen is the window banner, and it sits
 * at the top rather than in a footnote. Every backtesting tool will happily
 * measure a mix over whatever period its holdings happen to share and print
 * the result to two decimals. Adding one short series silently truncates
 * everything: put managed futures into a portfolio of decade-long holdings and
 * the whole thing is measured over about a year, which produces a Sharpe near
 * 1.6 that means nothing at all. So the banner says how long the window is,
 * what is limiting it, and whether the numbers below can carry weight — and
 * under a year the annualised figures are not shown at all.
 *
 * Nothing here optimises, scores or ranks. The presets are researched starting
 * points; what happens after you move a slider is yours.
 */

import React from "react";
import {
  getLabAssets,
  getLabCenturyView,
  getLabPresets,
  getLabShelf,
  getPositionSeed,
  runLabBacktest,
  type CenturyView,
  type LabAsset,
  type LabBacktest,
  type PositionSeed,
  type SavedMix,
} from "@/lib/client";
import { TYPE, SPACE } from "@/components/ds/tokens";
import { Card, Caveat, ErrorNote, Stat, pct, signedPct } from "./shared";
import { GrowthCurve, StressBars } from "./LabCharts";
import { ForwardPanel } from "./ForwardPanel";
import { LabShelf } from "./LabShelf";
import { OverlayDial, OverlayEvidence, useOverlay } from "./OverlayDial";
import { primaryButton } from "./shared";

const FAMILY_COLOUR: Record<string, string> = {
  Equity: "var(--accent)",
  Bonds: "var(--tone-good)",
  "Real assets": "var(--tone-warn)",
  Alternatives: "var(--tone-alt)",
  Cash: "var(--muted)",
};

const CONFIDENCE_COPY: Record<string, { tone: "good" | "warn" | "bad"; label: string }> = {
  reportable: { tone: "good", label: "Long enough to report" },
  thin: { tone: "warn", label: "Short window — read with care" },
  too_short: { tone: "bad", label: "Too short to annualise" },
};

/** Round fractional weights to whole percents that still sum to 100.
 *
 *  Rounding each weight independently does not preserve the total — the
 *  Balanced preset's six sleeves round to 101 — which left the lab refusing
 *  to run its own presets. Largest-remainder distributes the rounding error
 *  to the weights that lost the most to it.
 */
function toWholePercents(weights: Record<string, number>): Record<string, number> {
  const entries = Object.entries(weights).filter(([, v]) => v > 0);
  if (!entries.length) return {};
  const scaled = entries.map(([key, value]) => {
    const exact = value * 100;
    const floor = Math.floor(exact);
    return { key, floor, remainder: exact - floor };
  });
  let deficit = 100 - scaled.reduce((sum, e) => sum + e.floor, 0);
  scaled.sort((a, b) => b.remainder - a.remainder);
  for (let i = 0; deficit > 0 && i < scaled.length; i += 1, deficit -= 1) {
    scaled[i].floor += 1;
  }
  return Object.fromEntries(scaled.map((e) => [e.key, e.floor]));
}

type Horizon = "instruments" | "century" | "forward";
type TargetMode = "keep" | "preset" | "custom" | null;

/** The account prompt, at the save rather than at a wall.
 *
 *  Nothing above it is withheld — every number on this screen was computed for
 *  a visitor with no account, and nothing costs anything during beta. This
 *  appears only once there is a mix worth keeping, and says what an account
 *  does rather than what it unlocks, because during beta it unlocks nothing:
 *  it remembers.
 */
function KeepThis({ balanced }: { balanced: boolean }) {
  return (
    <Card>
      <div style={{ padding: 16, display: "grid", gap: 10 }}>
        <div style={TYPE.cardTitle}>Keep this mix</div>
        <div style={{ ...TYPE.caption, lineHeight: 1.6, maxWidth: "46ch" }}>
          {balanced
            ? "This mix exists only in this tab. A free account keeps it, so you can come back to it, put it beside another one, and see what changed."
            : "Set the weights to 100% and you can keep this mix — a free account remembers it between visits."}
        </div>
        <a
          href="/signup"
          style={{
            justifySelf: "start", fontSize: "0.8rem", fontWeight: 600,
            color: "var(--accent)", textDecoration: "none",
          }}
        >
          Keep this — free account →
        </a>
      </div>
    </Card>
  );
}

export function LabStage({
  seedPoint,
  planId,
  onNext,
  onFreeze,
  anonymous = false,
  currency,
  decisionSymbol,
  decisionCurrentWeight,
  decisionTargetWeight,
}: {
  seedPoint?: string | null;
  planId?: number | null;
  /** The plan's base currency, so the backtest note can say which cash rate it measured against. */
  currency?: string | null;
  onNext: () => void;
  /** Hands the current mix forward so freezing does not mean re-entering it. */
  onFreeze?: (mix: { weights: Record<string, number>; label?: string }) => void;
  /**
   * Rendered for a visitor with no account. Every computation on this screen
   * already works anonymously — the backend serves the lab without a user —
   * so the only difference is the shelf, which is the one thing here that has
   * to be remembered. In place of it, the "keep this" prompt.
   */
  anonymous?: boolean;
  decisionSymbol?: string | null;
  decisionCurrentWeight?: number | null;
  decisionTargetWeight?: number | null;
}) {
  const [assets, setAssets] = React.useState<LabAsset[]>([]);
  const [families, setFamilies] = React.useState<string[]>([]);
  const [notPriced, setNotPriced] = React.useState<Record<string, string>>({});
  const [presets, setPresets] = React.useState<any[]>([]);
  const [weights, setWeights] = React.useState<Record<string, number>>({});
  const [result, setResult] = React.useState<LabBacktest | null>(null);
  const [error, setError] = React.useState<any>(null);
  const [busy, setBusy] = React.useState(false);
  const [horizon, setHorizon] = React.useState<Horizon>("instruments");
  const [century, setCentury] = React.useState<CenturyView | null>(null);
  const [shelf, setShelf] = React.useState<SavedMix[]>([]);
  const [dose, setDose] = React.useState(0);
  const [seed, setSeed] = React.useState<PositionSeed | null>(null);
  const [seeded, setSeeded] = React.useState(false);
  const [targetMode, setTargetMode] = React.useState<TargetMode>(anonymous ? "custom" : null);

  React.useEffect(() => {
    let cancelled = false;
    Promise.all([getLabAssets(), getLabPresets()])
      .then(([a, p]) => {
        if (cancelled) return;
        setAssets(a.assets);
        setFamilies(a.families);
        setNotPriced(a.not_priced);
        setPresets(p.presets);
        const preset = p.presets.find((x: any) => x.point === (seedPoint ?? "R10")) ?? p.presets[3];
        if (preset) {
          setWeights(toWholePercents(preset.weights as Record<string, number>));
        }
      })
      .catch((err) => !cancelled && setError(err));
    if (!anonymous) {
      getLabShelf()
        .then((res) => !cancelled && setShelf(res.mixes))
        .catch(() => undefined);

      // Open on what they actually hold. A researched preset is the right
      // starting point for a visitor with no portfolio; for someone who has
      // one it is a blank slate where the most useful comparison in the
      // product — your mix against the researched ones — should have been.
      // `seedPoint` means they clicked "start from this" on a specific point,
      // which is an explicit choice and must not be overridden.
      if (!seedPoint) {
        getPositionSeed()
          .then((res) => {
            if (cancelled || !res?.ok) return;
            setSeed(res);
            setWeights(toWholePercents(res.weights));
            setSeeded(true);
          })
          .catch(() => undefined);
      }
    }
    return () => {
      cancelled = true;
    };
  }, [seedPoint, anonymous]);

  const total = Object.values(weights).reduce((s, v) => s + v, 0);
  const balanced = Math.round(total) === 100;

  /** Give the shortfall to cash — which is where unallocated money really is. */
  const fillWithCash = React.useCallback(() => {
    setWeights((prev) => {
      const sum = Object.values(prev).reduce((a, b) => a + b, 0);
      const gap = Math.round(100 - sum);
      if (gap <= 0) return prev;
      return { ...prev, cash: (prev.cash ?? 0) + gap };
    });
  }, []);

  /** Keep the shape, change only the size. Largest-remainder so it lands on
   *  exactly 100 rather than 99 or 101 — the same rounding the presets need. */
  const scaleToHundred = React.useCallback(() => {
    setWeights((prev) => {
      const sum = Object.values(prev).reduce((a, b) => a + b, 0);
      if (sum <= 0) return prev;
      return toWholePercents(
        Object.fromEntries(Object.entries(prev).map(([k, v]) => [k, v / sum]))
      );
    });
  }, []);

  // The overlay is a dial on the equity sleeve, not a twelfth asset, so it
  // rides alongside the weights rather than inside them.
  const { overlay, applied } = useOverlay(weights, dose, balanced);

  React.useEffect(() => {
    if (!balanced) return;
    let cancelled = false;
    setBusy(true);
    const fractional = Object.fromEntries(
      Object.entries(weights).filter(([, v]) => v > 0).map(([k, v]) => [k, v / 100])
    );
    runLabBacktest({ weights: fractional, label: "Your mix", include_stress: true, book_currency: currency ?? undefined })
      .then((res) => !cancelled && (setResult(res), setError(null)))
      .catch((err) => !cancelled && setError(err))
      .finally(() => !cancelled && setBusy(false));
    getLabCenturyView({ weights: fractional })
      .then((res) => !cancelled && setCentury(res))
      .catch(() => !cancelled && setCentury(null));
    return () => {
      cancelled = true;
    };
  }, [weights, balanced]);

  if (error && !assets.length) return <ErrorNote detail={error} />;
  if (!assets.length) return <div style={{ ...TYPE.caption, padding: 40 }}>Loading the lab…</div>;

  const byFamily = families
    .map((f) => ({ family: f, items: assets.filter((a) => a.family === f) }))
    .filter((g) => g.items.length);

  const confidence = result ? CONFIDENCE_COPY[result.window.confidence] : null;
  const replacementMode = Boolean(decisionSymbol && decisionTargetWeight != null);
  const decisionDelta = decisionCurrentWeight != null && decisionTargetWeight != null
    ? decisionTargetWeight - decisionCurrentWeight
    : null;
  const decisionChangeKind = decisionDelta != null && decisionDelta > 0.0005
    ? "add"
    : decisionDelta != null && decisionDelta < -0.0005
      ? "trim"
      : "hold";

  // Which family card the overlay belongs in. Read off the overlay's declared
  // base asset, so this stays correct if the catalog moves an asset between
  // families or a future overlay doses something other than equity.
  const overlayFamily = overlay?.ok
    ? assets.find((a) => a.asset_id === overlay.base_asset)?.family ?? null
    : null;

  const freezeWeights = (label: string) => {
    if (!balanced) return;
    onFreeze?.({
      weights: Object.fromEntries(
        Object.entries(weights).filter(([, value]) => value > 0).map(([key, value]) => [key, value / 100])
      ),
      label,
    });
    onNext();
  };

  if (!anonymous && targetMode === null) {
    const balancedPreset = presets.find((preset) => /balanced/i.test(String(preset.name))) ?? presets[3] ?? presets[0];
    return (
      <section className="targetIntentChooser" aria-labelledby="target-intent-title">
        <div className="targetIntentIntro">
          <span>Choose a starting point</span>
          <h2 id="target-intent-title">What should this portfolio hold on purpose?</h2>
          <p>Start with intent. You can inspect the historical evidence and fine-tune every weight after choosing a direction.</p>
        </div>
        <div className="targetIntentOptions">
          <button
            type="button"
            disabled={!seeded || !balanced}
            onClick={() => {
              setTargetMode("keep");
              freezeWeights("Current portfolio mix");
            }}
          >
            <strong>Keep the current mix</strong>
            <span>Record today’s allocation as intentional, then define what should reopen it.</span>
            <small>{seeded ? "Use current weights" : "Preparing current weights…"}</small>
          </button>
          <button
            type="button"
            disabled={!balancedPreset}
            onClick={() => {
              if (balancedPreset) setWeights(toWholePercents(balancedPreset.weights as Record<string, number>));
              setTargetMode("preset");
            }}
          >
            <strong>Start from a researched mix</strong>
            <span>Use a diversified starting point, then adjust it to fit this decision.</span>
            <small>{balancedPreset?.name ?? "Balanced starting point"}</small>
          </button>
          <button type="button" onClick={() => setTargetMode("custom")}>
            <strong>Build a custom target</strong>
            <span>Set the destination sleeve by sleeve when neither starting point fits.</span>
            <small>Open allocation editor</small>
          </button>
        </div>
      </section>
    );
  }

  if (!anonymous && targetMode === "keep") {
    return (
      <section className="targetIntentSelected" aria-label="Selected target">
        <div>
          <span>Target selected</span>
          <strong>Keep the current portfolio mix intentionally</strong>
          <p>The existing allocation is now the destination. Complete the record below with the reason and revisit conditions.</p>
        </div>
        <button type="button" onClick={() => setTargetMode(null)}>Choose a different target</button>
      </section>
    );
  }

  return (
    <div style={{ display: "grid", gap: SPACE.xl }}>
      {/* Only in the app. The public /lab page can explain the tool; inside
          Plan this has to explain where the tool fits in the decision flow. */}
      {!anonymous && (
      <div style={{ display: "grid", gap: SPACE.sm, maxWidth: "64ch" }}>
        <div style={{ ...TYPE.bodyStrong, fontSize: "1.02rem" }}>
          {replacementMode
            ? decisionChangeKind === "add"
              ? `Design the mix that makes adding to ${decisionSymbol} intentional`
              : decisionChangeKind === "trim"
                ? `Design what should replace the ${decisionSymbol} weight you trim`
                : `Design the portfolio around keeping ${decisionSymbol} at this size`
            : "Shape the target Dawo should price"}
        </div>
        <div style={{ ...TYPE.caption, lineHeight: 1.65 }}>
          {replacementMode
            ? decisionChangeKind === "add"
              ? `The single-name target is ${pct(decisionTargetWeight, 0)}, above today's ${pct(decisionCurrentWeight, 0)}. Use the sliders to show what funds the add and whether the whole portfolio still has the balance you want.`
              : decisionChangeKind === "trim"
                ? `The single-name target is ${pct(decisionTargetWeight, 0)}, below today's ${pct(decisionCurrentWeight, 0)}. Use the sliders to define where the freed-up capital should live instead.`
                : `The single-name target is ${pct(decisionTargetWeight, 0)}, roughly today's size. Use the sliders if the real decision is the whole portfolio mix, not the name alone.`
            : "Use this when the decision is the whole portfolio mix. Move the weights to choose the destination; if the problem is one company, use the concentration limit above instead."}
        </div>
        <div style={{ ...TYPE.caption, lineHeight: 1.65 }}>
          When the target is explicit, Dawo can price what getting there would cost, lot by lot, after tax.
        </div>
      </div>
      )}

      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
        {([
          ["instruments", "Last decade", "The actual holdings, after cost"],
          ["century", "Century", "The legs that reach back to 1870"],
          ["forward", "Forward", "Scenarios you define, and the spread around them"],
        ] as [Horizon, string, string][]).map(([key, label, gist]) => (
          <button
            key={key}
            type="button"
            onClick={() => setHorizon(key)}
            title={gist}
            style={{
              appearance: "none",
              background: horizon === key ? "var(--accent)" : "transparent",
              color: horizon === key ? "#fff" : "var(--text-2)",
              border: `1px solid ${horizon === key ? "var(--accent)" : "var(--border)"}`,
              borderRadius: 999, padding: "4px 12px",
              fontSize: "0.74rem", fontWeight: 550, cursor: "pointer",
            }}
          >
            {label}
          </button>
        ))}
        <span style={TYPE.caption}>
          {horizon === "instruments"
            ? "Eleven asset classes, measured on the funds themselves."
            : horizon === "century"
              ? "Your mix on the legs that reach back that far, with what they cannot see named."
              : "Nothing here forecasts. You supply the assumption; the lab supplies the consequence."}
        </span>
      </div>

      {horizon === "instruments" && result && confidence && (
        <Card
          padding="10px 14px"
          style={{
            borderColor:
              confidence.tone === "good" ? "var(--tone-good-border)"
                : confidence.tone === "warn" ? "var(--tone-warn-border)"
                  : "var(--tone-bad-border)",
            background:
              confidence.tone === "good" ? "var(--tone-good-bg-1)"
                : confidence.tone === "warn" ? "var(--tone-warn-bg)"
                  : "var(--tone-bad-bg)",
          }}
        >
          <div style={{ display: "flex", gap: SPACE.xl, alignItems: "baseline", flexWrap: "wrap" }}>
            <span style={{ ...TYPE.bodyStrong, ...TYPE.numeric }}>
              {result.window.first_month} → {result.window.last_month}
            </span>
            <span style={{ ...TYPE.caption, ...TYPE.numeric }}>
              {result.window.months} months ({result.window.years}y)
            </span>
            <span style={TYPE.caption}>
              limited by{" "}
              <strong style={{ color: "var(--text-2)" }}>{result.window.limited_by_label}</strong>
            </span>
            <span
              style={{
                ...TYPE.caption,
                fontWeight: 600,
                color:
                  confidence.tone === "good" ? "var(--tone-good)"
                    : confidence.tone === "warn" ? "var(--tone-warn)"
                      : "var(--tone-bad)",
              }}
            >
              {confidence.label}
            </span>
          </div>
        </Card>
      )}

      <div className="targetMixWorkspace">
        <div className="targetMixEditor">
          {seeded && seed && (
            <Card>
              <div style={{ display: "grid", gap: SPACE.sm }}>
                <div style={{ ...TYPE.microLabel, color: "var(--accent)" }}>Starting from what you hold</div>
                <div style={{ ...TYPE.caption, lineHeight: 1.55 }}>
                  These are your own weights, grouped into asset classes. Move them
                  and compare against the researched points — the presets below are
                  still one click away.
                </div>
                {/* Coverage is the honesty property. A mix that quietly excluded a
                    tenth of someone's money would look identical to one that did
                    not, so the gap is priced and named rather than absorbed. */}
                {!seed.reliable && seed.note && <Caveat>{seed.note}</Caveat>}
                {seed.lines && Object.entries(seed.lines).filter(([, rows]) => rows.length > 1).map(([asset, rows]) => (
                  <div key={asset} data-testid={`class-lines-${asset}`} style={{ ...TYPE.caption, fontSize: "0.72rem", lineHeight: 1.5 }}>
                    {assets.find((a) => a.asset_id === asset)?.label ?? asset} is made of{" "}
                    {rows.map((r) => `${r.symbol} ${pct(r.weight_of_portfolio, 0)}`).join(", ")}
                    {rows.length >= 8 ? ", …" : ""} — a class can be one company in all but name.
                  </div>
                ))}
                {seed.unclassified.length > 0 && (
                  <div style={{ ...TYPE.caption, fontSize: "0.72rem" }}>
                    Not placed in an asset class:{" "}
                    {seed.unclassified.map((u) => u.symbol).join(", ")} —{" "}
                    {pct(1 - seed.coverage, 1)} of the portfolio, left out of these weights.
                  </div>
                )}
              </div>
            </Card>
          )}

          <Card>
            <div style={{ display: "grid", gap: SPACE.md }}>
              <div style={TYPE.microLabel}>Start from</div>
              <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                {presets.map((p) => (
                  <button
                    key={p.point}
                    type="button"
                    title={p.gist ?? undefined}
                    onClick={() => setWeights(toWholePercents(p.weights))}
                    style={chip}
                  >
                    {p.name}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => setWeights({})}
                  style={{ ...chip, borderStyle: "dashed", color: "var(--muted)" }}
                >
                  clear
                </button>
              </div>
            </div>
          </Card>

          {/* Above the sliders, not below them. With eleven asset classes the
              total sat off the bottom of the column, so the one number telling
              you whether the mix is usable — and the two buttons that fix it —
              were the last thing you found rather than the first.

              The old version stated the problem and left you to solve it by
              hand — "Adds to 87% — adjust to 100%" while you hunted for the
              thirteen points. It now names the gap in the direction you think
              in ("13% still to allocate") and offers the two ways out in one
              click each. Neither is magic: cash is where unallocated money
              actually sits, and scaling keeps the shape you built and only
              changes the size. */}
          <Card padding="9px 14px">
            <div style={{ display: "grid", gap: balanced ? 0 : 7 }}>
              <div
                style={{
                  ...TYPE.caption, ...TYPE.numeric,
                  color: balanced ? "var(--tone-good)" : "var(--tone-warn)",
                }}
              >
                {balanced
                  ? "Adds to 100%"
                  : total < 100
                    ? `${Math.round(100 - total)}% still to allocate`
                    : `${Math.round(total - 100)}% over — trim somewhere`}
              </div>

              {!balanced && (
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  {total < 100 && (
                    <button type="button" onClick={fillWithCash} style={fixBtn}>
                      Put the rest in cash
                    </button>
                  )}
                  {total > 0 && (
                    <button type="button" onClick={scaleToHundred} style={fixBtn}>
                      Scale to 100%
                    </button>
                  )}
                </div>
              )}
            </div>
          </Card>

          {byFamily.map((group) => (
            <Card key={group.family}>
              <div style={{ display: "grid", gap: SPACE.md }}>
                <div style={{ ...TYPE.microLabel, color: FAMILY_COLOUR[group.family] ?? "var(--muted)" }}>
                  {group.family}
                </div>
                {group.items.map((asset) => (
                  <AssetSlider
                    key={asset.asset_id}
                    asset={asset}
                    value={weights[asset.asset_id] ?? 0}
                    colour={FAMILY_COLOUR[asset.family] ?? "var(--accent)"}
                    onChange={(v) => setWeights((prev) => ({ ...prev, [asset.asset_id]: v }))}
                  />
                ))}

                {/* An overlay is a dose of one sleeve, so it renders inside
                    that sleeve's card. The family is looked up from the
                    overlay's own base_asset rather than hardcoded, so a second
                    overlay on bonds or commodities lands in the right place
                    without touching this. */}
                {overlay?.ok && overlayFamily === group.family && (
                  <OverlayDial
                    dose={dose}
                    onChange={setDose}
                    overlay={overlay}
                    applied={applied}
                    embedded
                  />
                )}
              </div>
            </Card>
          ))}


          {anonymous ? (
            <KeepThis balanced={balanced} />
          ) : (
            <LabShelf
              mixes={shelf}
              currentWeights={weights}
              planId={planId ?? null}
              onChanged={setShelf}
              onLoad={setWeights}
            />
          )}
        </div>

        <details className="targetAnalysisDisclosure">
          <summary>
            <span>
              <strong>Test this target</strong>
              <small>Historical behavior, difficult periods, rolling outcomes, and forward scenarios</small>
            </span>
            {result && (
              <span className="targetAnalysisSnapshot">
                <b>{result.annualised_return == null ? "—" : signedPct(result.annualised_return, 1)}</b> return
                <b>{signedPct(result.drawdown.max_drawdown, 0)}</b> deepest fall
              </span>
            )}
          </summary>
          <div className="targetAnalysisBody">
          {horizon === "forward" ? (
            <ForwardPanel weights={weights} assets={assets} balanced={balanced} />
          ) : horizon === "century" ? (
            !balanced ? (
              <Card><div style={TYPE.caption}>Set the weights to 100% to see the century view.</div></Card>
            ) : century?.ok ? (
              <>
                <Card>
                  <div style={{ display: "grid", gap: SPACE.md }}>
                    <div style={TYPE.cardTitle}>What something shaped like this lived through</div>
                    <div style={TYPE.caption}>{century.what_this_answers}</div>
                    <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(110px, 1fr))" }}>
                      <Stat label="Return per year" value={signedPct(century.result.annualised_return, 2)} hint="real, 1870–2020" />
                      <Stat label="Volatility" value={pct(century.result.volatility, 1)} />
                      <Stat
                        label="Deepest real fall"
                        value={signedPct(century.result.drawdown.max_drawdown, 0)}
                        tone="bad"
                        hint={
                          century.result.drawdown.recovered
                            ? `${century.result.drawdown.years_to_recover} years back`
                            : "never recovered"
                        }
                      />
                      <Stat
                        label="Worst year"
                        value={signedPct(century.result.worst_year.return, 0)}
                        tone="bad"
                        hint={String(century.result.worst_year.year)}
                      />
                    </div>
                  </div>
                </Card>

                <Card>
                  <div style={{ display: "grid", gap: SPACE.md }}>
                    <div style={TYPE.microLabel}>What this horizon cannot see</div>
                    <div style={{ display: "flex", gap: SPACE.xl, flexWrap: "wrap", ...TYPE.caption }}>
                      {Object.entries(century.proxy).map(([leg, w]) => (
                        <span key={leg} style={TYPE.numeric}>
                          {leg} {pct(w as number, 0)}
                        </span>
                      ))}
                    </div>
                    {century.collapsed.map((c) => (
                      <Caveat key={c.leg}>
                        <strong style={{ color: "var(--text-2)" }}>{c.collapsed.join(", ")}</strong>
                        {" — "}
                        {c.note}
                      </Caveat>
                    ))}
                  </div>
                </Card>

                {century.result.rolling?.length > 0 && (
                  <Card>
                    <div style={{ display: "grid", gap: SPACE.md }}>
                      <div style={TYPE.cardTitle}>Rolling windows, over 150 years</div>
                      <div style={{ overflowX: "auto" }}>
                        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem" }}>
                          <thead>
                            <tr style={{ borderBottom: "1px solid var(--border)" }}>
                              <th scope="col" style={{ ...TYPE.microLabel, textAlign: "left", padding: "6px 10px" }}>Held for</th>
                              <th scope="col" style={rhead}>Windows</th>
                              <th scope="col" style={rhead}>Worst</th>
                              <th scope="col" style={rhead}>Median</th>
                              <th scope="col" style={rhead}>Ended below start</th>
                            </tr>
                          </thead>
                          <tbody>
                            {century.result.rolling.map((r: any) => (
                              <tr key={r.horizon_years} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                                <th scope="row" style={{ textAlign: "left", padding: "7px 10px", ...TYPE.body, fontWeight: 500 }}>
                                  {r.horizon_years} years
                                </th>
                                <td style={rcell}>{r.windows}</td>
                                <td style={{ ...rcell, color: r.worst_annualised < 0 ? "var(--tone-bad)" : undefined }}>
                                  {signedPct(r.worst_annualised, 1)}
                                </td>
                                <td style={rcell}>{signedPct(r.median_annualised, 1)}</td>
                                <td style={rcell}>{pct(r.share_ending_below_start, 0)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </Card>
                )}
              </>
            ) : (
              <Card><div style={TYPE.caption}>…</div></Card>
            )
          ) : !balanced ? (
            <Card><div style={TYPE.caption}>Set the weights to 100% to run the backtest.</div></Card>
          ) : error ? (
            <ErrorNote detail={error} />
          ) : result ? (
            <>
              <Card>
                <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(110px, 1fr))" }}>
                  <Stat
                    label="Return per year"
                    value={result.annualised_return === null ? "not shown" : signedPct(result.annualised_return, 2)}
                    hint={result.annualised_return === null ? "window too short" : undefined}
                  />
                  <Stat label="Volatility" value={result.volatility === null ? "—" : pct(result.volatility, 1)} />
                  <Stat
                    label="Sharpe"
                    value={result.sharpe === null ? "—" : result.sharpe.toFixed(2)}
                    hint="vs overnight cash"
                  />
                  <Stat
                    label="Deepest fall"
                    value={signedPct(result.drawdown.max_drawdown, 1)}
                    tone="bad"
                    hint={result.drawdown.recovered ? `${result.drawdown.months_to_recover} months back` : "not recovered"}
                  />
                  <Stat label="Total growth" value={signedPct(result.total_growth, 1)} hint="over the window" />
                </div>
                {busy && <div style={{ ...TYPE.caption, marginTop: 8 }}>recomputing…</div>}
              </Card>

              <GrowthCurve path={result.monthly_path} drawdown={result.drawdown} />

              {result.stress?.ok && (
                <StressBars episodes={result.stress.episodes} absent={result.stress.absent_from_window} />
              )}

              {result.rolling.length > 0 && (
                <Card>
                  <div style={{ display: "grid", gap: SPACE.md }}>
                    <div style={TYPE.cardTitle}>Rolling windows</div>
                    <div style={{ overflowX: "auto" }}>
                      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem" }}>
                        <thead>
                          <tr style={{ borderBottom: "1px solid var(--border)" }}>
                            <th scope="col" style={{ ...TYPE.microLabel, textAlign: "left", padding: "6px 10px" }}>Held for</th>
                            <th scope="col" style={rhead}>Windows</th>
                            <th scope="col" style={rhead}>Worst</th>
                            <th scope="col" style={rhead}>Median</th>
                            <th scope="col" style={rhead}>Best</th>
                            <th scope="col" style={rhead}>Ended below start</th>
                          </tr>
                        </thead>
                        <tbody>
                          {result.rolling.map((r) => (
                            <tr key={r.horizon_years} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                              <th scope="row" style={{ textAlign: "left", padding: "7px 10px", ...TYPE.body, fontWeight: 500 }}>
                                {r.horizon_years} year{r.horizon_years > 1 ? "s" : ""}
                              </th>
                              <td style={rcell}>{r.windows}</td>
                              <td style={{ ...rcell, color: r.worst_annualised < 0 ? "var(--tone-bad)" : undefined }}>
                                {signedPct(r.worst_annualised, 1)}
                              </td>
                              <td style={rcell}>{signedPct(r.median_annualised, 1)}</td>
                              <td style={rcell}>{signedPct(r.best_annualised, 1)}</td>
                              <td style={rcell}>{pct(r.share_ending_below_start, 0)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </Card>
              )}

              {/* The overlay's own evidence, kept apart from the mix's backtest —
                  the dose is not in the instrument series above and saying so
                  matters more than putting the two in one table. */}
              <OverlayEvidence overlay={overlay} applied={applied} />

              <Card>
                <div style={{ display: "grid", gap: SPACE.md }}>
                  <div style={TYPE.microLabel}>What shapes these numbers</div>
                  {result.notes.map((note) => (
                    <Caveat key={note}>{note}</Caveat>
                  ))}
                  {dose > 0 && (
                    <Caveat>
                      The figures above are the mix <em>without</em> the quality-value
                      overlay — it has no instrument series, so it cannot be inside a
                      backtest run on funds. Its effect is measured separately, in the panel above.
                    </Caveat>
                  )}
                </div>
              </Card>
            </>
          ) : (
            <Card><div style={TYPE.caption}>…</div></Card>
          )}
          </div>
        </details>
      </div>

      <div style={{ display: "flex", gap: SPACE.md, alignItems: "center", flexWrap: "wrap" }}>
        <button
          type="button"
          disabled={!balanced}
          onClick={() => freezeWeights("My mix")}
          style={{ ...primaryButton, opacity: balanced ? 1 : 0.5, cursor: balanced ? "pointer" : "not-allowed" }}
        >
          Use this as my target →
        </button>
      </div>
    </div>
  );
}

function AssetSlider({
  asset,
  value,
  colour,
  onChange,
}: {
  asset: LabAsset;
  value: number;
  colour: string;
  onChange: (v: number) => void;
}) {
  const short = asset.observations < 36;
  return (
    <label style={{ display: "grid", gap: 4 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
        <span style={{ ...TYPE.body, display: "flex", alignItems: "center", gap: 6 }}>
          {asset.label}
          {short && (
            <span
              title={`Only ${asset.observations} months of history (${asset.first_month} onward). Including this shortens the window for the whole mix.`}
              style={{
                fontSize: "0.58rem", padding: "1px 5px", borderRadius: 3,
                background: "var(--tone-warn-bg)", border: "1px solid var(--tone-warn-border)",
                color: "var(--tone-warn)", fontWeight: 600, cursor: "help",
              }}
            >
              {asset.observations}mo
            </span>
          )}
        </span>
        <span style={{ ...TYPE.bodyStrong, ...TYPE.numeric }}>{value}%</span>
      </div>
      <input
        type="range"
        min={0}
        max={100}
        step={1}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        aria-label={asset.label}
        style={{ width: "100%", accentColor: colour }}
      />
    </label>
  );
}

const fixBtn: React.CSSProperties = {
  appearance: "none",
  background: "transparent",
  border: "1px solid var(--border)",
  borderRadius: 6,
  padding: "3px 9px",
  fontSize: "0.72rem",
  fontWeight: 550,
  color: "var(--accent)",
  cursor: "pointer",
};

const chip: React.CSSProperties = {
  appearance: "none",
  background: "transparent",
  border: "1px solid var(--border)",
  borderRadius: 999,
  padding: "3px 9px",
  fontSize: "0.68rem",
  color: "var(--text-2)",
  cursor: "pointer",
};

const rhead: React.CSSProperties = { ...TYPE.microLabel, textAlign: "right", padding: "6px 10px" };
const rcell: React.CSSProperties = {
  textAlign: "right", padding: "7px 10px",
  fontVariantNumeric: "tabular-nums", color: "var(--text-2)",
};
