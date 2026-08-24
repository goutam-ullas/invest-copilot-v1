"use client";

/**
 * Stage three: two points on the axis, and what the step between them costs.
 *
 * The question a person actually has is never "which of seven mixes is best".
 * It is "if I step one rung down from where I am, what am I giving up, and
 * what am I buying with it". So this compares two points, shows both evidence
 * layers for each, and puts the difference in its own column — because the
 * difference is the decision.
 *
 * Nothing is ranked. The step column is arithmetic on two facts, not a
 * verdict about which side of it to stand on.
 */

import React from "react";
import { getFrontier, type Frontier, type RiskPoint } from "@/lib/client";
import { Card, Caveat, SectionHeading, pct, signedPct } from "./shared";
import { SleeveBar } from "./FrontierStage";
import { primaryButton } from "./PositionStage";

export function CompareStage({ onNext }: { onNext: () => void }) {
  const [frontier, setFrontier] = React.useState<Frontier | null>(null);
  const [left, setLeft] = React.useState("R14");
  const [right, setRight] = React.useState("R10");

  React.useEffect(() => {
    let cancelled = false;
    getFrontier().then((res) => !cancelled && setFrontier(res)).catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  if (!frontier) return <div style={{ color: "var(--muted)", padding: 40 }}>Loading…</div>;

  const a = frontier.points.find((p) => p.point === left);
  const b = frontier.points.find((p) => p.point === right);
  if (!a || !b) return null;

  const rows: {
    label: string;
    layer: "modern" | "deep";
    get: (p: RiskPoint) => number | null | undefined;
    render: (v: number | null | undefined) => string;
    lowerIsMore?: boolean;
  }[] = [
    { label: "Return per year", layer: "modern", get: (p) => p.modern?.annualised_return, render: (v) => signedPct(v, 2) },
    { label: "Year-to-year swing", layer: "modern", get: (p) => p.modern?.volatility, render: (v) => pct(v, 1) },
    { label: "Deepest fall", layer: "modern", get: (p) => p.modern?.max_drawdown, render: (v) => signedPct(v, 1) },
    { label: "Worst 5% of years", layer: "modern", get: (p) => p.modern?.expected_shortfall_5pct, render: (v) => pct(v, 1) },
    { label: "Annual turnover", layer: "modern", get: (p) => p.modern?.annual_turnover, render: (v) => pct(v, 1) },
    { label: "Deepest real fall", layer: "deep", get: (p) => p.deep_history?.deepest_real_drawdown_median, render: (v) => signedPct(v, 0) },
    { label: "Worst country", layer: "deep", get: (p) => p.deep_history?.deepest_real_drawdown_worst, render: (v) => signedPct(v, 0) },
    { label: "Years to recover", layer: "deep", get: (p) => p.deep_history?.recovery_years_median, render: (v) => (v == null ? "—" : `${v}y`) },
  ];

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        eyebrow="Stage three"
        title="What the step costs"
        lede="Nobody chooses between the two ends of the axis. The real question is what one rung is worth — and the third column is the answer to it."
      />

      <Card>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.8rem", minWidth: 640 }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <th scope="col" style={{ ...head, textAlign: "left", width: 190 }} />
                {[{ value: left, set: setLeft, p: a }, { value: right, set: setRight, p: b }].map(
                  (col, i) => (
                    <th key={i} scope="col" style={{ ...head, textAlign: "left", minWidth: 150 }}>
                      <div style={{ display: "grid", gap: 8 }}>
                        <select
                          value={col.value}
                          onChange={(e) => col.set(e.target.value)}
                          style={selectStyle}
                          aria-label={`Risk point in column ${i + 1}`}
                        >
                          {frontier.points.map((p) => (
                            <option key={p.point} value={p.point}>
                              {p.point} · {Math.round(p.equity_share * 100)}% equity
                            </option>
                          ))}
                        </select>
                        <SleeveBar sleeves={col.p.sleeves} order={frontier.sleeves} />
                      </div>
                    </th>
                  )
                )}
                <th scope="col" style={{ ...head, textAlign: "left", minWidth: 110 }}>
                  The step
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => {
                const va = row.get(a);
                const vb = row.get(b);
                const delta = va != null && vb != null ? vb - va : null;
                const newLayer = index === 0 || rows[index - 1].layer !== row.layer;
                return (
                  <React.Fragment key={row.label}>
                    {newLayer && (
                      <tr>
                        <td
                          colSpan={4}
                          style={{
                            padding: "16px 16px 6px",
                            fontSize: "0.62rem",
                            letterSpacing: "0.08em",
                            textTransform: "uppercase",
                            color: "var(--muted)",
                            fontWeight: 600,
                          }}
                        >
                          {frontier.layers[row.layer].name}
                        </td>
                      </tr>
                    )}
                    <tr style={{ borderBottom: "1px solid var(--border-soft)" }}>
                      <th
                        scope="row"
                        style={{ padding: "9px 12px", textAlign: "left", fontWeight: 500, color: "var(--text-2)", fontSize: 13 }}
                      >
                        {row.label}
                      </th>
                      <td style={valueCell}>{row.render(va)}</td>
                      <td style={valueCell}>{row.render(vb)}</td>
                      <td style={{ ...valueCell, color: "var(--muted)" }}>
                        {delta == null
                          ? "—"
                          : row.label.includes("recover")
                            ? `${delta > 0 ? "+" : ""}${delta.toFixed(0)}y`
                            : signedPct(delta, 1)}
                      </td>
                    </tr>
                  </React.Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Caveat>
        The step column is subtraction, not a verdict. Which direction along this axis
        suits you depends on what you would do in the year the deepest fall happens,
        and nothing in a database knows that.
      </Caveat>

      <div>
        <button type="button" onClick={onNext} style={primaryButton}>
          Build your own mix →
        </button>
      </div>
    </div>
  );
}

export const selectStyle: React.CSSProperties = {
  background: "var(--input-bg, var(--card2))",
  color: "var(--text)",
  border: "1px solid var(--border)",
  borderRadius: 8,
  padding: "8px 10px",
  fontSize: "0.78rem",
  width: "100%",
};

const head: React.CSSProperties = {
  padding: "9px 12px",
  fontSize: "0.62rem",
  letterSpacing: "0.06em",
  textTransform: "uppercase",
  color: "var(--muted)",
  fontWeight: 600,
};

const valueCell: React.CSSProperties = {
  padding: "9px 12px",
  fontVariantNumeric: "tabular-nums",
  color: "var(--text)",
  fontWeight: 500,
};
