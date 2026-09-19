"use client";

import { useEffect, useState } from "react";
import { analystResearch } from "@/lib/client";

type SymbolData = {
  symbol: string;
  verdict: string;
  conviction: number | null;
  upside_pct: number | null;
  pe_fwd: number | null;
  ev_ebitda: number | null;
  fcf_yield: number | null;
  market_cap: number | null;
  beta: number | null;
  bull_prob: number | null;
};

function verdictLabel(view: string | undefined | null) {
  if (view === "POSITIVE") return "Model above price";
  if (view === "NEGATIVE") return "Model below price";
  if (view === "NEUTRAL") return "Near model range";
  return "—";
}

function verdictColor(view: string | undefined | null) {
  if (view === "POSITIVE") return "var(--tone-good, #4ade80)";
  if (view === "NEGATIVE") return "var(--tone-bad, #f87171)";
  return "var(--muted)";
}

function fmtCap(v: number | null | undefined): string {
  if (v == null) return "—";
  if (v >= 1e12) return `$${(v / 1e12).toFixed(1)}T`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(0)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(0)}M`;
  return `$${v.toFixed(0)}`;
}

function fmtNum(v: number | null | undefined, decimals = 1): string {
  if (v == null) return "—";
  return v.toFixed(decimals);
}

function fmtPct(v: number | null | undefined): string {
  if (v == null) return "—";
  const n = typeof v === "number" ? v : 0;
  return `${n > 0 ? "+" : ""}${(n * 100).toFixed(0)}%`;
}

type MetricRow = {
  label: string;
  key: keyof SymbolData;
  format: (v: any) => string;
  higherIsBetter?: boolean;
  colorFn?: (v: any) => string;
};

const METRIC_ROWS: MetricRow[] = [
  { label: "Model gap", key: "verdict", format: verdictLabel, colorFn: verdictColor },
  { label: "Evidence score", key: "conviction", format: (v) => (v != null ? `${v}%` : "—"), higherIsBetter: true },
  { label: "Upside", key: "upside_pct", format: fmtPct, higherIsBetter: true },
  { label: "Fwd P/E", key: "pe_fwd", format: (v) => fmtNum(v), higherIsBetter: false },
  { label: "EV/EBITDA", key: "ev_ebitda", format: (v) => fmtNum(v), higherIsBetter: false },
  { label: "FCF Yield", key: "fcf_yield", format: (v) => (v != null ? `${(v * 100).toFixed(1)}%` : "—"), higherIsBetter: true },
  { label: "Market Cap", key: "market_cap", format: fmtCap },
  { label: "Beta", key: "beta", format: (v) => fmtNum(v, 2) },
  { label: "Bull Prob", key: "bull_prob", format: (v) => (v != null ? `${(v * 100).toFixed(0)}%` : "—"), higherIsBetter: true },
];

function extractData(res: any): SymbolData {
  const r = res?.research || {};
  const n = res?.narrative || {};
  const ps = res?.price_snapshot || {};
  const sig = res?.signals || {};
  const d = res?.debate?.adjudication || {};
  return {
    symbol: r.symbol || "",
    verdict: r.analyst_view || r.view || "",
    conviction: r.conviction ?? n.conviction ?? null,
    upside_pct: res?.upside_pct ?? r.upside_pct ?? null,
    pe_fwd: sig.pe_fwd ?? ps.pe_fwd ?? null,
    ev_ebitda: sig.ev_ebitda ?? null,
    fcf_yield: sig.fcf_yield ?? null,
    market_cap: ps.market_cap ?? null,
    beta: ps.beta ?? null,
    bull_prob: d.probability_bull ?? res?.debate?.probability_bull ?? null,
  };
}

export function CompareTable({
  symbols,
  onClose,
  onOpenResearch,
}: {
  symbols: string[];
  onClose: () => void;
  onOpenResearch?: (symbol: string) => void;
}) {
  const [data, setData] = useState<Record<string, SymbolData>>({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    Promise.allSettled(symbols.map((s) => analystResearch(s)))
      .then((results) => {
        if (cancelled) return;
        const map: Record<string, SymbolData> = {};
        results.forEach((r, i) => {
          if (r.status === "fulfilled" && r.value) {
            const d = extractData(r.value);
            d.symbol = symbols[i];
            map[symbols[i]] = d;
          } else {
            map[symbols[i]] = { symbol: symbols[i], verdict: "", conviction: null, upside_pct: null, pe_fwd: null, ev_ebitda: null, fcf_yield: null, market_cap: null, beta: null, bull_prob: null };
          }
        });
        setData(map);
      })
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, [symbols]);

  if (loading) {
    return (
      <div style={{ padding: "16px 0", textAlign: "center" }}>
        <div style={{ fontSize: "0.84rem", color: "var(--muted)" }}>
          Loading comparison for {symbols.join(", ")}...
        </div>
      </div>
    );
  }

  return (
    <div style={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 14, padding: "16px 20px", marginBottom: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
        <span style={{ fontSize: "0.72rem", fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.08em", color: "var(--accent, #1A8FD4)" }}>
          Compare ({symbols.length})
        </span>
        <button
          onClick={onClose}
          style={{ background: "none", border: "none", color: "var(--muted)", cursor: "pointer", fontSize: "0.8rem", padding: "2px 6px" }}
        >
          Close
        </button>
      </div>
      <div style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.8rem" }}>
          <thead>
            <tr>
              <th style={{ textAlign: "left", padding: "6px 10px", borderBottom: "1px solid var(--border)", color: "var(--muted)", fontWeight: 600, fontSize: "0.7rem" }}>
                Metric
              </th>
              {symbols.map((s) => (
                <th
                  key={s}
                  onClick={() => onOpenResearch?.(s)}
                  style={{
                    textAlign: "right",
                    padding: "6px 10px",
                    borderBottom: "1px solid var(--border)",
                    color: "var(--accent, #1A8FD4)",
                    fontWeight: 700,
                    fontSize: "0.82rem",
                    cursor: onOpenResearch ? "pointer" : "default",
                  }}
                >
                  {s}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {METRIC_ROWS.map((row) => {
              // Find best value for highlighting
              const values = symbols.map((s) => data[s]?.[row.key]);
              const numericVals = values.filter((v): v is number => typeof v === "number");
              let bestIdx = -1;
              if (row.higherIsBetter != null && numericVals.length >= 2) {
                const best = row.higherIsBetter
                  ? Math.max(...numericVals)
                  : Math.min(...numericVals);
                bestIdx = values.indexOf(best);
              }
              return (
                <tr key={row.label}>
                  <td style={{ padding: "5px 10px", borderBottom: "1px solid var(--border)", color: "var(--muted)", fontWeight: 500, fontSize: "0.75rem" }}>
                    {row.label}
                  </td>
                  {symbols.map((s, i) => {
                    const val = data[s]?.[row.key];
                    const formatted = row.format(val);
                    const isBest = i === bestIdx;
                    const color = row.colorFn ? row.colorFn(val) : isBest ? "var(--tone-good, #4ade80)" : "var(--text)";
                    return (
                      <td
                        key={s}
                        style={{
                          textAlign: "right",
                          padding: "5px 10px",
                          borderBottom: "1px solid var(--border)",
                          color,
                          fontWeight: isBest ? 600 : 400,
                        }}
                      >
                        {formatted}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
