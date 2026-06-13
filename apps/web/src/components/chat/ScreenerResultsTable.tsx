"use client";

import { useState, useMemo, useCallback } from "react";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";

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

// Quality score arrives 0-1; display + tone on the 0-100 scale. Higher = better,
// so this is the one column where a good/warn/bad tint is unambiguous (unlike a
// valuation multiple, where "high" can be justified by growth — we deliberately
// leave those neutral to avoid misleading a non-expert).
// House style: color signals "needs attention". A strong score reads as
// neutral-but-bold text (no green christmas-tree); caution lights amber and
// genuine risk lights red, so a scanner can spot the caution/risk band at once.
type Tone = "good" | "warn" | "bad" | "muted";
const TONE_COLOR: Record<Tone, string> = {
  good: "var(--text)",
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--muted)",
};
function toneQuality(score0to100: number | null): Tone {
  if (score0to100 == null) return "muted";
  if (score0to100 >= 70) return "good";
  if (score0to100 >= 40) return "warn";
  return "bad";
}

const COLUMNS: { key: SortKey; label: string; align: "left" | "right"; term?: GlossaryTerm }[] = [
  { key: "symbol", label: "Symbol", align: "left" },
  { key: "market_cap", label: "Mkt Cap", align: "right" },
  { key: "pe_fwd", label: "Fwd P/E", align: "right", term: "pe_fwd" },
  { key: "ev_ebitda", label: "EV/EBITDA", align: "right", term: "ev_ebitda" },
  { key: "div_yield", label: "Div Yld", align: "right", term: "div_yield" },
  { key: "score_quality", label: "Quality", align: "right", term: "quality_score" },
];

// ── Verdict synthesis ──────────────────────────────────────────────────
// The backend screener returns no plain-English summary, so we synthesize a
// scannable, honest headline from the rows themselves: count, dominant sector,
// how the group is priced, and a standout. This is the "verdict first" line a
// non-professional reads before the table of numbers.
function buildVerdict(rows: ScreenerRow[], totalMatches?: number): { headline: string; detail: string } | null {
  if (!rows.length) return null;
  const n = totalMatches ?? rows.length;

  // Dominant sector
  const sectorCounts = new Map<string, number>();
  for (const r of rows) {
    const s = r.sector?.split(" ")[0];
    if (s) sectorCounts.set(s, (sectorCounts.get(s) || 0) + 1);
  }
  let topSector: string | null = null;
  let topSectorN = 0;
  for (const [s, c] of sectorCounts) if (c > topSectorN) { topSector = s; topSectorN = c; }

  // Valuation character (median forward P/E)
  const pes = rows.map((r) => num(r.pe_fwd)).filter((x): x is number => x != null && x > 0).sort((a, b) => a - b);
  const medianPe = pes.length ? pes[Math.floor(pes.length / 2)] : null;
  const valueChar =
    medianPe == null ? null
    : medianPe < 15 ? "cheaply valued as a group"
    : medianPe <= 25 ? "fairly valued as a group"
    : "priced for growth";

  // Cheapest standout
  let cheapest: ScreenerRow | null = null;
  let cheapestPe = Infinity;
  for (const r of rows) {
    const pe = num(r.pe_fwd);
    if (pe != null && pe > 0 && pe < cheapestPe) { cheapest = r; cheapestPe = pe; }
  }

  const headline = `${n} ${n === 1 ? "stock matches" : "stocks match"} your screen`;
  const parts: string[] = [];
  if (topSector && topSectorN > 1) parts.push(`mostly ${topSector} (${topSectorN})`);
  if (medianPe != null && valueChar) parts.push(`median forward P/E ${medianPe.toFixed(0)}× — ${valueChar}`);
  if (cheapest && Number.isFinite(cheapestPe)) parts.push(`cheapest: ${cheapest.symbol} (${cheapestPe.toFixed(0)}×)`);
  const detail = parts.length ? parts.join(" · ") : "Sorted by market cap.";
  return { headline, detail };
}

export function ScreenerResultsTable({
  results,
  totalMatches,
  query,
  onOpenResearch,
}: {
  results: ScreenerRow[];
  totalMatches?: number;
  /** The user's natural-language screen query, if available — shown as context. */
  query?: string;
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

  const verdict = useMemo(() => buildVerdict(results, totalMatches), [results, totalMatches]);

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
      {/* Verdict-first band — plain-English headline before any numbers, so a
          non-expert understands the result at a glance. */}
      {verdict && (
        <div
          style={{
            padding: "8px 10px",
            marginBottom: 8,
            background: "var(--card2, var(--bg-inset))",
            border: "1px solid var(--border-soft, var(--border))",
            borderRadius: 8,
          }}
        >
          <div style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>
            {verdict.headline}
          </div>
          {query && (
            <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2, fontStyle: "italic" }}>
              “{query}”
            </div>
          )}
          <div style={{ fontSize: "0.72rem", color: "var(--text-2, var(--muted))", marginTop: 4, lineHeight: 1.45 }}>
            {verdict.detail}
          </div>
          {onOpenResearch && (
            <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>
              Click any stock to open full research.
            </div>
          )}
        </div>
      )}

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
                  scope="col"
                  aria-sort={sortKey === col.key ? (sortDir === "asc" ? "ascending" : "descending") : "none"}
                  onClick={() => handleSort(col.key)}
                  style={{
                    textAlign: col.align,
                    padding: "6px 8px",
                    borderBottom: "1px solid var(--border)",
                    color: sortKey === col.key ? "var(--text)" : "var(--muted)",
                    fontWeight: 600,
                    fontSize: "0.7rem",
                    letterSpacing: "0.04em",
                    textTransform: "uppercase",
                    cursor: "pointer",
                    userSelect: "none",
                    whiteSpace: "nowrap",
                  }}
                >
                  <span
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 3,
                      justifyContent: col.align === "right" ? "flex-end" : "flex-start",
                    }}
                  >
                    {col.label}
                    {col.term && (
                      // Stop propagation so tapping the (?) opens the glossary
                      // tooltip without also triggering a column sort.
                      <span onClick={(e) => e.stopPropagation()} style={{ textTransform: "none", letterSpacing: "normal" }}>
                        <Jargon term={col.term} iconOnly />
                      </span>
                    )}
                    {sortKey === col.key && (
                      <span aria-hidden="true" style={{ marginLeft: 1, fontSize: "0.6rem" }}>
                        {sortDir === "asc" ? "▲" : "▼"}
                      </span>
                    )}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.map((row) => {
              const qualityPct = (() => {
                const q = num(row.score_quality);
                return q != null ? q * 100 : null;
              })();
              return (
                <tr
                  key={row.symbol}
                  onClick={() => onOpenResearch?.(row.symbol)}
                  style={{ cursor: onOpenResearch ? "pointer" : "default" }}
                  onMouseEnter={(e) => (e.currentTarget.style.background = "var(--bg-inset)")}
                  onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
                >
                  {COLUMNS.map((col) => {
                    const isQuality = col.key === "score_quality";
                    const color =
                      col.key === "symbol" ? "var(--text)"
                      : isQuality ? TONE_COLOR[toneQuality(qualityPct)]
                      : "var(--muted)";
                    return (
                      <td
                        key={col.key}
                        style={{
                          textAlign: col.align,
                          padding: "5px 8px",
                          borderBottom: "1px solid var(--border)",
                          color,
                          fontWeight: col.key === "symbol" || isQuality ? 600 : 400,
                          fontVariantNumeric: col.key === "symbol" ? undefined : "tabular-nums",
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
