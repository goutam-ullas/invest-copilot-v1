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

type Tone = "good" | "warn" | "bad" | "muted";
const TONE_COLOR: Record<Tone, string> = {
  good: "var(--tone-good, var(--text))",
  warn: "var(--tone-warn, #fbbf24)",
  bad: "var(--tone-bad, #f87171)",
  muted: "var(--muted)",
};
// Tinted-chip styles for the Quality band — color IS the signal here (the whole
// column exists to convey the quality read), so a tone-filled pill is on-brief,
// not christmas-tree noise. "Average" stays neutral so only the strong/weak
// bands draw the eye.
const TONE_CHIP: Record<Tone, { bg: string; border: string }> = {
  good: { bg: "var(--tone-good-bg, var(--bg-inset))", border: "var(--tone-good-border, var(--border))" },
  warn: { bg: "var(--tone-warn-bg, var(--bg-inset))", border: "var(--tone-warn-border, var(--border))" },
  bad: { bg: "var(--tone-bad-bg, var(--bg-inset))", border: "var(--tone-bad-border, var(--border))" },
  muted: { bg: "var(--bg-inset)", border: "var(--border)" },
};

// ── Quality factor: a SECTOR-RELATIVE z-score, NOT a 0-1 grade ─────────────
// The screener writes `score_quality` as a sector-neutral z-score (mean 0
// within each sector cohort, roughly -3..+3 — see screener.py `_safe_zscore`/
// `_rank_normal`). A negative just means "below this sector's average", so the
// old `score * 100` rendered meaningless signed integers (JNJ -25, T -58) that
// a non-pro can't read. Convert the z to a sector percentile (0-100) and a
// plain-English band so the cell answers "where does this land vs peers?".
function normalCdf(z: number): number {
  // Φ(z) via Abramowitz & Stegun 7.1.26 — no dependency, ~1e-7 accuracy.
  const t = 1 / (1 + 0.2316419 * Math.abs(z));
  const d = 0.3989422804014327 * Math.exp((-z * z) / 2);
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))));
  return z > 0 ? 1 - p : p;
}
type QualityBand = { pct: number; label: string; tone: Tone } | null;
function qualityBand(z: number | null): QualityBand {
  if (z == null) return null;
  const pct = Math.round(normalCdf(z) * 100); // sector percentile, 0-100
  // Bands by z (≈ percentile): ≥0.52→top ~30%, ≤-1.28→bottom ~10%.
  if (z >= 0.52) return { pct, label: "Strong", tone: "good" };
  if (z > -0.52) return { pct, label: "Average", tone: "muted" };
  if (z > -1.28) return { pct, label: "Weak", tone: "warn" };
  return { pct, label: "Weak", tone: "bad" };
}
function ordinal(n: number): string {
  const s = ["th", "st", "nd", "rd"];
  const v = n % 100;
  return n + (s[(v - 20) % 10] || s[v] || s[0]);
}

// ── Per-symbol Dawo coverage (optional) ───────────────────────────────────
// A screen can surface names Dawo hasn't analysed, so a full OpportunityCard
// isn't always possible — but where the caller already holds a verdict (e.g.
// the Idea Studio passes the loaded opportunities), we mark covered symbols
// with a tone dot so the verdict-first promise carries into the screen view.
type CoverageEntry = { view?: string | null; conviction?: number | null };
function viewTone(view?: string | null): Tone {
  const v = (view || "").toUpperCase();
  if (v.includes("POS")) return "good";
  if (v.includes("NEG")) return "bad";
  if (v.includes("NEU")) return "muted";
  return "muted";
}

const COLUMNS: { key: SortKey; label: string; align: "left" | "right"; term?: GlossaryTerm }[] = [
  { key: "symbol", label: "Symbol", align: "left" },
  { key: "market_cap", label: "Mkt Cap", align: "right", term: "market_cap" },
  { key: "pe_fwd", label: "Fwd P/E", align: "right", term: "pe_fwd" },
  { key: "ev_ebitda", label: "EV/EBITDA", align: "right", term: "ev_ebitda" },
  { key: "div_yield", label: "Div Yld", align: "right", term: "div_yield" },
  { key: "score_quality", label: "Quality", align: "right", term: "factor_quality" },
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
  coverage,
}: {
  results: ScreenerRow[];
  totalMatches?: number;
  /** The user's natural-language screen query, if available — shown as context. */
  query?: string;
  onOpenResearch?: (symbol: string) => void;
  /** Optional Dawo verdict per symbol (keyed by UPPERCASE ticker). Symbols
   *  present here render a small tone dot, carrying the verdict-first read
   *  into the screen view. Absent → no dot (a screen can return uncovered
   *  names, so this is best-effort, never required). */
  coverage?: Record<string, CoverageEntry>;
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
      // score_quality is rendered as a band chip in the row body, not here.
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
          <div className="rd-display" style={{ fontSize: "0.82rem", fontWeight: 600, color: "var(--text)" }}>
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
              const band = qualityBand(num(row.score_quality));
              const cov = coverage?.[(row.symbol || "").toUpperCase()];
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
                    const isNumericCol = col.key !== "symbol" && !isQuality;
                    const color = col.key === "symbol" ? "var(--text)" : "var(--muted)";
                    return (
                      <td
                        key={col.key}
                        className={isNumericCol ? "rd-num" : undefined}
                        style={{
                          textAlign: col.align,
                          padding: "5px 8px",
                          borderBottom: "1px solid var(--border)",
                          color,
                          fontWeight: col.key === "symbol" ? 600 : 400,
                          fontVariantNumeric: col.key === "symbol" ? undefined : "tabular-nums",
                        }}
                      >
                        {col.key === "symbol" ? (
                          <span style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            {cov?.view && (
                              <span
                                aria-hidden="true"
                                title={`Dawo's view: ${(cov.view || "").toUpperCase()}${
                                  cov.conviction != null ? ` · conviction ${Math.round(cov.conviction)}` : ""
                                }`}
                                style={{
                                  width: 7, height: 7, borderRadius: "50%", flexShrink: 0,
                                  background: TONE_COLOR[viewTone(cov.view)],
                                }}
                              />
                            )}
                            <span>{row.symbol}</span>
                            {row.sector && (
                              <span style={{ fontSize: "0.65rem", opacity: 0.5 }}>
                                {row.sector.split(" ")[0]}
                              </span>
                            )}
                          </span>
                        ) : isQuality ? (
                          band ? (
                            <span
                              title={`${ordinal(band.pct)} percentile on quality within its sector${
                                band.tone === "good" ? " — top tier"
                                : band.tone === "muted" ? " — middle of the pack"
                                : " — below its sector peers"
                              }`}
                              style={{
                                display: "inline-block",
                                padding: "1px 7px",
                                borderRadius: 5,
                                fontSize: "0.68rem",
                                fontWeight: 600,
                                color: TONE_COLOR[band.tone],
                                background: TONE_CHIP[band.tone].bg,
                                border: `1px solid ${TONE_CHIP[band.tone].border}`,
                              }}
                            >
                              {band.label}
                            </span>
                          ) : (
                            <span style={{ color: "var(--muted)" }}>—</span>
                          )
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
