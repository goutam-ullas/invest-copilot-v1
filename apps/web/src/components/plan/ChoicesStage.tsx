"use client";

/**
 * Stage two: the risk axis, and what each point has lived through.
 *
 * This is not a menu and the order is not a ranking. R04 through R16 is a
 * target-volatility coordinate — a higher point is not a better one, it is
 * more variance to live through. The layout runs the axis down the page and
 * puts the two evidence layers beside each other, because the single most
 * useful thing in the data is that they disagree.
 *
 * Over the modern era, deepest drawdown behaves exactly as intuition says:
 * shallower at the defensive end, deeper at the aggressive one. Across a
 * century and sixteen countries it barely moves — the episodes that did the
 * real damage destroyed bonds and cash alongside equity. Both are true. A
 * design that blended them into one number would be tidier and would delete
 * the finding, so they sit side by side and are labelled.
 */

import React from "react";
import { getFrontier, type Frontier, type RiskPoint } from "@/lib/client";
import { Card, Caveat, SectionHeading, pct, signedPct } from "./shared";
import { primaryButton } from "./PositionStage";

type Layer = "deep" | "modern";

export function ChoicesStage({
  onNext,
  onInspect,
}: {
  onNext: () => void;
  onInspect: (point: string) => void;
}) {
  const [frontier, setFrontier] = React.useState<Frontier | null>(null);
  const [layer, setLayer] = React.useState<Layer>("modern");
  const [loading, setLoading] = React.useState(true);

  React.useEffect(() => {
    let cancelled = false;
    getFrontier()
      .then((res) => !cancelled && setFrontier(res))
      .catch(() => undefined)
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) return <div style={{ color: "var(--muted)", padding: 40 }}>Loading the frontier…</div>;
  if (!frontier) return <div style={{ color: "var(--muted)", padding: 40 }}>The frontier is unavailable.</div>;

  const active = frontier.layers[layer];

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        eyebrow="Stage two"
        title="The risk axis"
        lede={frontier.axis_note}
      />

      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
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
              padding: "7px 15px",
              fontSize: "0.78rem",
              fontWeight: 550,
              cursor: "pointer",
            }}
          >
            {frontier.layers[key].name}
          </button>
        ))}
        <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
          {active.span}
          {active.countries ? ` · ${active.countries} countries` : ""}
        </span>
      </div>

      <Card>
        <div style={{ padding: "16px 18px", display: "grid", gap: 8 }}>
          <div style={{ fontSize: "0.8rem", fontWeight: 600 }}>{active.answers}</div>
          <Caveat>{active.caveat}</Caveat>
        </div>
      </Card>

      <Card>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.8rem", minWidth: 760 }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <th scope="col" style={{ ...head, textAlign: "left", width: 220 }}>Point</th>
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
                  onInspect={() => onInspect(point.point)}
                />
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <EpisodeTable frontier={frontier} layer={layer} />

      <div style={{ display: "grid", gap: 10 }}>
        {layer === "deep" && (
          <Caveat>
            Notice what does <em>not</em> change down this column. Across a century and
            sixteen countries the deepest real fall is roughly the same at every point on
            the axis — the episodes that did the damage destroyed bonds and cash alongside
            shares. Holding less equity did not save anyone from them. The modern layer
            says the opposite, and both are true of the periods they cover.
          </Caveat>
        )}
        <Caveat>
          {layer === "deep"
            ? frontier.layers.deep.caveat
            : "Return and cost figures are before tax. The transition path is where tax enters."}
        </Caveat>
      </div>

      <div>
        <button type="button" onClick={onNext} style={primaryButton}>
          Compare two points side by side →
        </button>
      </div>
    </div>
  );
}

