"use client";

/**
 * Stage three: two or three mixes, side by side.
 *
 * The whole design constraint is that nothing may sort these. They appear
 * in the order the user added them, no column is marked as the one that
 * matters, and there is no summary verdict at the bottom. What the layout
 * does instead is put the same measure across the columns at the same
 * height, so the eye does the comparing and the person does the judging.
 */

import React from "react";
import { compareAllocations, type AllocationEvidence } from "@/lib/client";
import { Card, Caveat, SectionHeading, WeightBar, pct, signedPct } from "./shared";
import { LADDER, selectStyle } from "./ChoicesStage";
import { primaryButton } from "./PositionStage";

type Candidate = { label: string; weights: Record<string, number> };

export function CompareStage({
  country,
  basis,
  currentMix,
  onNext,
}: {
  country: string;
  basis: "real" | "nominal";
  currentMix: Record<string, number> | null;
  onNext: () => void;
}) {
  const initial = React.useMemo<Candidate[]>(() => {
    const seed: Candidate[] = [];
    if (currentMix) seed.push({ label: "What you hold now", weights: currentMix });
    seed.push(LADDER[2], LADDER[4]);
    return seed.slice(0, 3);
  }, [currentMix]);

  const [candidates, setCandidates] = React.useState<Candidate[]>(initial);
  const [result, setResult] = React.useState<{ label: string; result: AllocationEvidence }[]>([]);
  const [note, setNote] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [horizon, setHorizon] = React.useState(20);

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    compareAllocations({ candidates, country, basis })
      .then((res) => {
        if (cancelled) return;
        setResult(res.comparisons.map((c) => ({ label: c.label, result: c.result })));
        setNote(res.periods_differ_note);
        setLoading(false);
      })
      .catch(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [candidates, country, basis]);

  const replaceAt = (index: number, label: string) => {
    const found = LADDER.find((entry) => entry.label === label);
    if (!found) return;
    setCandidates((prev) => prev.map((c, i) => (i === index ? found : c)));
  };

  const rows: { key: string; label: string; render: (r: AllocationEvidence) => React.ReactNode; tone?: (r: AllocationEvidence) => string | undefined }[] = [
    { key: "cagr", label: "Return per year", render: (r) => signedPct(r.annualised_return, 2) },
    { key: "vol", label: "Year-to-year swing", render: (r) => pct(r.volatility, 1) },
    {
      key: "dd", label: "Deepest fall", render: (r) => signedPct(r.drawdown.max_drawdown, 0),
      tone: () => "var(--tone-bad)",
    },
    {
      key: "recover", label: "Years back to even",
      render: (r) => (r.drawdown.recovered ? `${r.drawdown.years_to_recover}` : "never recovered"),
    },
    {
      key: "worstyear", label: "Worst single year",
      render: (r) => `${signedPct(r.worst_year.return, 0)} (${r.worst_year.year})`,
      tone: () => "var(--tone-bad)",
    },
    {
      key: "worstwin", label: `Worst ${horizon}-year stretch`,
      render: (r) => {
        const w = r.rolling.find((x) => x.horizon_years === horizon);
        return w ? `${signedPct(w.worst_annualised, 1)} /yr (${w.worst_window.start_year}–${w.worst_window.end_year})` : "—";
      },
    },
    {
      key: "below", label: `${horizon}-year stretches ending below start`,
      render: (r) => {
        const w = r.rolling.find((x) => x.horizon_years === horizon);
        return w ? `${pct(w.share_ending_below_start, 0)} of ${w.windows}` : "—";
      },
    },
  ];

  return (
    <div style={{ display: "grid", gap: 24 }}>
      <SectionHeading
        eyebrow="Stage three"
        title="Side by side"
        lede="Deliberately unranked. Paying for a smoother ride costs return, and how much of that trade you want is the decision — nothing here makes it for you."
      />

      <div style={{ display: "flex", gap: 12, alignItems: "flex-end", flexWrap: "wrap" }}>
        <label style={{ display: "grid", gap: 6 }}>
          <span style={{ fontSize: 11, letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 600 }}>
            Holding period
          </span>
          <select value={horizon} onChange={(e) => setHorizon(Number(e.target.value))} style={selectStyle}>
            {[5, 10, 20, 30].map((h) => (
              <option key={h} value={h}>{h} years</option>
            ))}
          </select>
        </label>
      </div>

      <Card>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13.5, minWidth: 620 }}>
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border)" }}>
                <th scope="col" style={{ ...head, textAlign: "left", width: 210 }} />
                {candidates.map((candidate, index) => (
                  <th key={index} scope="col" style={{ ...head, textAlign: "left", minWidth: 170 }}>
                    <div style={{ display: "grid", gap: 8 }}>
                      {candidate.label === "What you hold now" ? (
                        <span style={{ color: "var(--text)", fontSize: 13, textTransform: "none", letterSpacing: 0 }}>
                          {candidate.label}
                        </span>
                      ) : (
                        <select
                          value={candidate.label}
                          onChange={(e) => replaceAt(index, e.target.value)}
                          style={{ ...selectStyle, minWidth: 0, width: "100%", fontSize: 13 }}
                          aria-label={`Mix in column ${index + 1}`}
                        >
                          {LADDER.map((entry) => (
                            <option key={entry.label} value={entry.label}>{entry.label}</option>
                          ))}
                        </select>
                      )}
                      <WeightBar weights={candidate.weights} height={6} />
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                  <th scope="row" style={{ padding: "13px 16px", textAlign: "left", fontWeight: 500, color: "var(--text-2)", fontSize: 13 }}>
                    {row.label}
                  </th>
                  {candidates.map((_, index) => {
                    const entry = result[index]?.result;
                    return (
                      <td
                        key={index}
                        style={{
                          padding: "13px 16px",
                          fontVariantNumeric: "tabular-nums",
                          color: entry && row.tone ? row.tone(entry) : "var(--text)",
                          fontWeight: 500,
                        }}
                      >
                        {loading ? "…" : entry?.ok ? row.render(entry) : "—"}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {note && <Caveat>{note}</Caveat>}
      <Caveat>
        Measured in {basis === "real" ? "real terms, after inflation" : "nominal terms, before inflation"},
        for {country}, rebalanced annually, with no costs or tax deducted.
      </Caveat>

      <div>
        <button type="button" onClick={onNext} style={primaryButton}>
          Choose where you want to get to →
        </button>
      </div>
    </div>
  );
}

const head: React.CSSProperties = {
  padding: "12px 16px",
  fontSize: 11,
  letterSpacing: "0.06em",
  textTransform: "uppercase",
  color: "var(--muted)",
  fontWeight: 600,
};
