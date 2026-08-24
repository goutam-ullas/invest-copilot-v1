"use client";

/**
 * Stage two: what each mix has actually lived through.
 *
 * The ladder is not a menu of products and the order is not a ranking — it
 * runs from most equity to least because that is a property of the mixes,
 * not a judgement about them. What each row carries is the thing a person
 * deciding how much risk to hold actually needs: not the average outcome,
 * but the range, and how often twenty years ended below where they started.
 */

import React from "react";
import { evaluateAllocation, type AllocationEvidence } from "@/lib/client";
import { Card, Caveat, SectionHeading, WeightBar, pct, signedPct } from "./shared";
import { primaryButton } from "./PositionStage";

/** The ladder. Round numbers on purpose: these are reference points for
 *  thinking, not products, and a mix of 62.5% equity would imply a precision
 *  the choice does not have. */
export const LADDER: { label: string; weights: Record<string, number> }[] = [
  { label: "All equity", weights: { equity: 1.0 } },
  { label: "90 / 10", weights: { equity: 0.9, bond_long: 0.1 } },
  { label: "80 / 20", weights: { equity: 0.8, bond_long: 0.2 } },
  { label: "70 / 30", weights: { equity: 0.7, bond_long: 0.3 } },
  { label: "60 / 40", weights: { equity: 0.6, bond_long: 0.4 } },
  { label: "50 / 50", weights: { equity: 0.5, bond_long: 0.5 } },
  { label: "40 / 40 / 20", weights: { equity: 0.4, bond_long: 0.4, bill: 0.2 } },
  { label: "30 / 50 / 20", weights: { equity: 0.3, bond_long: 0.5, bill: 0.2 } },
];

