"use client";

/**
 * The shelf, and comparing what is on it.
 *
 * Exploring means building a dozen things and wanting three of them back.
 * Saving is deliberately trivial — a name and a click — because the moment
 * saving feels like a decision, people stop doing it and the loop only runs
 * once.
 *
 * Comparison is unranked, in the order you saved them, with no column marked
 * as the one that matters. What it *does* mark is when the mixes were
 * measured over different windows, because a Sharpe from ten years and a
 * Sharpe from fourteen months in adjacent columns is the most misleading
 * layout in this whole product.
 */

import React from "react";
import {
  compareLabMixes,
  removeLabMix,
  saveLabMix,
  type LabBacktest,
  type SavedMix,
} from "@/lib/client";
import { TYPE, SPACE } from "@/components/ds/tokens";
import { Card, Caveat, pct, signedPct } from "./shared";

export function LabShelf({
  mixes,
  currentWeights,
  planId,
  onChanged,
  onLoad,
}: {
  mixes: SavedMix[];
  currentWeights: Record<string, number>;
  planId: number | null;
  onChanged: (mixes: SavedMix[]) => void;
  onLoad: (weights: Record<string, number>) => void;
}) {
  const [label, setLabel] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [selected, setSelected] = React.useState<number[]>([]);
  const [comparison, setComparison] = React.useState<
    { label: string; result: LabBacktest }[] | null
  >(null);
  const [windowNote, setWindowNote] = React.useState<string | null>(null);

  const balanced = Math.round(Object.values(currentWeights).reduce((a, b) => a + b, 0)) === 100;

  const save = async () => {
    if (!balanced) return;
    setBusy(true);
    try {
      const fractional = Object.fromEntries(
        Object.entries(currentWeights).filter(([, v]) => v > 0).map(([k, v]) => [k, v / 100])
      );
      const res = await saveLabMix({
        label: label.trim() || `Mix ${mixes.length + 1}`,
        weights: fractional,
        plan_id: planId,
      });
      onChanged(res.mixes);
      setLabel("");
    } finally {
      setBusy(false);
    }
  };

  const toggle = (id: number) =>
    setSelected((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : prev.length < 4 ? [...prev, id] : prev
    );

  const compare = async () => {
    const chosen = mixes.filter((m) => selected.includes(m.id));
    if (chosen.length < 2) return;
    setBusy(true);
    try {
      const res = await compareLabMixes(
        chosen.map((m) => ({ label: m.label, weights: m.weights }))
      );
      setComparison(res.comparisons.map((c) => ({ label: c.label, result: c.result })));
      setWindowNote(res.windows_differ_note);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={TYPE.microLabel}>Shelf</div>

        <div style={{ display: "flex", gap: 6 }}>
          <input
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Name this mix"
            style={{
              flex: 1, minWidth: 0,
              background: "var(--input-bg, var(--card2))", color: "var(--text)",
              border: "1px solid var(--border)", borderRadius: 7,
              padding: "5px 9px", fontSize: "0.74rem",
            }}
          />
          <button
            type="button"
            onClick={save}
            disabled={!balanced || busy}
            title={balanced ? undefined : "Weights must add to 100% first"}
            style={{
              appearance: "none", background: "var(--accent)", color: "#fff",
              border: "none", borderRadius: 7, padding: "5px 11px",
              fontSize: "0.74rem", fontWeight: 600,
              cursor: balanced && !busy ? "pointer" : "not-allowed",
              opacity: balanced && !busy ? 1 : 0.5,
            }}
          >
            Save
          </button>
        </div>

        {mixes.length === 0 ? (
          <div style={TYPE.caption}>
            Nothing saved yet. Saving is cheap and reversible — it is committing that
            means something, and that happens later.
          </div>
        ) : (
          <div style={{ display: "grid", gap: 5 }}>
            {mixes.map((mix) => (
              <div
                key={mix.id}
                style={{
                  display: "flex", alignItems: "center", gap: 7,
                  padding: "5px 7px", borderRadius: 7,
                  background: selected.includes(mix.id) ? "var(--accent-bg, rgba(26,143,212,0.12))" : "transparent",
                  border: `1px solid ${selected.includes(mix.id) ? "var(--accent-border, var(--accent))" : "var(--border-soft)"}`,
                }}
              >
                <input
                  type="checkbox"
                  checked={selected.includes(mix.id)}
                  onChange={() => toggle(mix.id)}
                  aria-label={`Compare ${mix.label}`}
                  style={{ accentColor: "var(--accent)" }}
                />
                <button
                  type="button"
                  onClick={() =>
                    onLoad(
                      Object.fromEntries(
                        Object.entries(mix.weights).map(([k, v]) => [k, Math.round(v * 100)])
                      )
                    )
                  }
                  style={{
                    flex: 1, textAlign: "left", appearance: "none", background: "none",
                    border: "none", padding: 0, cursor: "pointer",
                    ...TYPE.body, color: "var(--text)",
                  }}
                  title="Load this mix back into the sliders"
                >
                  {mix.label}
                </button>
                <button
                  type="button"
                  onClick={async () => onChanged((await removeLabMix(mix.id)).mixes)}
                  aria-label={`Remove ${mix.label}`}
                  style={{
                    appearance: "none", background: "none", border: "none",
                    color: "var(--muted)", cursor: "pointer", fontSize: "0.8rem", padding: "0 3px",
                  }}
                >
                  ×
                </button>
              </div>
            ))}
            <button
              type="button"
              onClick={compare}
              disabled={selected.length < 2 || busy}
              style={{
                appearance: "none", background: "transparent",
                border: "1px solid var(--border)", borderRadius: 7,
                padding: "5px 9px", fontSize: "0.72rem", marginTop: 3,
                color: selected.length >= 2 ? "var(--accent)" : "var(--muted)",
                cursor: selected.length >= 2 ? "pointer" : "not-allowed",
              }}
            >
              Compare {selected.length >= 2 ? `${selected.length} mixes` : "— pick two or more"}
            </button>
          </div>
        )}

        {comparison && <ComparisonTable rows={comparison} windowNote={windowNote} />}
      </div>
    </Card>
  );
}

function ComparisonTable({
  rows,
  windowNote,
}: {
  rows: { label: string; result: LabBacktest }[];
  windowNote: string | null;
}) {
  const metrics: { label: string; render: (r: LabBacktest) => string; tone?: boolean }[] = [
    { label: "Window", render: (r) => `${r.window.months}mo` },
    { label: "Per year", render: (r) => (r.annualised_return === null ? "—" : signedPct(r.annualised_return, 2)) },
    { label: "Volatility", render: (r) => (r.volatility === null ? "—" : pct(r.volatility, 1)) },
    { label: "Sharpe", render: (r) => (r.sharpe === null ? "—" : r.sharpe.toFixed(2)) },
    { label: "Deepest fall", render: (r) => signedPct(r.drawdown.max_drawdown, 1), tone: true },
  ];

  return (
    <div style={{ display: "grid", gap: SPACE.sm, marginTop: SPACE.sm }}>
      {windowNote && <Caveat>{windowNote}</Caveat>}
      <div style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.72rem" }}>
          <thead>
            <tr style={{ borderBottom: "1px solid var(--border)" }}>
              <th scope="col" style={{ ...TYPE.microLabel, textAlign: "left", padding: "5px 6px" }} />
              {rows.map((r) => (
                <th key={r.label} scope="col" style={{ ...TYPE.microLabel, textAlign: "right", padding: "5px 6px" }}>
                  {r.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {metrics.map((metric) => (
              <tr key={metric.label} style={{ borderBottom: "1px solid var(--border-soft)" }}>
                <th scope="row" style={{ textAlign: "left", padding: "5px 6px", ...TYPE.caption, color: "var(--text-2)" }}>
                  {metric.label}
                </th>
                {rows.map((r) => (
                  <td
                    key={r.label}
                    style={{
                      textAlign: "right", padding: "5px 6px",
                      fontVariantNumeric: "tabular-nums",
                      color: metric.tone ? "var(--tone-bad)" : "var(--text)",
                    }}
                  >
                    {r.result?.ok ? metric.render(r.result) : "—"}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Caveat>
        Unranked, in the order you saved them. Which of these suits you depends on what
        you would do in the month the deepest fall happened.
      </Caveat>
    </div>
  );
}
