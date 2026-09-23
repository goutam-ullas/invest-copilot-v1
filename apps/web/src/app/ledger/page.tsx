"use client";
/**
 * /ledger — the read ledger (2026-09-11). The product's own forward record.
 *
 * The public record for the research primitive: what Dawo said the price
 * depended on, what the business printed, and whether the stock behaved as if
 * that pressure point mattered. User-specific decisions are private and stay
 * out of this public ledger.
 */
import { useEffect, useMemo, useState } from "react";
import { LandingNav } from "@/components/landing/LandingNav";
import { getReadLedger, type ReadLedger } from "@/lib/client";
import { ledgerIsStale } from "@/lib/ledgerStale";

type Row = ReadLedger["rows"][number];
const fmt = (v: number | null | undefined, unit: string | null | undefined) =>
  v == null ? "—" : unit === "ratio" ? `${(v * 100).toFixed(1)}%` : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}%`;
const pct = (v: number | null | undefined) => (v == null ? "—" : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(1)}%`);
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

const diagnosisCopy: Record<string, { label: string; tone: string; body: string }> = {
  confirmed: {
    label: "Confirmed",
    tone: "var(--tone-good)",
    body: "The driver and the market window moved in the same direction.",
  },
  business_cleared_market_disagreed: {
    label: "Incomplete",
    tone: "var(--tone-warn)",
    body: "The driver cleared the bar, but the stock lagged; another issue mattered more.",
  },
  business_missed_market_rose: {
    label: "Other driver won",
    tone: "var(--tone-warn)",
    body: "The driver missed the bar, but the stock rose; the named pressure point was not enough.",
  },
  inconclusive: {
    label: "Inconclusive",
    tone: "var(--muted)",
    body: "The print was near the bar or the market move was too small to score cleanly.",
  },
  no_market_data: {
    label: "Awaiting market data",
    tone: "var(--muted)",
    body: "The print has been scored, but the market window is not available yet.",
  },
  pending_print: {
    label: "Pending",
    tone: "var(--muted)",
    body: "The business has not printed the next checkable period yet.",
  },
};

function diagnosis(r: Row) {
  const key = r.market_reaction?.classification || (r.outcome === "pending" ? "pending_print" : "no_market_data");
  return diagnosisCopy[key] || diagnosisCopy.inconclusive;
}

function MarketReaction({ r }: { r: Row }) {
  const m = r.market_reaction;
  if (!m || m.classification === "pending_print") {
    return <span style={{ color: "var(--muted)" }}>waits for the print</span>;
  }
  if (m.status !== "scored") {
    return (
      <span style={{ color: "var(--muted)" }}>
        {m.event_date ? `from ${day(m.event_date)}` : "window not ready"}
      </span>
    );
  }
  return (
    <span style={{ fontVariantNumeric: "tabular-nums" }}>
      {r.symbol} {pct(m.stock_return)}
      {m.benchmark_return != null ? (
        <span style={{ color: "var(--muted)" }}> · vs {m.benchmark_symbol || "SPY"} {pct(m.excess_return)}</span>
      ) : null}
      <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 2 }}>
        {day(m.entry_date)} to {day(m.exit_date)}
      </div>
    </span>
  );
}

function DiagnosisCell({ r }: { r: Row }) {
  const d = diagnosis(r);
  return (
    <div style={{ display: "grid", gap: 4, maxWidth: 230 }}>
      <strong style={{ color: d.tone }}>{d.label}</strong>
      <span style={{ color: "var(--muted)", fontSize: "0.74rem", lineHeight: 1.45 }}>{d.body}</span>
    </div>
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
          <h1 style={{ fontSize: "1.9rem", lineHeight: 1.15, margin: 0, letterSpacing: "-0.02em" }}>The ledger: did Dawo name the pressure point?</h1>
          <p style={{ margin: 0, color: "var(--text-2)", lineHeight: 1.6 }}>
            Each read records the driver Dawo said the stock price depended on, the rate that price required, and a digest that
            cannot be edited later. When the next company print arrives, the ledger adds two public checks: did the business clear
            that bar, and did the stock move as if that driver mattered? Personalized hold, trim, or buy decisions stay private.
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
                <div style={th}>Business bars scored</div>
                <div style={{ fontSize: "1.6rem", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>{c.above + c.below + c.at}</div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                  {c.above + c.below + c.at === 0 ? "none yet; the first prints land with the next earnings season" : `${c.above} printed above, ${c.below} below, ${c.at} at what the price needed`}
                </div>
              </div>
              <div style={card} data-testid="count-market">
                <div style={th}>Market windows scored</div>
                <div style={{ fontSize: "1.6rem", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>{c.market?.scored ?? 0}</div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
                  {(c.market?.scored ?? 0) === 0
                    ? "none with enough post-print price data yet"
                    : `${c.market?.confirmed ?? 0} confirmed · ${(c.market?.business_cleared_market_disagreed ?? 0) + (c.market?.business_missed_market_rose ?? 0)} incomplete / other-driver`}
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
                      <th style={th}>Read on</th><th style={th}>Name</th><th style={th}>Pressure point</th><th style={th}>Business test</th>
                      <th style={th}>Market window</th><th style={th}>Diagnosis</th><th style={th}>Seal</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={`${r.symbol}-${r.read_at}-${r.driver_id}`}>
                        <td style={num}>{day(r.read_at)}</td>
                        <td style={td}><b>{r.symbol}</b>{r.structure_version != null ? <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>structure v{r.structure_version}</div> : null}</td>
                        <td style={td}>
                          <div style={{ fontWeight: 700 }}>{label(r)}</div>
                          <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 3, lineHeight: 1.45 }}>
                            price needed <strong style={{ color: "var(--accent-text)" }}>{fmt(r.price_needs, r.unit)}</strong>
                            {r.trend != null ? <> · trend {fmt(r.trend, r.unit)}</> : null}
                            {r.spot != null ? <> · spot ${r.spot.toFixed(2)}</> : null}
                          </div>
                        </td>
                        <td style={td}>
                          <Outcome r={r} />
                          {r.last_print_period ? (
                            <div style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 3 }}>
                              prior {fmt(r.last_print, r.unit)} for {day(r.last_print_period)}
                            </div>
                          ) : null}
                        </td>
                        <td style={td}><MarketReaction r={r} /></td>
                        <td style={td}><DiagnosisCell r={r} /></td>
                        <td style={{ ...td, fontFamily: "ui-monospace, monospace", fontSize: "0.69rem", color: "var(--muted)", whiteSpace: "nowrap" }} title={r.digest || ""}>
                          <span data-testid="seal-short">{(r.digest || "").slice(0, 8)}</span>
                        </td>
                      </tr>
                    ))}
                    {rows.length === 0 && <tr><td style={td} colSpan={7}>Nothing under this filter.</td></tr>}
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