function PointRow({
  point,
  layer,
  sleeves,
  onInspect,
}: {
  point: RiskPoint;
  layer: Layer;
  sleeves: { key: string; label: string }[];
  onInspect: () => void;
}) {
  const deep = point.deep_history;
  const modern = point.modern;
  return (
    <tr style={{ borderBottom: "1px solid var(--border-soft)" }}>
      <th scope="row" style={{ padding: "9px 12px", textAlign: "left", fontWeight: 600 }}>
        <div style={{ display: "grid", gap: 6 }}>
          <span style={{ fontVariantNumeric: "tabular-nums" }}>{point.point}</span>
          <SleeveBar sleeves={point.sleeves} order={sleeves} />
        </div>
      </th>
      <td style={cell}>{pct(point.equity_share, 0)}</td>
      {layer === "modern" ? (
        <>
          <td style={cell}>{signedPct(modern?.annualised_return, 2)}</td>
          <td style={cell}>{pct(modern?.volatility, 1)}</td>
          <td style={{ ...cell, color: "var(--tone-bad)" }}>{signedPct(modern?.max_drawdown, 1)}</td>
          <td style={cell}>
            {modern?.recovery_months != null ? `${Math.round(modern.recovery_months)}mo` : "—"}
          </td>
          <td style={cell}>{pct(modern?.expected_shortfall_5pct, 1)}</td>
        </>
      ) : (
        <>
          <td style={{ ...cell, color: "var(--tone-bad)" }}>
            {signedPct(deep?.deepest_real_drawdown_median, 0)}
          </td>
          <td style={{ ...cell, color: "var(--tone-bad)" }}>
            {signedPct(deep?.deepest_real_drawdown_worst, 0)}
          </td>
          <td style={cell}>
            {deep?.recovery_years_median != null ? `${deep.recovery_years_median}y` : "—"}
          </td>
          <td style={cell}>
            {deep?.recovery_years_censored_worst != null
              ? `${deep.recovery_years_censored_worst}y`
              : "—"}
          </td>
        </>
      )}
      <td style={{ padding: "9px 12px", textAlign: "right" }}>
        <button
          type="button"
          onClick={onInspect}
          style={{
            appearance: "none", background: "none", border: "none", padding: 0,
            color: "var(--accent)", fontSize: "0.74rem", cursor: "pointer", whiteSpace: "nowrap",
          }}
        >
          what's in it →
        </button>
      </td>
    </tr>
  );
}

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
      style={{
        display: "flex", height, borderRadius: height / 2,
        overflow: "hidden", background: "var(--card2)",
      }}
      aria-hidden
    >
      {order
        .filter((entry) => (sleeves[entry.key] ?? 0) > 0.0001)
        .map((entry) => (
          <div
            key={entry.key}
            title={`${entry.label} ${Math.round((sleeves[entry.key] ?? 0) * 100)}%`}
            style={{
              width: `${(sleeves[entry.key] ?? 0) * 100}%`,
              background: SLEEVE_COLOURS[entry.key] ?? "var(--border-strong)",
            }}
          />
        ))}
    </div>
  );
}

function EpisodeTable({ frontier, layer }: { frontier: Frontier; layer: Layer }) {
  const episodes = frontier.episodes[layer];
  if (!episodes?.length) return null;
  const metric = layer === "deep" ? "real_return_median" : "nominal_return";

  return (
    <Card>
      <div style={{ padding: "18px 0 0" }}>
        <div style={{ padding: "0 18px 12px", display: "grid", gap: 4 }}>
          <div style={{ fontSize: "0.8rem", fontWeight: 600 }}>Through the named episodes</div>
          <div style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
            {layer === "deep"
              ? "Median across countries, real terms, over the episode."
              : "Compounded over the window."}
          </div>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 620 }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <th scope="col" style={{ ...head, textAlign: "left" }}>Episode</th>
                {frontier.points.map((p) => (
                  <th key={p.point} scope="col" style={head}>{p.point}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {episodes.map((episode) => (
                <tr key={episode.key} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                  <th
                    scope="row"
                    style={{ padding: "11px 18px", textAlign: "left", fontWeight: 500, color: "var(--text-2)" }}
                  >
                    {episode.label}
                  </th>
                  {frontier.points.map((p) => {
                    const value = episode.by_point[p.point]?.[metric];
                    return (
                      <td
                        key={p.point}
                        style={{
                          ...cell,
                          color: (value ?? 0) < 0 ? "var(--tone-bad)" : "var(--tone-good)",
                        }}
                      >
                        {signedPct(value as number | null, 0)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </Card>
  );
}

const head: React.CSSProperties = {
  textAlign: "right",
  padding: "9px 12px",
  fontSize: "0.62rem",
  letterSpacing: "0.06em",
  textTransform: "uppercase",
  color: "var(--muted)",
  fontWeight: 600,
  whiteSpace: "nowrap",
};

const cell: React.CSSProperties = {
  padding: "9px 12px",
  textAlign: "right",
  fontVariantNumeric: "tabular-nums",
  color: "var(--text-2)",
};