export function ChoicesStage({
  country,
  basis,
  onCountryChange,
  onBasisChange,
  countries,
  onNext,
}: {
  country: string;
  basis: "real" | "nominal";
  onCountryChange: (value: string) => void;
  onBasisChange: (value: "real" | "nominal") => void;
  countries: { country_iso: string; year_min: number; year_max: number }[];
  onNext: () => void;
}) {
  const [rows, setRows] = React.useState<(AllocationEvidence | null)[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [horizon, setHorizon] = React.useState(20);

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    Promise.all(
      LADDER.map((entry) =>
        evaluateAllocation({ weights: entry.weights, country, basis }).catch(() => null)
      )
    ).then((results) => {
      if (!cancelled) {
        setRows(results);
        setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [country, basis]);

  const period = rows.find((r) => r?.ok)?.period;

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        eyebrow="Stage two"
        title="What each mix has lived through"
        lede={
          period
            ? `Annual outcomes for ${country} from ${period.year_min} to ${period.year_max}, rebalanced once a year. Not a forecast — a record.`
            : "Annual outcomes across more than a century, rebalanced once a year."
        }
      />

      <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "flex-end" }}>
        <Field label="Country">
          <select value={country} onChange={(e) => onCountryChange(e.target.value)} style={selectStyle}>
            {countries.map((c) => (
              <option key={c.country_iso} value={c.country_iso}>
                {c.country_iso} ({c.year_min}–{c.year_max})
              </option>
            ))}
          </select>
        </Field>
        <Field label="Measured in">
          <select
            value={basis}
            onChange={(e) => onBasisChange(e.target.value as "real" | "nominal")}
            style={selectStyle}
          >
            <option value="real">Real — after inflation</option>
            <option value="nominal">Nominal — before inflation</option>
          </select>
        </Field>
        <Field label="Holding period">
          <select
            value={horizon}
            onChange={(e) => setHorizon(Number(e.target.value))}
            style={selectStyle}
          >
            {[5, 10, 20, 30].map((h) => (
              <option key={h} value={h}>
                {h} years
              </option>
            ))}
          </select>
        </Field>
      </div>

      <Card>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13.5, minWidth: 780 }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <th scope="col" style={{ ...head, textAlign: "left", width: 190 }}>Mix</th>
                <th scope="col" style={head}>Per year</th>
                <th scope="col" style={head}>Swing</th>
                <th scope="col" style={head}>Worst fall</th>
                <th scope="col" style={head}>Back to even</th>
                <th scope="col" style={head}>Worst {horizon}y</th>
                <th scope="col" style={head}>Best {horizon}y</th>
                <th scope="col" style={head}>{horizon}y below start</th>
              </tr>
            </thead>
            <tbody>
              {LADDER.map((entry, index) => {
                const row = rows[index];
                const window = row?.rolling?.find((w) => w.horizon_years === horizon);
                return (
                  <tr key={entry.label} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                    <th scope="row" style={{ padding: "12px 16px", textAlign: "left", fontWeight: 600 }}>
                      <div style={{ display: "grid", gap: 6 }}>
                        <span>{entry.label}</span>
                        <WeightBar weights={entry.weights} height={6} />
                      </div>
                    </th>
                    {loading || !row?.ok ? (
                      <td colSpan={7} style={{ ...cell, textAlign: "center", color: "var(--muted)" }}>
                        {loading ? "…" : "unavailable"}
                      </td>
                    ) : (
                      <>
                        <td style={cell}>{signedPct(row.annualised_return, 2)}</td>
                        <td style={cell}>{pct(row.volatility, 1)}</td>
                        <td style={{ ...cell, color: "var(--tone-bad)" }}>
                          {signedPct(row.drawdown.max_drawdown, 0)}
                        </td>
                        <td style={cell}>
                          {row.drawdown.recovered ? `${row.drawdown.years_to_recover}y` : "never"}
                        </td>
                        <td style={{ ...cell, color: (window?.worst_annualised ?? 0) < 0 ? "var(--tone-bad)" : undefined }}>
                          {window ? signedPct(window.worst_annualised, 1) : "—"}
                        </td>
                        <td style={cell}>{window ? signedPct(window.best_annualised, 1) : "—"}</td>
                        <td style={cell}>
                          {window ? (
                            <span title={`${window.windows_ending_below_start} of ${window.windows} windows`}>
                              {pct(window.share_ending_below_start, 0)}
                            </span>
                          ) : "—"}
                        </td>
                      </>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <div style={{ display: "grid", gap: 12 }}>
        <Caveat>
          <strong style={{ color: "var(--text-2)" }}>Worst fall</strong> is measured on year-end
          values, so it is a lower bound — a trough inside a year is invisible at annual
          frequency. <strong style={{ color: "var(--text-2)" }}>Back to even</strong> counts
          from the peak, not from the bottom.
        </Caveat>
        <Caveat>
          No fees, costs or tax are deducted. Every one of these subtracts from the figures
          rather than adding to them. Two mixes are not shown in a better-to-worse order and
          nothing here marks one as preferable.
        </Caveat>
      </div>

      <div>
        <button type="button" onClick={onNext} style={primaryButton}>
          Put two or three side by side →
        </button>
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label style={{ display: "grid", gap: 6 }}>
      <span style={{ fontSize: 11, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
        {label}
      </span>
      {children}
    </label>
  );
}

export const selectStyle: React.CSSProperties = {
  background: "var(--input-bg, var(--card2))",
  color: "var(--text)",
  border: "1px solid var(--border)",
  borderRadius: 8,
  padding: "9px 12px",
  fontSize: 13.5,
  minWidth: 150,
};

const head: React.CSSProperties = {
  textAlign: "right",
  padding: "12px 16px",
  fontSize: 11,
  letterSpacing: "0.06em",
  textTransform: "uppercase",
  color: "var(--muted)",
  fontWeight: 600,
  whiteSpace: "nowrap",
};

const cell: React.CSSProperties = {
  padding: "12px 16px",
  textAlign: "right",
  fontVariantNumeric: "tabular-nums",
  color: "var(--text-2)",
};
