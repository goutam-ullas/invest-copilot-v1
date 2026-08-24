"use client";

/**
 * Stage one: the frontier, and what each point on it has lived through.
 *
 * This is where the flow starts now. It used to open on a summary of what the
 * user holds, which duplicated the Portfolio and Positions surfaces — both of
 * which do that job better and are one click away. Starting here means the
 * first thing on screen is the thing this tab is actually for.
 *
 * The axis is not a ranking and the order is not a preference. R04 to R16 is a
 * target-volatility coordinate; a higher point is more variance to live
 * through, not a better one.
 */

import React from "react";
import {
  getFrontier,
  getFrontierScatter,
  type Frontier,
  type RiskPoint,
  type ScatterPoint,
} from "@/lib/client";
import { TYPE, SPACE } from "@/components/ds/tokens";
import { Card, Caveat, SectionHeading, pct, signedPct } from "./shared";
import { DrawdownPanels, EpisodeGrid, FrontierScatter } from "./FrontierCharts";
import { primaryButton } from "./PositionStage";

type Layer = "modern" | "deep";

export const SLEEVE_COLOURS: Record<string, string> = {
  global_equity: "var(--accent)",
  nominal_bonds: "var(--tone-good)",
  inflation_linked_bonds: "#7dd3fc",
  gold: "var(--tone-warn)",
  broad_commodities: "#c084fc",
  cash: "var(--muted)",
};

export function SleeveBar({
  sleeves,
  order,
  height = 7,
}: {
  sleeves: Record<string, number>;
  order: { key: string; label: string }[];
  height?: number;
}) {
  return (
    <div
      style={{ display: "flex", height, borderRadius: height / 2, overflow: "hidden", background: "var(--card2)" }}
      aria-hidden
    >
      {order
        .filter((e) => (sleeves[e.key] ?? 0) > 0.0001)
        .map((e) => (
          <div
            key={e.key}
            title={`${e.label} ${Math.round((sleeves[e.key] ?? 0) * 100)}%`}
            style={{ width: `${(sleeves[e.key] ?? 0) * 100}%`, background: SLEEVE_COLOURS[e.key] ?? "var(--border-strong)" }}
          />
        ))}
    </div>
  );
}

