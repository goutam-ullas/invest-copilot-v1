"use client";

/**
 * Rich inline cards for the chat analysis tools:
 *   • SensitivityCard   — sensitivity_analysis (tornado: which assumptions move FV most)
 *   • ReverseDcfCard     — reverse_dcf (what growth the price implies vs consensus)
 *   • BatchWhatIfCard    — batch_whatif / sector_whatif (one scenario across many names)
 *
 * Tokens only; color reserved for genuine signal (up/down moves, sensitivity).
 * Each renders the tool handler's direct result; degrades to a one-line message
 * on error so the chat never shows raw JSON.
 */
import React from "react";
import { Card } from "@/components/ds/Card";

const tag: React.CSSProperties = {
  fontSize: "0.62rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)",
};
const numCell: React.CSSProperties = { fontVariantNumeric: "tabular-nums" };

function money(v: unknown): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return `$${n.toLocaleString(undefined, { maximumFractionDigits: n < 100 ? 1 : 0 })}`;
}
function pct(v: unknown): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  const p = Math.abs(n) <= 1.5 ? n * 100 : n;
  return `${p >= 0 ? "+" : ""}${p.toFixed(1)}%`;
}
function errBox(msg: string) {
  return (
    <Card gap={0} padding="10px 12px" style={{ borderRadius: 10, overflow: "hidden", fontSize: "0.8rem", color: "var(--text-2, var(--text))" }}>
      {msg}
    </Card>
  );
}

