"use client";

import { useState, useMemo, useCallback } from "react";

type ScreenerRow = {
  symbol: string;
  sector?: string;
  industry?: string;
  market_cap?: number | null;
  pe_fwd?: number | null;
  ev_ebitda?: number | null;
  div_yield?: number | null;
  score_quality?: number | null;
  score_value?: number | null;
  score_growth?: number | null;
  price?: number | null;
};

type SortKey = "symbol" | "market_cap" | "pe_fwd" | "ev_ebitda" | "div_yield" | "score_quality";
type SortDir = "asc" | "desc";

// Backend can serialize numeric DB columns as strings (Decimal → str via the
// SSE json default). Coerce defensively so we never call .toFixed on a string
// (which throws a TypeError and crashes the whole chat via the error boundary).
function num(v: unknown): number | null {
  if (v == null || v === "") return null;
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : null;
}

function fmtCap(v: number | string | null | undefined): string {
  const n = num(v);
  if (n == null) return "—";
  if (n >= 1e12) return `$${(n / 1e12).toFixed(1)}T`;
  if (n >= 1e9) return `$${(n / 1e9).toFixed(0)}B`;
  if (n >= 1e6) return `$${(n / 1e6).toFixed(0)}M`;
  return `$${n.toFixed(0)}`;
}

function fmtNum(v: number | string | null | undefined, decimals = 1): string {
  const n = num(v);
  if (n == null) return "—";
  return n.toFixed(decimals);
}

function fmtPct(v: number | string | null | undefined): string {
  const n = num(v);
  if (n == null) return "—";
  return `${(n * 100).toFixed(1)}%`;
}

const COLUMNS: { key: SortKey; label: string; align: "left" | "right" }[] = [
  { key: "symbol", label: "Symbol", align: "left" },
  { key: "market_cap", label: "Mkt Cap", align: "right" },
  { key: "pe_fwd", label: "Fwd P/E", align: "right" },
  { key: "ev_ebitda", label: "EV/EBITDA", align: "right" },
  { key: "div_yield", label: "Div Yld", align: "right" },
  { key: "score_quality", label: "Quality", align: "right" },
];

export function ScreenerResultsTable({
  results,
  totalMatches,
  onOpenResearch,
}: {
  results: ScreenerRow[];
  totalMatches?: number;
  onOpenResearch?: (symbol: string) => void;
}) {
  const [sortKey, setSortKey] = useState<SortKey>("market_cap");
  const [sortDir, setSortDir] = useState<SortDir>("desc");

  const handleSort = useCallback(
    (key: SortKey) => {
      if (sortKey === key) {
        setSortDir((d) => (d === "asc" ? "desc" : "asc"));
      } else {
        setSortKey(key);
        setSortDir(key === "symbol" ? "asc" : "desc");
      }
    },
    [sortKey]
  );

  const sorted = useMemo(() => {
    const items = [...results];
    items.sort((a, b) => {
      const av = a[sortKey];
      const bv = b[sortKey];
      if (av == null && bv == null) return 0;
      if (av == null) return 1;
      if (bv == null) return -1;
      let cmp: number;
      if (sortKey === "symbol") {
        cmp = String(av).localeCompare(String(bv));
      } else {
        // Numeric columns may arrive as strings (Decimal serialization);
        // compare as numbers, not lexically.
        cmp = (num(av) ?? 0) - (num(bv) ?? 0);
      }
      return sortDir === "asc" ? cmp : -cmp;
    });
    return items;
  }, [results, sortKey, sortDir]);

  const formatCell = (row: ScreenerRow, key: SortKey): string => {
    switch (key) {
      case "symbol":
        return row.symbol;
      case "market_cap":
        return fmtCap(row.market_cap);
      case "pe_fwd":
        return fmtNum(row.pe_fwd);
      case "ev_ebitda":
        return fmtNum(row.ev_ebitda);
      case "div_yield":
        return fmtPct(row.div_yield);
      case "score_quality": {
        const q = num(row.score_quality);
        return q != null ? `${(q * 100).toFixed(0)}` : "—";
      }
      default:
        return "—";
    }
  };

  return (
    <div style={{ marginTop: 6 }}>
      {totalMatches != null && totalMatches > results.length && (
        <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginBottom: 6 }}>
          Showing {results.length} of {totalMatches} matches
        </div>
      )}
      <div style={{ overflowX: "auto" }}>
        <table
          style={{
            width: "100%",
            borderCollapse: "collapse",
            fontSize: "0.78rem",
            lineHeight: 1.4,
          }}
        >
          <thead>
            <tr>
              {COLUMNS.map((col) => (
                <th
                  key={col.key}
                  onClick={() => handleSort(col.key)}
                  style={{
                    textAlign: col.align,
                    padding: "6px 8px",
                    borderBottom: "1px solid var(--border)",
                    color: sortKey === col.key ? "var(--accent, #1A8FD4)" : "var(--muted)",
                    fontWeight: 600,
                    fontSize: "0.7rem",
                    letterSpacing: "0.04em",
                    textTransform: "uppercase",
                    cursor: "pointer",
                    userSelect: "none",
                    whiteSpace: "nowrap",
                  }}
                >
                  {col.label}
                  {sortKey === col.key && (
                    <span style={{ marginLeft: 3, fontSize: "0.6rem" }}>
                      {sortDir === "asc" ? "▲" : "▼"}
                    </span>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.map((row) => (
              <tr
                key={row.symbol}
                onClick={() => onOpenResearch?.(row.symbol)}
                style={{ cursor: onOpenResearch ? "pointer" : "default" }}
                onMouseEnter={(e) => (e.currentTarget.style.background = "rgba(255,255,255,0.03)")}
                onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
              >
                {COLUMNS.map((col) => (
                  <td
                    key={col.key}
                    style={{
                      textAlign: col.align,
                      padding: "5px 8px",
                      borderBottom: "1px solid rgba(255,255,255,0.04)",
                      color: col.key === "symbol" ? "var(--text)" : "var(--muted)",
                      fontWeight: col.key === "symbol" ? 600 : 400,
                    }}
                  >
                    {col.key === "symbol" ? (
                      <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        <span>{row.symbol}</span>
                        {row.sector && (
                          <span style={{ fontSize: "0.65rem", opacity: 0.5 }}>
                            {row.sector.split(" ")[0]}
                          </span>
                        )}
                      </span>
                    ) : (
                      formatCell(row, col.key)
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
