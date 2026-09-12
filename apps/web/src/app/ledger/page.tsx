"use client";
/**
 * /ledger — the read ledger (2026-09-11). The product's own forward record.
 *
 * The product shows no verdict. What it shows, per driver, is the rate that
 * driver would have to run at for today's price to be right. That is a
 * checkable claim, and what checks it is the company's next print, not a
 * stock price. Each read appends one sealed row per priced driver; when the
 * next print lands it is written beside the claim: above, below, or at.
 * Nothing here is a call, and there is no rate to state until prints land.
 */
import { useEffect, useMemo, useState } from "react";
import { LandingNav } from "@/components/landing/LandingNav";
import { getReadLedger, type ReadLedger } from "@/lib/client";
import { ledgerIsStale } from "@/lib/ledgerStale";

type Row = ReadLedger["rows"][number];
const fmt = (v: number | null | undefined, unit: string | null | undefined) =>
  v == null ? "—" : unit === "ratio" ? `${(v * 100).toFixed(1)}%` : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}%`;
const day = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : "—");


/** A label that is still the id reads as words. */
const label = (r: { driver_label: string | null; driver_id: string }) =>
  r.driver_label && r.driver_label !== r.driver_id ? r.driver_label : r.driver_id.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

function Outcome({ r }: { r: Row }) {
  if (r.outcome === "pending") return <span style={{ color: "var(--muted)" }}>pending the next print</span>;
  const tone = r.outcome === "above" ? "var(--tone-good)" : r.outcome === "below" ? "var(--tone-bad)" : "var(--text-2)";
  return (
    <span style={{ color: tone, fontVariantNumeric: "tabular-nums" }}>
      {r.outcome} · printed {fmt(r.next_print, r.unit)} for {day(r.next_print_period)}
    </span>
  );
}

export default function LedgerPage() {
  const [data, setData] = useState<ReadLedger | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<"all" | "scored" | "pending">("all");
  // By default one claim per name, the driver the price rests on; every priced driver on request.
  const [allDrivers, setAllDrivers] = useState(false);
  useEffect(() => {
    getReadLedger("us", 500, allDrivers).then(setData).catch((e) => setError(e?.message || "The ledger could not be loaded."));
  }, [allDrivers]);
  const rows = useMemo(() => {
    if (!data) return [];
    if (filter === "scored") return data.rows.filter((r) => r.outcome !== "pending");
    if (filter === "pending") return data.rows.filter((r) => r.outcome === "pending");
    return data.rows;
  }, [data, filter]);

  const th: React.CSSProperties = { textAlign: "left", fontSize: "0.62rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 700, padding: "8px 10px", borderBottom: "1px solid var(--border)", whiteSpace: "nowrap" };
  const td: React.CSSProperties = { padding: "8px 10px", borderBottom: "1px solid var(--border-soft)", fontSize: "0.82rem", verticalAlign: "top" };
  const num: React.CSSProperties = { ...td, fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };
  const card: React.CSSProperties = { background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12, padding: "16px 18px" };
  const c = data?.counts;

  return (
    <div className="landing">
      <LandingNav current="ledger" />
      <main style={{ maxWidth: 1180, margin: "0 auto", padding: "40px 24px 64px", display: "grid", gap: 28 }}>
        <header style={{ display: "grid", gap: 10, maxWidth: "70ch" }}>
          <div style={{ fontSize: "0.66rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--accent-text)", fontWeight: 700 }}>Building in public</div>
          <h1 style={{ fontSize: "1.9rem", lineHeight: 1.15, margin: 0, letterSpacing: "-0.02em" }}>The ledger: what the price needed, and what printed</h1>
          <p style={{ margin: 0, color: "var(--text-2)", lineHeight: 1.6 }}>
            A read gives no verdict. For each driver it states the rate that driver would have to run at, from today, for today&apos;s
            price to be right. That rate is written here on the day, with a digest, and never edited. When the company prints the
            next quarter, the print is written beside it: above, below, or at what the price needed. A stock price scores nothing on this page.
          </p>
        </header>

        {error && <p style={{ color: "var(--tone-bad)" }}>{error}</p>}
        {!data && !error && <p style={{ color: "var(--muted)" }}>Reading the ledger…</p>}

        {data && c && ledgerIsStale(c.last_read) && (
          <p data-testid="ledger-stale" role="status" style={{ margin: 0, padding: "10px 14px", borderRadius: 10, border: "1px solid var(--tone-warn-border)", background: "var(--tone-warn-bg)", color: "var(--text)", fontSize: "0.86rem", lineHeight: 1.5 }}>
            No read has been recorded since {day(c.last_read)}. The ledger gains a row every trading day from the daily refresh; a gap means the refresh has stopped, not that the prices stood still.
          </p>
        )}
        {data && c && (
          <>
            <section style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 12 }} aria-label="the count">
              <div style={card}>
                <div style={th}>Claims on file</div>
                <div style={{ fontSize: "1.6rem", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>{c.reads}</div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{c.names} names · {c.read_days} read {c.read_days === 1 ? "day" : "days"}{c.first_read ? ` · since ${day(c.first_read)}` : ""}</div>
              </div>
              <div style={card} data-testid="count-pending">
                <div style={th}>Awaiting the next print</div>
                <div style={{ fontSize: "1.6rem", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>{c.pending}</div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>scored the day the company reports</div>
              </div>
              <div style={card} data-testid="count-scored">
                <div style={th}>Scored</div>
                <div style={{ fontSize: "1.6rem", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>{c.above + c.below + c.at}</div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                  {c.above + c.below + c.at === 0 ? "none yet; the first prints land with the next earnings season" : `${c.above} printed above, ${c.below} below, ${c.at} at what the price needed`}
                </div>
              </div>
            </section>

            <section style={card} aria-label="how a read is scored">
              <div style={th}>How a read is scored</div>
              <ul style={{ margin: "8px 0 0", paddingLeft: 18, fontSize: "0.84rem", lineHeight: 1.6, color: "var(--text-2)", display: "grid", gap: 4 }}>
                <li>{data.rule.claim}</li>
                <li>{data.rule.score}</li>
                <li>{data.rule.seal}</li>
                <li>{data.rule.tolerance}</li>
                <li>{data.rule.not_a_call}</li>
              </ul>
            </section>

            <section style={card} aria-label="every read">
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
                <div style={th}>Every claim · {rows.length}</div>
                <div style={{ display: "flex", gap: 6 }}>
                  <button type="button" onClick={() => setAllDrivers((v) => !v)} aria-pressed={allDrivers} data-testid="all-drivers"
                    style={{ font: "inherit", fontSize: "0.8rem", padding: "4px 10px", borderRadius: 999, border: `1px solid ${allDrivers ? "var(--accent)" : "var(--border)"}`, background: allDrivers ? "var(--accent-bg)" : "transparent", color: allDrivers ? "var(--accent-text)" : "var(--text-2)", cursor: "pointer", marginRight: 8 }}>
                    {allDrivers ? "every driver" : "one driver per name"}
                  </button>
                  {(["all", "scored", "pending"] as const).map((f) => (
                    <button key={f} type="button" onClick={() => setFilter(f)} aria-pressed={filter === f}
                      style={{ font: "inherit", fontSize: "0.8rem", padding: "4px 10px", borderRadius: 999, border: `1px solid ${filter === f ? "var(--accent)" : "var(--border)"}`, background: filter === f ? "var(--accent-bg)" : "transparent", color: filter === f ? "var(--accent-text)" : "var(--text-2)", cursor: "pointer" }}>
                      {f}
                    </button>
                  ))}
                </div>
              </div>
              <div style={{ overflowX: "auto" }}>
                <table style={{ borderCollapse: "collapse", width: "100%", marginTop: 6 }}>
                  <thead>
                    <tr>
                      <th style={th}>Read on</th><th style={th}>Name</th><th style={th}>Driver</th><th style={th}>Last print</th><th style={th}>Trend</th>
                      <th style={th}>Price needed</th><th style={th}>Spot</th><th style={th}>Next print</th><th style={th}>Seal</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={`${r.symbol}-${r.read_at}-${r.driver_id}`}>
                        <td style={num}>{day(r.read_at)}</td>
                        <td style={td}><b>{r.symbol}</b>{r.structure_version != null ? <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>structure v{r.structure_version}</div> : null}</td>
                        <td style={td}>{label(r)}</td>
                        <td style={num}>{fmt(r.last_print, r.unit)}{r.last_print_period ? <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>{day(r.last_print_period)}</div> : null}</td>
                        <td style={num}>{fmt(r.trend, r.unit)}</td>
                        <td style={{ ...num, color: "var(--accent-text)", fontWeight: 600 }}>{fmt(r.price_needs, r.unit)}</td>
                        <td style={num}>{r.spot != null ? `$${r.spot.toFixed(2)}` : "—"}</td>
                        <td style={td}><Outcome r={r} /></td>
                        <td style={{ ...td, fontFamily: "ui-monospace, monospace", fontSize: "0.69rem", color: "var(--muted)", whiteSpace: "nowrap" }} title={r.digest || ""}>
                          <span data-testid="seal-short">{(r.digest || "").slice(0, 8)}</span>
                        </td>
                      </tr>
                    ))}
                    {rows.length === 0 && <tr><td style={td} colSpan={9}>Nothing under this filter.</td></tr>}
                  </tbody>
                </table>
              </div>
            </section>
            <p style={{ fontSize: "0.74rem", color: "var(--muted)", margin: 0 }}>
              Generated {day(data.generated_at)}. Research, not advice. The engine&apos;s own background views are scored separately on the{" "}
              <a href="/methodology" style={{ color: "var(--accent-text)" }}>methodology page</a>; none of them is shown on a symbol page.
            </p>
          </>
        )}
      </main>
    </div>
  );
}
