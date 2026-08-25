"use client";

/**
 * The overlay dial — fund research handed over for someone else to test.
 *
 * Quality-value never appeared in the lab because the lab prices asset
 * classes and this is not one. The research measures it as a *dose of the
 * equity sleeve*: money comes out of broad global equity and goes into a
 * 200-stock quality-value construction, so a dose changes what the equity is,
 * not how much of it there is. A twelfth slider would have been the easy
 * build and would have misrepresented the thing.
 *
 * Two rules govern everything on this screen.
 *
 * **The honest headline is zero.** Over its full point-in-time history the
 * construction beat broad-cap equity by 0.80% a year with an interval running
 * from -0.84% to +2.45%. A reader shown only the positive number has been
 * told something false, so the effect line leads with "not distinguishable
 * from zero" and the measured figures sit underneath as context for it.
 *
 * **Three kinds of claim, never blended.** Exposure is exact arithmetic. The
 * measured cell is a real backtest, and exists for three mixes only. The
 * translation to any other mix is a multiplication, and is called one. They
 * are visually separated because a reader who cannot tell them apart will
 * assume the strongest.
 */

import React from "react";
import {
  applyLabOverlay,
  getLabOverlay,
  type Overlay,
  type OverlayApplied,
} from "@/lib/client";
import { TYPE, SPACE } from "@/components/ds/tokens";
import { Card, Caveat, Stat, pct, signedPct } from "./shared";

const EVENT_LABELS: Record<string, string> = {
  gfc: "2008 crisis",
  covid_crash: "Covid crash",
  covid_rebound: "Covid rebound",
  inflation_2022: "2022 inflation",
  q4_2018: "Late 2018",
};

/** The dial itself. Lives in the left column, under the equity sliders. */
export function OverlayDial({
  dose,
  onChange,
  overlay,
  applied,
  embedded = false,
}: {
  dose: number;
  onChange: (dose: number) => void;
  overlay: Overlay | null;
  applied: OverlayApplied | null;
  /**
   * Render inside the sleeve's own card rather than as a card of its own.
   *
   * An overlay is a dial on one sleeve, so it belongs with that sleeve's
   * sliders — not in a separate card at the foot of the column, where it read
   * as a twelfth asset class and had to be hunted for. Embedded, it sits under
   * the equity sliders behind a rule: same card, clearly subordinate.
   */
  embedded?: boolean;
}) {
  if (!overlay?.ok) return null;
  const off = dose === 0;

  const body = (
    <div
      style={{
        display: "grid",
        gap: SPACE.md,
        ...(embedded
          ? { borderTop: "1px solid var(--border-soft)", paddingTop: SPACE.md }
          : null),
      }}
    >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: SPACE.sm }}>
          <div style={{ ...TYPE.microLabel, color: "var(--accent)" }}>Overlay</div>
          <div style={{ ...TYPE.caption, fontSize: "0.66rem" }}>on global equity</div>
        </div>

        <div style={{ display: "grid", gap: 4 }}>
          <div style={TYPE.cardTitle}>{overlay.label}</div>
          <div style={{ ...TYPE.caption, lineHeight: 1.55 }}>{overlay.what_it_is}</div>
        </div>

        <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
          {overlay.doses.map((d) => {
            const on = d === dose;
            return (
              <button
                key={d}
                type="button"
                onClick={() => onChange(d)}
                aria-pressed={on}
                style={{
                  appearance: "none",
                  background: on ? "var(--accent)" : "transparent",
                  color: on ? "#fff" : "var(--text-2)",
                  border: `1px solid ${on ? "var(--accent)" : "var(--border)"}`,
                  borderRadius: 999,
                  padding: "4px 10px",
                  fontSize: "0.72rem",
                  fontWeight: 550,
                  cursor: "pointer",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                {d === 0 ? "None" : `${Math.round(d * 100)}%`}
              </button>
            );
          })}
        </div>

        {!off && applied?.applicable && applied.exposure && (
          <div style={{ display: "grid", gap: 5, ...TYPE.caption }}>
            <div style={{ ...TYPE.numeric, color: "var(--text)", fontWeight: 600 }}>
              {pct(applied.exposure.overlay_share_of_portfolio, 1)} of the portfolio
            </div>
            <div style={TYPE.numeric}>
              equity {pct(applied.exposure.base_weight, 1)} → {pct(applied.exposure.remaining_broad_equity, 1)} broad
              {" + "}
              {pct(applied.exposure.overlay_share_of_portfolio, 1)} quality-value
            </div>
          </div>
        )}

        {!off && applied && !applied.applicable && (
          <Caveat>{applied.not_applicable_reason}</Caveat>
        )}

        <div
          style={{
            ...TYPE.caption,
            fontSize: "0.68rem",
            borderTop: "1px solid var(--border-soft)",
            paddingTop: SPACE.sm,
          }}
        >
          {overlay.status.headline}
        </div>
    </div>
  );

  return embedded ? body : <Card>{body}</Card>;
}

