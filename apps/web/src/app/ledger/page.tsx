"use client";
/**
 * /ledger — the forward record, building in public (2026-09-11).
 *
 * The page a sceptical reader is sent to. It shows the count of views on
 * file, each one's seal digest and the date it was sealed, and its status at
 * every horizon: hit, miss, pending until a date, or unpriced. A rate is
 * stated only once a horizon holds the sample floor; until then the page
 * says how many it holds and how many it needs. Misses are listed first.
 * Nothing here is a recommendation and no view on this page is shown on a
 * symbol page; the engine's views are kept so its assumptions can be scored.
 */
import { useEffect, useMemo, useState } from "react";
import { LandingNav } from "@/components/landing/LandingNav";
import { getPublicLedger, type PublicLedger } from "@/lib/client";

const HORIZONS = ["3mo", "6mo", "12mo"] as const;
const H_LABEL: Record<string, string> = { "3mo": "3 months", "6mo": "6 months", "12mo": "12 months" };
const pct = (v: number | null | undefined, d = 1) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(d)}%`);
const day = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : "—");

function State({ s }: { s: PublicLedger["rows"][number]["horizons"][string] | undefined }) {
  if (!s) return <span style={{ color: "var(--muted)" }}>—</span>;
  const tone = s.state === "hit" ? "var(--tone-good)" : s.state === "miss" ? "var(--tone-bad)" : "var(--muted)";
  const label = s.state === "hit" ? "hit" : s.state === "miss" ? "miss" : s.state === "pending" ? `pending · ${day(s.due)}` : s.state === "unscored" ? "not scored" : "unpriced";
  return (
    <span style={{ color: tone, fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>
      {label}{(s.state === "hit" || s.state === "miss") && s.return_pct != null ? ` · ${pct(s.return_pct, 0)} vs S&P ${pct(s.sp_return_pct, 0)}` : ""}
    </span>
  );
}

export default function LedgerPage() {
  const [data, setData] = useState<PublicLedger | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | "misses" | "scored" | "pending">("all");
  useEffect(() => {
    getPublicLedger().then(setData).catch((e) => setError(e?.message || "The ledger could not be loaded."));
  }, []);
  const rows = useMemo(() => {
    if (!data) return [];
    const states = (r: PublicLedger["rows"][number]) => Object.values(r.horizons).map((h) => h.state);
    if (filter === "misses") return data.rows.filter((r) => states(r).includes("miss"));
    if (filter === "scored") return data.rows.filter((r) => states(r).some((s) => s === "hit" || s === "miss"));
    if (filter === "pending") return data.rows.filter((r) => states(r).every((s) => s === "pending" || s === "unpriced"));
    return data.rows;
  }, [data, filter]);

  const th: React.CSSProperties = { textAlign: "left", fontSize: "0.62rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 700, padding: "8px 10px", borderBottom: "1px solid var(--border)", whiteSpace: "nowrap" };
  const td: React.CSSProperties = { padding: "8px 10px", borderBottom: "1px solid var(--border-soft)", fontSize: "0.82rem", verticalAlign: "top" };
  const card: React.CSSProperties = { background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12, padding: "16px 18px" };

  return (
    <div className="landing">
      <LandingNav current="ledger" />
      <main style={{ maxWidth: 1180, margin: "0 auto", padding: "40px 24px 64px", display: "grid", gap: 28 }}>
        <header style={{ display: "grid", gap: 10, maxWidth: "70ch" }}>
          <div style={{ fontSize: "0.66rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--accent-text)", fontWeight: 700 }}>Building in public</div>
          <h1 style={{ fontSize: "1.9rem", lineHeight: 1.15, margin: 0, letterSpacing: "-0.02em" }}>The ledger</h1>
          <p style={{ margin: 0, color: "var(--text-2)", lineHeight: 1.6 }}>
            Every view the engine has published, hashed and timestamped on the day it was published, before any outcome existed.
            Each is scored at three, six and twelve months against the stock&apos;s own return and the S&amp;P 500. The misses are listed
            first. No rate is stated for a horizon until it holds {data?.rule.sample_floor ?? 30} evaluated views, and until then this
            page says how many it holds. None of these views is shown on a symbol page; they are kept so the engine&apos;s assumptions can be measured.
          </p>
        </header>

        {error && <p style={{ color: "var(--tone-bad)" }}>{error}</p>}
        {!data && !error && <p style={{ color: "var(--muted)" }}>Reading every view on file and the prices to score them; a few seconds the first time each ten minutes.</p>}

        {data && (
          <>
            <section style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }} aria-label="the count">
              <div style={card}>
                <div style={th}>Views on file</div>
                <div style={{ fontSize: "1.6rem", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>{data.counts.views}</div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                  {data.counts.sealed} sealed{data.counts.sealing_since ? ` since ${data.counts.sealing_since}` : ""} · {data.counts.symbols} names · {data.counts.superseded} superseded · {data.counts.stale} stale
                  {data.counts.legacy_views ? ` · ${data.counts.legacy_views} from the earlier engine, listed and not scored` : ""}
                </div>
              </div>
              {HORIZONS.map((h) => {
                const c = data.counts.by_horizon[h];
                if (!c) return null;
                return (
                  <div key={h} style={card} data-testid={`horizon-${h}`}>
                    <div style={th}>At {H_LABEL[h]}</div>
                    <div style={{ fontSize: "1.6rem", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>
                      {c.rate_stated && c.hit_rate != null ? `${(c.hit_rate * 100).toFixed(0)}% hit` : `${c.evaluated} of ${c.sample_floor}`}
                      {c.rate_stated && c.hit_rate_interval ? <span style={{ fontSize: "0.9rem", fontWeight: 500, color: "var(--muted)" }}> ({(c.hit_rate_interval[0] * 100).toFixed(0)}–{(c.hit_rate_interval[1] * 100).toFixed(0)}%)</span> : null}
                    </div>
                    <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                      {c.rate_stated ? `${c.hit} hit, ${c.miss} missed of ${c.evaluated} evaluated; ${c.pending} pending` : `evaluated so far; ${c.hit} hit, ${c.miss} missed, ${c.pending} pending. No rate until ${c.sample_floor}.`}
                    </div>
                  </div>
                );
              })}
            </section>

            <section style={card} aria-label="how a view is scored">
              <div style={th}>How a view is scored</div>
              <ul style={{ margin: "8px 0 0", paddingLeft: 18, fontSize: "0.84rem", lineHeight: 1.6, color: "var(--text-2)", display: "grid", gap: 4 }}>
                <li><b style={{ color: "var(--text)" }}>Positive</b> hits when the stock is {data.rule.positive_hit}. <b style={{ color: "var(--text)" }}>Negative</b> hits when it is {data.rule.negative_hit}. <b style={{ color: "var(--text)" }}>Neutral</b> hits when it stays {data.rule.neutral_hit}.</li>
                <li>{data.rule.benchmark}.</li>
                <li>{data.rule.seal}</li>
                <li>{data.rule.withdrawn}</li>
                {data.rule.legacy && <li>{data.rule.legacy}</li>}
                {data.rule.interval && <li>{data.rule.interval}</li>}
              </ul>
            </section>

            {data.misses.length > 0 && (
              <section style={card} aria-label="the misses">
                <div style={th}>The misses · {data.misses.length}</div>
                <div style={{ overflowX: "auto" }}>
                  <table style={{ borderCollapse: "collapse", width: "100%", marginTop: 6 }}>
                    <thead><tr><th style={th}>Published</th><th style={th}>Name</th><th style={th}>View</th><th style={th}>Horizon</th><th style={th}>Stock</th><th style={th}>S&amp;P</th></tr></thead>
                    <tbody>
                      {data.misses.map((m, i) => (
                        <tr key={`${m.symbol}-${m.published}-${m.horizon}-${i}`}>
                          <td style={td}>{day(m.published)}</td><td style={td}><b>{m.symbol}</b></td><td style={td}>{m.view}</td>
                          <td style={td}>{H_LABEL[m.horizon] ?? m.horizon}</td>
                          <td style={{ ...td, color: "var(--tone-bad)", fontVariantNumeric: "tabular-nums" }}>{pct(m.return_pct, 1)}</td>
                          <td style={{ ...td, fontVariantNumeric: "tabular-nums" }}>{pct(m.sp_return_pct, 1)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            )}

            <section style={card} aria-label="every view">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
                <div style={th}>Every view · {rows.length}{data.truncated ? " of more" : ""}</div>
                <div style={{ display: "flex", gap: 6 }}>
                  {(["all", "misses", "scored", "pending"] as const).map((f) => (
                    <button key={f} type="button" onClick={() => setFilter(f)} aria-pressed={filter === f}
                      style={{ font: "inherit", fontSize: "0.75rem", padding: "4px 10px", borderRadius: 999, border: `1px solid ${filter === f ? "var(--accent)" : "var(--border)"}`, background: filter === f ? "var(--accent-bg)" : "transparent", color: filter === f ? "var(--accent-text)" : "var(--text-2)", cursor: "pointer" }}>
                      {f}
                    </button>
                  ))}
                </div>
              </div>
              <div style={{ overflowX: "auto" }}>
                <table style={{ borderCollapse: "collapse", width: "100%", marginTop: 6 }}>
                  <thead>
                    <tr>
                      <th style={th}>Published</th><th style={th}>Name</th><th style={th}>View</th><th style={th}>Conviction</th>
                      <th style={th}>Struck at</th><th style={th}>3 months</th><th style={th}>6 months</th><th style={th}>12 months</th><th style={th}>Seal</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={`${r.symbol}-${r.published}`} style={{ opacity: r.superseded ? 0.72 : 1 }}>
                        <td style={td}>{day(r.published)}{r.superseded ? <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>superseded</div> : r.stale ? <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>stale</div> : null}</td>
                        <td style={td}><b>{r.symbol}</b>{r.sector ? <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>{r.sector}</div> : null}</td>
                        <td style={td}>{r.view}</td>
                        <td style={{ ...td, fontVariantNumeric: "tabular-nums" }}>{r.conviction ?? "—"}</td>
                        <td style={{ ...td, fontVariantNumeric: "tabular-nums" }}>{r.entry_price != null ? `$${r.entry_price.toFixed(2)}` : "—"}</td>
                        {HORIZONS.map((h) => <td key={h} style={td}><State s={r.horizons[h]} /></td>)}
                        <td style={{ ...td, fontFamily: "ui-monospace, monospace", fontSize: "0.72rem", color: r.sealed ? "var(--text-2)" : "var(--muted)" }}>
                          {r.sealed && r.seal ? <span title={`sealed ${r.seal.committed_at ?? ""}`}>{r.seal.digest}</span> : "not sealed"}
                        </td>
                      </tr>
                    ))}
                    {rows.length === 0 && <tr><td style={td} colSpan={9}>Nothing under this filter.</td></tr>}
                  </tbody>
                </table>
              </div>
            </section>
            <p style={{ fontSize: "0.74rem", color: "var(--muted)", margin: 0 }}>
              Generated {day(data.generated_at)}. Research, not advice: the engine&apos;s views are its own inputs under measurement, not calls to act on.
            </p>
          </>
        )}
      </main>
    </div>
  );
}