export function FrontierStage({
  onNext,
  onBuildFrom,
}: {
  onNext: () => void;
  onBuildFrom: (point: string) => void;
}) {
  const [frontier, setFrontier] = React.useState<Frontier | null>(null);
  const [scatter, setScatter] = React.useState<{ modern: ScatterPoint[]; deep: ScatterPoint[]; axes: any } | null>(null);
  const [layer, setLayer] = React.useState<Layer>("modern");
  const [loading, setLoading] = React.useState(true);

  React.useEffect(() => {
    let cancelled = false;
    Promise.all([getFrontier(), getFrontierScatter()])
      .then(([f, s]) => {
        if (cancelled) return;
        setFrontier(f);
        setScatter(s);
      })
      .catch(() => undefined)
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) return <div style={{ ...TYPE.caption, padding: 40 }}>Loading the frontier…</div>;
  if (!frontier) return <div style={{ ...TYPE.caption, padding: 40 }}>The frontier is unavailable.</div>;

  const active = frontier.layers[layer];

  return (
    <div style={{ display: "grid", gap: SPACE.xl }}>
      <SectionHeading eyebrow="Stage one" title="The frontier" lede={frontier.axis_note} />

      {scatter && (
        <FrontierScatter modern={scatter.modern} deep={scatter.deep} note={scatter.axes.note} />
      )}

      <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center", flexWrap: "wrap" }}>
        {(["modern", "deep"] as Layer[]).map((key) => (
          <button
            key={key}
            type="button"
            onClick={() => setLayer(key)}
            style={{
              appearance: "none",
              background: layer === key ? "var(--accent)" : "transparent",
              color: layer === key ? "#fff" : "var(--text-2)",
              border: `1px solid ${layer === key ? "var(--accent)" : "var(--border)"}`,
              borderRadius: 999,
              padding: "5px 12px",
              fontSize: "0.74rem",
              fontWeight: 550,
              cursor: "pointer",
            }}
          >
            {frontier.layers[key].name}
          </button>
        ))}
        <span style={TYPE.caption}>
          {active.span}
          {active.countries ? ` · ${active.countries} countries` : ""}
        </span>
      </div>

      <Card>
        <div style={{ display: "grid", gap: SPACE.sm }}>
          <div style={TYPE.bodyStrong}>{active.answers}</div>
          <Caveat>{active.caveat}</Caveat>
        </div>
      </Card>

      <Card padding="0">
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 760 }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <th scope="col" style={{ ...head, textAlign: "left", width: 210 }}>Point</th>
                <th scope="col" style={head}>Equity</th>
                {layer === "modern" ? (
                  <>
                    <th scope="col" style={head}>Per year</th>
                    <th scope="col" style={head}>Swing</th>
                    <th scope="col" style={head}>Deepest fall</th>
                    <th scope="col" style={head}>Back to even</th>
                    <th scope="col" style={head}>Bad-5% year</th>
                  </>
                ) : (
                  <>
                    <th scope="col" style={head}>Deepest real fall</th>
                    <th scope="col" style={head}>Worst country</th>
                    <th scope="col" style={head}>Years to recover</th>
                    <th scope="col" style={head}>Worst recovery</th>
                  </>
                )}
                <th scope="col" style={head} />
              </tr>
            </thead>
            <tbody>
              {frontier.points.map((point) => (
                <PointRow
                  key={point.point}
                  point={point}
                  layer={layer}
                  sleeves={frontier.sleeves}
                  onBuildFrom={() => onBuildFrom(point.point)}
                />
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <DrawdownPanels
        modern={frontier.points.map((p) => ({ point: p.point, value: p.modern?.max_drawdown ?? null }))}
        deep={frontier.points.map((p) => ({ point: p.point, value: p.deep_history?.deepest_real_drawdown_median ?? null }))}
      />

      <Caveat>
        Notice what does <em>not</em> change across the century panel. Over 150 years and
        sixteen countries the deepest real fall is roughly the same at every point on the
        axis — the episodes that did the damage destroyed bonds and cash alongside shares.
        The modern panel says the opposite, and both are true of the periods they cover.
      </Caveat>

      <EpisodeGrid
        points={frontier.points.map((p) => p.point)}
        episodes={frontier.episodes[layer] as any}
        metric={layer === "deep" ? "real_return_median" : "nominal_return"}
        caption={
          layer === "deep"
            ? "Median across countries, in real terms, over the episode."
            : "Compounded over the window."
        }
      />

      <div>
        <button type="button" onClick={onNext} style={primaryButton}>
          Compare two points →
        </button>
      </div>
    </div>
  );
}

function PointRow({
  point,
  layer,
  sleeves,
  onBuildFrom,
}: {
  point: RiskPoint;
  layer: Layer;
  sleeves: { key: string; label: string }[];
  onBuildFrom: () => void;
}) {
  const deep = point.deep_history;
  const modern = point.modern;
  return (
    <tr style={{ borderBottom: "1px solid var(--border-soft)" }}>
      <th scope="row" style={{ padding: "9px 12px", textAlign: "left", fontWeight: 600 }}>
        <div style={{ display: "grid", gap: 5 }}>
          <span style={TYPE.numeric}>{point.point}</span>
          <SleeveBar sleeves={point.sleeves} order={sleeves} />
        </div>
      </th>
      <td style={cell}>{pct(point.equity_share, 0)}</td>
      {layer === "modern" ? (
        <>
          <td style={cell}>{signedPct(modern?.annualised_return, 2)}</td>
          <td style={cell}>{pct(modern?.volatility, 1)}</td>
          <td style={{ ...cell, color: "var(--tone-bad)" }}>{signedPct(modern?.max_drawdown, 1)}</td>
          <td style={cell}>{modern?.recovery_months != null ? `${Math.round(modern.recovery_months)}mo` : "—"}</td>
          <td style={cell}>{pct(modern?.expected_shortfall_5pct, 1)}</td>
        </>
      ) : (
        <>
          <td style={{ ...cell, color: "var(--tone-bad)" }}>{signedPct(deep?.deepest_real_drawdown_median, 0)}</td>
          <td style={{ ...cell, color: "var(--tone-bad)" }}>{signedPct(deep?.deepest_real_drawdown_worst, 0)}</td>
          <td style={cell}>{deep?.recovery_years_median != null ? `${deep.recovery_years_median}y` : "—"}</td>
          <td style={cell}>
            {deep?.recovery_years_censored_worst != null ? `${deep.recovery_years_censored_worst}y` : "—"}
          </td>
        </>
      )}
      <td style={{ padding: "9px 12px", textAlign: "right" }}>
        <button
          type="button"
          onClick={onBuildFrom}
          style={{
            appearance: "none", background: "none", border: "none", padding: 0,
            color: "var(--accent)", fontSize: "0.7rem", cursor: "pointer", whiteSpace: "nowrap",
          }}
        >
          start from this →
        </button>
      </td>
    </tr>
  );
}

const head: React.CSSProperties = {
  ...TYPE.microLabel,
  textAlign: "right",
  padding: "9px 12px",
  whiteSpace: "nowrap",
};

const cell: React.CSSProperties = {
  padding: "9px 12px",
  textAlign: "right",
  fontVariantNumeric: "tabular-nums",
  color: "var(--text-2)",
};