/** The evidence, in the right column, once a dose is set. */
export function OverlayEvidence({
  overlay,
  applied,
}: {
  overlay: Overlay | null;
  applied: OverlayApplied | null;
}) {
  if (!overlay?.ok || !applied?.ok || !applied.applicable || applied.dose === 0) return null;
  const effect = applied.expected_effect;
  const active = overlay.active_return;
  const cell = applied.measured_cell;
  if (!effect) return null;

  return (
    <div style={{ display: "grid", gap: SPACE.xl }}>
      {/* 1. The expectation. Leads with zero, because that is the finding. */}
      <Card>
        <div style={{ display: "grid", gap: SPACE.md }}>
          <div style={TYPE.cardTitle}>What this dial is expected to do</div>
          <div
            style={{
              ...TYPE.bodyStrong,
              color: effect.contains_zero ? "var(--tone-warn)" : "var(--text)",
            }}
          >
            {effect.contains_zero
              ? "Not distinguishable from zero."
              : "A measured effect."}
          </div>
          <div style={{ ...TYPE.caption, lineHeight: 1.6, maxWidth: "58ch" }}>
            {overlay.status.expectation}
          </div>

          <div
            style={{
              display: "grid",
              gap: SPACE.xl,
              gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
              borderTop: "1px solid var(--border-soft)",
              paddingTop: SPACE.md,
            }}
          >
            <Stat
              label="On your return, per year"
              value={signedPct(effect.annual_return_change, 2)}
              hint={`could be anywhere in ${signedPct(effect.interval_95.lower, 2)} to ${signedPct(effect.interval_95.upper, 2)}`}
            />
            <Stat
              label="If 2012–2026 repeated"
              value={signedPct(effect.in_measured_window, 2)}
              hint="a stretch about twice as kind as the full history"
            />
            <Stat
              label="Tracking error"
              value={pct(active.tracking_error, 1)}
              hint="how far it drifts from broad equity"
            />
          </div>

          <Caveat>{effect.basis}</Caveat>
        </div>
      </Card>

      {/* 2. The construction's own record, independent of any mix. */}
      <Card>
        <div style={{ display: "grid", gap: SPACE.md }}>
          <div style={{ display: "grid", gap: 3 }}>
            <div style={TYPE.cardTitle}>The construction itself</div>
            <div style={TYPE.caption}>
              Against the broad equity it replaces · {active.observations} quarters · {active.span}
            </div>
          </div>

          <div style={{ display: "grid", gap: SPACE.xl, gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))" }}>
            <Stat label="Ahead by, per year" value={signedPct(active.annual_mean, 2)} />
            <Stat
              label="Quarters ahead"
              value={`${active.quarters_ahead} of ${active.quarters_ahead + active.quarters_behind}`}
              tone="warn"
              hint="behind more often than ahead"
            />
            <Stat
              label="Worst 12-month run"
              value={signedPct(active.worst_four_quarter_run.value, 1)}
              tone="bad"
              hint={`from ${active.worst_four_quarter_run.started}`}
            />
          </div>

          <div
            style={{
              display: "grid",
              gap: SPACE.xl,
              gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))",
              borderTop: "1px solid var(--border-soft)",
              paddingTop: SPACE.md,
            }}
          >
            <Stat label="In crises" value={signedPct(active.in_crisis, 2)} tone="good" hint="per year" />
            <Stat label="In strong markets" value={signedPct(active.in_strong_equity_markets, 2)} hint="per year" />
            <Stat label="Through 2022" value={signedPct(active.in_2022_inflation, 1)} tone="bad" hint="over the episode" />
          </div>

          <Caveat>
            It helped when equities fell and gave most of that back when they ran. That
            shape is the case for holding it and the reason it is hard to hold.
          </Caveat>
        </div>
      </Card>

      {/* 3. The whole-portfolio backtest — only where one exists. */}
      {cell ? (
        <Card>
          <div style={{ display: "grid", gap: SPACE.md }}>
            <div style={{ display: "grid", gap: 3 }}>
              <div style={TYPE.cardTitle}>Measured on this exact mix</div>
              <div style={TYPE.caption}>
                {cell.name} ({cell.point}) at a {Math.round(cell.dose * 100)}% dose · {cell.historical.observations} quarters ·{" "}
                {overlay.measured_window.span}
              </div>
            </div>

            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 420 }}>
                <thead>
                  <tr style={{ borderBottom: "1px solid var(--border)" }}>
                    <th scope="col" style={{ ...th, textAlign: "left" }} />
                    <th scope="col" style={th}>Per year</th>
                    <th scope="col" style={th}>Swing</th>
                    <th scope="col" style={th}>Deepest fall</th>
                  </tr>
                </thead>
                <tbody>
                  <tr style={{ borderBottom: "1px solid var(--border-soft)" }}>
                    <th scope="row" style={rowHead}>With this dose</th>
                    <td style={td}>{signedPct(cell.historical.annualised_return, 2)}</td>
                    <td style={td}>{pct(cell.historical.volatility, 1)}</td>
                    <td style={{ ...td, color: "var(--tone-bad)" }}>
                      {signedPct(cell.historical.max_drawdown, 1)}
                    </td>
                  </tr>
                  <tr>
                    <th scope="row" style={rowHead}>Difference vs none</th>
                    <td style={{ ...td, color: "var(--text)" }}>
                      {signedPct(cell.historical.delta_vs_no_overlay.annualised_return, 2)}
                    </td>
                    <td style={td}>{signedPct(cell.historical.delta_vs_no_overlay.volatility, 2)}</td>
                    <td style={{ ...td, color: "var(--tone-good)" }}>
                      {signedPct(cell.historical.delta_vs_no_overlay.max_drawdown, 2)}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div style={{ display: "flex", gap: SPACE.xl, flexWrap: "wrap", ...TYPE.caption }}>
              {Object.entries(cell.named_events).map(([key, value]) => (
                <span key={key} style={TYPE.numeric}>
                  {EVENT_LABELS[key] ?? key}{" "}
                  <strong style={{ color: value < 0 ? "var(--tone-bad)" : "var(--tone-good)" }}>
                    {signedPct(value, 1)}
                  </strong>
                </span>
              ))}
            </div>

            <Caveat>
              Thirteen years and change is about one independent decade. The same
              measurement over 2012–2026 puts the whole-mix return anywhere between{" "}
              {signedPct(cell.historical.return_interval_95.lower, 1)} and{" "}
              {signedPct(cell.historical.return_interval_95.upper, 1)} a year.
              {cell.largest_single_name_of_portfolio != null && (
                <>
                  {" "}At this dose the largest single company would be{" "}
                  {pct(cell.largest_single_name_of_portfolio, 2)} of everything you hold.
                </>
              )}
            </Caveat>
          </div>
        </Card>
      ) : (
        <Card>
          <div style={{ display: "grid", gap: SPACE.sm }}>
            <div style={TYPE.microLabel}>No whole-mix backtest for this one</div>
            <div style={{ ...TYPE.caption, lineHeight: 1.6, maxWidth: "58ch" }}>
              {applied.measured_cell_absence_reason}
            </div>
            <div style={{ ...TYPE.caption, fontSize: "0.7rem" }}>
              Load {overlay.measured_points.join(", ")} — Balanced, Growth or Aggressive —
              from “Start from” to see the measured version.
            </div>
          </div>
        </Card>
      )}

      {/* 4. Everything the research says against itself. */}
      <details>
        <summary
          style={{
            ...TYPE.caption,
            cursor: "pointer",
            fontWeight: 600,
            color: "var(--text-2)",
            listStyle: "revert",
          }}
        >
          What this evidence cannot tell you ({overlay.limitations.length})
        </summary>
        <ul style={{ ...TYPE.caption, lineHeight: 1.65, margin: `${SPACE.sm}px 0 0`, paddingLeft: 18 }}>
          {overlay.limitations.map((item) => (
            <li key={item} style={{ marginBottom: 5 }}>{item}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}

/** Load the overlay once, and re-price it whenever the mix or dose moves. */
export function useOverlay(weights: Record<string, number>, dose: number, balanced: boolean) {
  const [overlay, setOverlay] = React.useState<Overlay | null>(null);
  const [applied, setApplied] = React.useState<OverlayApplied | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    getLabOverlay()
      .then((res) => !cancelled && setOverlay(res))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const key = JSON.stringify(weights);
  React.useEffect(() => {
    if (!balanced || dose === 0) {
      setApplied(null);
      return;
    }
    let cancelled = false;
    const fractional = Object.fromEntries(
      Object.entries(weights).filter(([, v]) => v > 0).map(([k, v]) => [k, v / 100])
    );
    applyLabOverlay({ weights: fractional, dose })
      .then((res) => !cancelled && setApplied(res))
      .catch(() => !cancelled && setApplied(null));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, dose, balanced]);

  return { overlay, applied };
}

const th: React.CSSProperties = {
  ...TYPE.microLabel,
  textAlign: "right",
  padding: "7px 10px",
  whiteSpace: "nowrap",
};

const rowHead: React.CSSProperties = {
  padding: "7px 10px",
  textAlign: "left",
  fontWeight: 550,
  fontSize: "0.76rem",
  color: "var(--text-2)",
};

const td: React.CSSProperties = {
  padding: "7px 10px",
  textAlign: "right",
  fontVariantNumeric: "tabular-nums",
  color: "var(--text-2)",
};
