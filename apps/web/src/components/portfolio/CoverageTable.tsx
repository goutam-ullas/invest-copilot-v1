"use client";

/**
 * The Portfolio tab's reason for existing: which of these holdings have you
 * actually decided about? One row per holding: weight and P&L, then what the
 * read supplies (newest print, what the price needs) and the view you
 * recorded, or none. The readout above it is the north star as a sentence.
 * Nothing here is a verdict; the view column is yours.
 */
import React, { useEffect, useState } from "react";
import { getConvictionCoverage } from "@/lib/client";
import type { ConvictionCoverage } from "@/lib/types";

const fmtPct = (v: number | null | undefined, digits = 1) =>
  v == null || Number.isNaN(v) ? "—" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(digits)}%`;
const fmtW = (v: number | null | undefined) => (v == null ? "—" : `${v.toFixed(1)}%`);
const fmtPnl = (v: number | null | undefined) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(0)}%`);
const fmtDate = (d?: string | null) => {
  if (!d) return "—";
  try { return new Date(d + "T00:00:00").toLocaleDateString(undefined, { month: "short", day: "numeric" }); } catch { return d; }
};

export function CoverageTable({ onOpen, initial }: { onOpen?: (symbol: string) => void; initial?: ConvictionCoverage | null }) {
  const [data, setData] = useState<ConvictionCoverage | null>(initial ?? null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (initial) return;
    let alive = true;
    getConvictionCoverage().then((r) => { if (alive) setData(r); }).catch((e) => { if (alive) setError(e?.message || "could not load"); });
    return () => { alive = false; };
  }, [initial]);
  if (error) return <p className="portfolioMuted" style={{ fontSize: "0.85rem", color: "var(--muted)" }}>Coverage could not be loaded: {error}.</p>;
  if (!data) return <p style={{ fontSize: "0.85rem", color: "var(--muted)" }}>Loading your holdings…</p>;
  const rows = data.holdings || [];
  const cov = data.coverage;
  if (rows.length === 0) return <p style={{ fontSize: "0.85rem", color: "var(--muted)" }}>No holdings yet. Connect a broker or import a CSV and each name gets a read.</p>;
  const muted: React.CSSProperties = { color: "var(--text-2, var(--muted))", fontSize: "0.85rem" };
  return (
    <div>
      {cov && (
        <p style={{ fontSize: "0.95rem", color: "var(--text-2, var(--text))", margin: "0 0 10px", lineHeight: 1.5 }}>
          <b>{cov.n_with_view} of {cov.n_holdings}</b> holdings, <b>{cov.money_pct.toFixed(0)}%</b> of the money, have a view you recorded.
          {cov.n_with_read < cov.n_holdings ? <span style={muted}> {cov.n_holdings - cov.n_with_read} {cov.n_holdings - cov.n_with_read === 1 ? "name has" : "names have"} no read yet.</span> : null}
        </p>
      )}
      <div style={{ overflowX: "auto" }}>
        <table className="landingStressTable" style={{ width: "100%", fontSize: "0.84rem" }} aria-label="holdings and recorded views">
          <thead>
            <tr>
              <th>Holding</th><th>Rests on · what the price needs</th><th>Against the bar</th><th style={{ textAlign: "right" }}>Your bar</th><th>Your view</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((h) => {
              const needs = h.read?.common_growth_delta;
              const v = h.view;
              const r = h.rests_on;
              const tone = (st?: string | null) => st === "cleared" || st === "above" ? "var(--tone-good)" : st === "below" ? "var(--tone-bad)" : "var(--muted)";
              const level = (x: number | null | undefined) => (x == null ? "—" : `${x > 0 ? "+" : ""}${(x * 100).toFixed(0)}%`);
              const line2: React.CSSProperties = { ...muted, display: "block", marginTop: 3, fontSize: "var(--fs-app-small, 0.85rem)" };
              return (
                <tr key={h.symbol} onClick={() => onOpen?.(h.symbol)} style={{ cursor: onOpen ? "pointer" : undefined, verticalAlign: "top" }}
                    title={onOpen ? `Open the read on ${h.symbol}` : undefined}>
                  <td style={{ fontWeight: 600, whiteSpace: "nowrap" }}>
                    {h.symbol}
                    {h.structure ? null : <span style={{ ...muted, fontWeight: 400 }}> · no read yet</span>}
                    <span className="rd-num" style={{ ...line2, fontWeight: 400 }}>
                      {fmtW(h.weight_pct)}
                      {h.unrealized_pnl_pct != null ? <> · <span style={{ color: h.unrealized_pnl_pct >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>{fmtPnl(h.unrealized_pnl_pct)}</span></> : null}
                    </span>
                  </td>
                  <td style={{ minWidth: 220 }} title={needs != null ? `every priced growth line ${fmtPct(needs)} a year vs its trend for today's price to hold; at trend ${h.read?.trend_price?.toFixed(0) ?? "—"} vs spot ${h.read?.spot?.toFixed(0) ?? "—"}` : undefined}>
                    {r ? (
                      <>
                        <span style={{ color: "var(--text)" }}>{r.label}</span>
                        <span className="rd-num" style={line2}>
                          {r.bar != null
                            ? <><b style={{ color: "var(--accent-text, var(--accent))" }}>needs {level(r.bar)}</b> · trend {level(r.trend)} · print {level(r.last_print)}</>
                            : <>can&apos;t reach it alone · trend {level(r.trend)} · print {level(r.last_print)}</>}
                        </span>
                      </>
                    ) : <span style={muted}>—</span>}
                  </td>
                  <td>{r && r.bar != null ? <b style={{ color: tone(r.state) }}>{r.state}</b> : <span style={muted}>—</span>}</td>
                  <td className="rd-num" style={{ textAlign: "right", color: "var(--tone-info, #a78bfa)", whiteSpace: "nowrap" }}>
                    {r?.your_bar != null ? <>{level(r.your_bar)}{r.your_state ? <span style={{ ...muted, marginLeft: 4 }}>{r.your_state}</span> : null}</> : <span style={muted}>—</span>}
                  </td>
                  <td>
                    {v?.stance
                      ? <><b style={{ textTransform: "uppercase" }}>{v.stance}</b> <span style={muted}>{fmtDate(v.created_at)}</span>{v.revisit ? <span style={line2}>revisit: {v.revisit}</span> : null}</>
                      : <span style={{ ...muted, color: "var(--accent-text, var(--accent))" }}>no view recorded →</span>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {(data.shared_dependencies?.length ?? 0) > 0 && (
        <p data-testid="shared-dependencies" style={{ fontSize: "0.86rem", color: "var(--text-2, var(--text))", margin: "10px 0 0", lineHeight: 1.5 }}>
          <b>Shared dependency:</b>{" "}
          {data.shared_dependencies!.slice(0, 3).map((d, i) => (
            <span key={d.counterparty}>{i > 0 ? "; " : ""}{d.symbols.join(", ")} rest on claims from <b>{d.counterparty}</b> ({d.weight_pct.toFixed(0)}% of the book)</span>
          ))}.
        </p>
      )}
      <p style={{ ...muted, marginTop: 8 }}>Rests on: the driver that moves the price most, and the rate today&apos;s price needs from it next year (easing after), with the rest at trend. Against the bar: where the last print landed. Your bar is the rate you typed on the name&apos;s page; Dawo watches the next print against the bar on the day it prints.</p>
    </div>
  );
}