// ── sensitivity_analysis ────────────────────────────────────────────────────
type Sens = { assumption: string; price_up?: number; price_down?: number };
export function SensitivityCard({ result }: { result: any }) {
  if (!result || result.error) return errBox(result?.error || "Couldn't run the sensitivity analysis.");
  const base = Number(result.baseline_price);
  const shock = Number(result.shock_pct ?? 0.1);
  const ranked: Sens[] = Array.isArray(result.sensitivities_ranked) ? result.sensitivities_ranked : [];
  const swings = ranked.map((s) => {
    const up = Number.isFinite(Number(s.price_up)) && base ? (Number(s.price_up) / base - 1) * 100 : 0;
    const dn = Number.isFinite(Number(s.price_down)) && base ? (Number(s.price_down) / base - 1) * 100 : 0;
    return { label: prettyAssumption(s.assumption), up, dn, span: Math.abs(up) + Math.abs(dn) };
  });
  const maxSpan = Math.max(1, ...swings.map((s) => s.span));
  return (
    <Card gap={0} padding="0" style={{ borderRadius: 10, overflow: "hidden" }}>
      <div style={{ padding: "11px 13px 8px", display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <span className="rd-sechead" style={tag}>Sensitivity · {result.symbol}</span>
        <span className="rd-num" style={{ fontSize: "0.68rem", color: "var(--muted)", ...numCell }}>
          ±{(shock * 100).toFixed(0)}% shocks · base {money(base)}
        </span>
      </div>
      <div style={{ padding: "2px 13px 10px", display: "flex", flexDirection: "column", gap: 7 }}>
        {swings.map((s, i) => {
          const upW = (Math.abs(s.up) / maxSpan) * 50;
          const dnW = (Math.abs(s.dn) / maxSpan) * 50;
          return (
            <div key={i} style={{ display: "grid", gridTemplateColumns: "100px 1fr 78px", alignItems: "center", gap: 8 }}>
              <span style={{ fontSize: "0.72rem", color: i === 0 ? "var(--text)" : "var(--text-2)", fontWeight: i === 0 ? 600 : 400 }}>{s.label}</span>
              {/* diverging bar centered on baseline */}
              <div style={{ position: "relative", height: 12, display: "flex", justifyContent: "center" }}>
                <div style={{ position: "absolute", left: "50%", top: 0, bottom: 0, width: 1, background: "var(--border-strong, var(--border))" }} />
                <div style={{ position: "absolute", right: "50%", height: 10, top: 1, width: `${dnW}%`, background: "var(--tone-bad-bg, rgba(220,80,80,0.25))", borderRight: "2px solid var(--tone-bad)" }} />
                <div style={{ position: "absolute", left: "50%", height: 10, top: 1, width: `${upW}%`, background: "var(--tone-good-bg, rgba(60,170,110,0.22))", borderLeft: "2px solid var(--tone-good)" }} />
              </div>
              <span className="rd-num" style={{ fontSize: "0.66rem", color: "var(--muted)", textAlign: "right", ...numCell }}>
                {pct(s.dn)} / {pct(s.up)}
              </span>
            </div>
          );
        })}
      </div>
      {result.interpretation && (
        <div style={{ padding: "8px 13px", borderTop: "1px solid var(--border-soft, var(--border))", fontSize: "0.74rem", color: "var(--text)", lineHeight: 1.45 }}>
          {result.interpretation}
        </div>
      )}
    </Card>
  );
}

function prettyAssumption(a: string): string {
  const m: Record<string, string> = {
    base_growth: "Revenue growth", revenue_growth: "Revenue growth", margin_y5: "Margin",
    terminal_growth: "Terminal growth", exit_multiple: "Exit multiple", wacc: "WACC",
  };
  return m[a] || (a || "").replace(/_/g, " ");
}

// ── reverse_dcf ─────────────────────────────────────────────────────────────
export function ReverseDcfCard({ result }: { result: any }) {
  if (!result || result.error) return errBox(result?.error || "Couldn't run the reverse DCF.");
  const implied = result.implied_growth_5y ?? result.market_implied_growth ?? result.implied_revenue_growth;
  const consensus = result.consensus_growth ?? result.consensus_g;
  return (
    <Card gap={0} padding="0" style={{ borderRadius: 10, overflow: "hidden" }}>
      <div style={{ padding: "11px 13px 6px" }}>
        <span className="rd-sechead" style={tag}>What the price implies · {result.symbol}</span>
      </div>
      <div style={{ padding: "0 13px 10px", display: "flex", alignItems: "baseline", gap: 14, flexWrap: "wrap" }}>
        <div>
          <div className="rd-num" style={{ fontSize: "1.15rem", fontWeight: 700, color: "var(--text)", ...numCell }}>{pct(implied)}</div>
          <div style={{ fontSize: "0.62rem", color: "var(--muted)" }}>market-implied 5y growth</div>
        </div>
        {consensus != null && (
          <div>
            <div className="rd-num" style={{ fontSize: "0.95rem", fontWeight: 600, color: "var(--text-2)", ...numCell }}>{pct(consensus)}</div>
            <div style={{ fontSize: "0.62rem", color: "var(--muted)" }}>consensus</div>
          </div>
        )}
        {result.current_price != null && (
          <div>
            <div className="rd-num" style={{ fontSize: "0.95rem", fontWeight: 600, color: "var(--text-2)", ...numCell }}>{money(result.current_price)}</div>
            <div style={{ fontSize: "0.62rem", color: "var(--muted)" }}>at price</div>
          </div>
        )}
      </div>
      {result.interpretation && (
        <div style={{ padding: "8px 13px", borderTop: "1px solid var(--border-soft, var(--border))", fontSize: "0.74rem", color: "var(--text)", lineHeight: 1.45 }}>
          {result.interpretation}
        </div>
      )}
    </Card>
  );
}

// ── batch_whatif / sector_whatif ────────────────────────────────────────────
type Row = { symbol: string; analyst_expected?: number; new_expected?: number; move_pct?: number; answer?: string };
export function BatchWhatIfCard({ result }: { result: any }) {
  if (!result || result.error) return errBox(result?.error || "Couldn't run the scenario.");
  const rows: Row[] = Array.isArray(result.results) ? result.results : [];
  const isSector = result.type === "sector_whatif";
  return (
    <Card gap={0} padding="0" style={{ borderRadius: 10, overflow: "hidden" }}>
      <div style={{ padding: "11px 13px 8px", display: "flex", flexDirection: "column", gap: 3 }}>
        <span className="rd-sechead" style={tag}>{isSector ? `Sector what-if · ${result.sector}` : "What-if · across symbols"}</span>
        {result.clause && (
          <span style={{ fontSize: "0.78rem", color: "var(--text)", lineHeight: 1.4 }}>“{result.clause}”</span>
        )}
      </div>
      <div style={{ padding: "2px 13px 10px" }}>
        {/* Mobile review (C4): horizontal-scroll wrapper so wide many-column
            variants scroll instead of overflowing the page. */}
        <div style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.74rem" }}>
          <thead>
            <tr style={{ color: "var(--muted)", textAlign: "left" }}>
              <th style={{ fontWeight: 600, padding: "5px 0", fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>Symbol</th>
              <th style={{ fontWeight: 600, padding: "5px 8px", textAlign: "right", fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>Base</th>
              <th style={{ fontWeight: 600, padding: "5px 8px", textAlign: "right", fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>Repriced</th>
              <th style={{ fontWeight: 600, padding: "5px 0", textAlign: "right", fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.04em" }}>Move</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const mv = Number(r.move_pct);
              const c = !Number.isFinite(mv) ? "var(--text-2)" : mv > 0.1 ? "var(--tone-good)" : mv < -0.1 ? "var(--tone-bad)" : "var(--text-2)";
              return (
                <tr key={r.symbol} style={{ borderTop: "1px solid var(--border-soft, var(--border))" }}>
                  <td style={{ padding: "6px 0", fontWeight: 600, color: "var(--text)" }}>{r.symbol}</td>
                  <td className="rd-num" style={{ padding: "6px 8px", textAlign: "right", color: "var(--text-2)", ...numCell }}>{money(r.analyst_expected)}</td>
                  <td className="rd-num" style={{ padding: "6px 8px", textAlign: "right", color: "var(--text)", ...numCell }}>{money(r.new_expected)}</td>
                  <td className="rd-num" style={{ padding: "6px 0", textAlign: "right", fontWeight: 600, color: c, ...numCell }}>
                    {Number.isFinite(mv) ? `${mv > 0 ? "+" : ""}${mv.toFixed(1)}%` : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        </div>
        <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: 6, lineHeight: 1.4 }}>
          Repriced fair value vs each name's analyst base case. Each grounded in its own scenario drivers.
        </div>
      </div>
    </Card>
  );
}

// ── assumption_sweep (absolute-range band / grid) ───────────────────────────
const thS: React.CSSProperties = { fontWeight: 600, padding: "5px 4px", fontSize: "0.62rem", textTransform: "uppercase", letterSpacing: "0.04em", color: "var(--muted)" };
function fmtAxis(v: unknown, isPct?: boolean): string {
  const n = Number(v);
  if (!Number.isFinite(n)) return "—";
  return isPct ? `${(n * 100).toFixed(1)}%` : `${n.toFixed(1)}×`;
}
export function SweepCard({ result }: { result: any }) {
  if (!result || result.error || (!result.band && !result.grid)) {
    return errBox(result?.error || result?.answer || "Couldn't run the sweep.");
  }
  const band: any[] | undefined = Array.isArray(result.band) ? result.band : undefined;
  const grid: any[][] | undefined = Array.isArray(result.grid) ? result.grid : undefined;
  return (
    <Card gap={0} padding="0" style={{ borderRadius: 10, overflow: "hidden" }}>
      <div style={{ padding: "11px 13px 8px", display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
        <span className="rd-sechead" style={tag}>Fair value · {result.symbol} · {grid ? `${result.axis1} × ${result.axis2}` : result.axis1}</span>
        <span className="rd-num" style={{ fontSize: "0.66rem", color: "var(--muted)" }}>±{result.range_pp}pp</span>
      </div>
      <div style={{ padding: "2px 13px 10px" }}>
        {band ? (
          /* Mobile review (C4): scroll wrapper for the assumption sweep tables. */
          <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.74rem" }}>
            <thead><tr><th style={{ ...thS, textAlign: "left" }}>{result.axis1}</th><th style={{ ...thS, textAlign: "right" }}>fair value</th></tr></thead>
            <tbody>
              {band.map((c, i) => (
                <tr key={i} style={{ borderTop: "1px solid var(--border-soft, var(--border))" }}>
                  <td className="rd-num" style={{ padding: "6px 0", color: i === 1 ? "var(--text)" : "var(--text-2)", fontWeight: i === 1 ? 600 : 400, ...numCell }}>{fmtAxis(c.v1, result.is_pct1)}{i === 1 ? " · base" : ""}</td>
                  <td className="rd-num" style={{ padding: "6px 0", textAlign: "right", color: "var(--text)", ...numCell }}>{money(c.price)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        ) : grid ? (
          <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.72rem" }}>
            <thead>
              <tr>
                <th style={{ ...thS, textAlign: "left" }}>{result.axis1} ↓ / {result.axis2} →</th>
                {grid[0].map((c: any, j: number) => (
                  <th key={j} className="rd-num" style={{ ...thS, textAlign: "right", color: j === 1 ? "var(--text-2)" : "var(--muted)" }}>{fmtAxis(c.v2, result.is_pct2)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {grid.map((row, i) => (
                <tr key={i} style={{ borderTop: "1px solid var(--border-soft, var(--border))" }}>
                  <td className="rd-num" style={{ padding: "6px 4px 6px 0", color: i === 1 ? "var(--text-2)" : "var(--muted)", fontWeight: i === 1 ? 600 : 400, ...numCell }}>{fmtAxis(row[0].v1, result.is_pct1)}</td>
                  {row.map((c: any, j: number) => {
                    const isBase = i === 1 && j === 1;
                    return (
                      <td key={j} className="rd-num" style={{ padding: "6px 4px", textAlign: "right", color: isBase ? "var(--text)" : "var(--text-2)", fontWeight: isBase ? 700 : 400, ...numCell }}>{money(c.price)}</td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        ) : null}
        <div style={{ fontSize: "0.64rem", color: "var(--muted)", marginTop: 6 }}>
          Fair value at each combination (base centered, ±{result.range_pp}pp absolute).
        </div>
      </div>
    </Card>
  );
}
