/**
 * ReadArticle — the public read for one covered name (2026-09-11). Pure and
 * server-renderable: the same figures the app shows, with no You column, no
 * reprice, no holdings, and no verdict. Each figure carries its date; each
 * evidence line its source. Ends with the two doors in: the demo on this
 * name, and the connector.
 */
import type { DriverConsultation, FrontierResponse, BarHistory } from "@/lib/types";
import { ExpectationsBlocks } from "@/components/symbol/consult/expectations";

const fmt = (v: number | null | undefined, unit?: string | null, d = 1) =>
  v == null || Number.isNaN(v) ? "—" : unit === "ratio" ? `${(v * 100).toFixed(d)}%` : `${v >= 0 ? "+" : ""}${(v * 100).toFixed(d)}%`;
const money = (v: number | null | undefined) => (v == null ? "—" : `$${v.toFixed(2)}`);
const day = (s: string | null | undefined) => (s ? String(s).slice(0, 10) : null);
const validity = (row: any) => row?.issuer_driver_validity || row?.analysis_admission?.issuer_driver_validity || null;
const admitted = (row: any) => {
  const status = typeof row?.analysis_admission === "string" ? row.analysis_admission : row?.analysis_admission?.status;
  const v = validity(row);
  return (!status || status === "admitted") && (!v || v.price_needs_allowed === true);
};
const blockedLabel = (status?: string | null) =>
  status === "base_line_unobserved" ? "needs mapping"
    : status === "driver_missing_dated_print" || status === "driver_missing_issuer_source" || status === "issuer_driver_invalid" ? "needs source"
      : status === "no_company_print" || status === "unobserved" ? "unobserved" : "can't reach it alone";

export function ReadArticle({ c, asOf, frontier, history }: { c: DriverConsultation; asOf?: string | null; frontier?: FrontierResponse | null; history?: BarHistory | null }) {
  const drivers = Object.entries(c.drivers ?? {}).filter(([id]) => !id.startsWith("__"));
  const priced = drivers.filter(([, r]) => (r as any)?.price_implied?.value != null && admitted(r));
  const spot = c.price?.spot ?? null;
  const atTrend = c.price?.at_trend ?? null;
  const common = c.price?.needs_common_growth_delta?.value ?? null;
  const fragile = c.fragile?.[0] ?? null;
  const st = c.structure;
  const th: React.CSSProperties = { textAlign: "left", fontSize: "0.62rem", letterSpacing: "0.08em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 700, padding: "8px 10px", borderBottom: "1px solid var(--border)", whiteSpace: "nowrap" };
  const td: React.CSSProperties = { padding: "9px 10px", borderBottom: "1px solid var(--border-soft)", fontSize: "0.86rem", verticalAlign: "top", color: "var(--text-2)" };
  const num: React.CSSProperties = { ...td, fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" };
  const h2: React.CSSProperties = { fontSize: "1.2rem", margin: "32px 0 8px", letterSpacing: "-0.01em" };
  const p: React.CSSProperties = { margin: "0 0 10px", color: "var(--text-2)", lineHeight: 1.6, maxWidth: "70ch" };
  const card: React.CSSProperties = { background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12, padding: "16px 18px" };
  return (
    <article>
      <header style={{ display: "grid", gap: 8, maxWidth: "70ch" }}>
        <div style={{ fontSize: "0.66rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--accent-text)", fontWeight: 700 }}>The read · {c.symbol}{asOf ? ` · ${asOf}` : ""}</div>
        <h1 style={{ fontSize: "1.9rem", lineHeight: 1.15, margin: 0, letterSpacing: "-0.02em" }}>
          {c.symbol}: what today&apos;s price assumes, in the company&apos;s own numbers
        </h1>
        <p style={{ ...p, fontSize: "1.02rem", color: "var(--text)" }} data-testid="lede">
          {spot != null && atTrend != null
            ? <>At {money(spot)}, the model at each driver&apos;s own trend prices {c.symbol} at {money(atTrend)}. The read below shows which reported driver, if any, closes that gap alone.</>
            : spot != null && common != null
              ? <>At {money(spot)}, the common-growth read needs {fmt(common, "pct")} a year against trend across priced growth lines.</>
            : <>The read for {c.symbol}, from the drivers the company reports.</>}
          {/* The sentence block below carries the driver; the lede repeats it only when there is no sentence. */}
          {fragile && !c.expectations?.sentence?.text ? <> The driver that carries it is <b>{fragile.label}</b>: the price needs {fmt(fragile.price_implied, "pct")} against a {fmt(fragile.trend, "pct")} trend.</> : null}
        </p>
      </header>

      {c.expectations?.sentence?.text ? (
        <section style={{ ...card, marginTop: 24 }} data-testid="public-expectations">
          <div style={{ fontSize: "0.66rem", letterSpacing: "0.1em", textTransform: "uppercase", color: "var(--muted)", fontWeight: 700, marginBottom: 8 }}>What the price needs</div>
          <ExpectationsBlocks c={c} frontier={frontier?.frontier ?? null} scale={frontier?.scale ?? null} history={history ?? null} />
        </section>
      ) : null}

      <details data-testid="public-numbers" open={!c.expectations?.sentence?.text} style={{ marginTop: 28 }}>
        <summary style={{ cursor: "pointer", listStyle: "none" }}><h2 style={{ ...h2, margin: 0, display: "inline" }}>▸ Driver by driver · the numbers</h2></summary>
      <p style={p}>For each driver: the last figure the company printed, with its period; the driver&apos;s own trend; the rate today&apos;s price needs it to run at, with the others at trend; and where the evidence in filings and calls leans.</p>
      <div style={{ overflowX: "auto" }}>
        <table style={{ borderCollapse: "collapse", width: "100%" }} aria-label="driver table">
          <thead><tr><th style={th}>Driver</th><th style={th}>Last printed</th><th style={th}>Trend</th><th style={th}>Price needs</th><th style={th}>Evidence</th></tr></thead>
          <tbody>
            {drivers.map(([id, r]) => {
              const row = r as any; const ev = c.evidence?.[id];
              const pi = admitted(row) ? row?.price_implied?.value : null;
              const status = row?.analysis_admission?.status;
              return (
                <tr key={id}>
                  <td style={{ ...td, color: "var(--text)", fontWeight: 500 }}>{row?.label ?? id}</td>
                  <td style={num}>{fmt(row?.reported?.value, row?.unit)}{row?.reported?.period_end ? <div style={{ fontSize: "0.68rem", color: "var(--muted)" }}>{day(row.reported.period_end)}</div> : null}</td>
                  <td style={num}>{fmt(row?.trend?.path?.[0], row?.unit)}</td>
                  <td style={{ ...num, color: pi != null ? "var(--accent-text)" : "var(--muted)", fontWeight: pi != null ? 600 : 400 }}>{pi != null ? fmt(pi, row?.unit) : blockedLabel(status)}</td>
                  <td style={td}>{ev && (ev.for || ev.against) ? <span style={{ color: (ev.net ?? 0) > 0 ? "var(--tone-good)" : (ev.net ?? 0) < 0 ? "var(--tone-bad)" : "var(--muted)" }}>{(ev.net ?? 0) > 0 ? "↑ leans higher" : (ev.net ?? 0) < 0 ? "↓ leans lower" : "even"} · {ev.for ?? 0} for, {ev.against ?? 0} against</span> : <span style={{ color: "var(--muted)" }}>no claims yet</span>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {priced.length === 0 && <p style={p}>No single driver can reach today&apos;s price on its own; the common delta above is the read.</p>}
      </details>

      {c.evidence && Object.keys(c.evidence).length > 0 && (
        <>
          <h2 style={h2}>What the filings and calls say</h2>
          {drivers.filter(([id]) => (c.evidence?.[id]?.claims?.length ?? 0) > 0).slice(0, 4).map(([id, r]) => {
            const ev = c.evidence![id]!;
            return (
              <div key={id} style={{ ...card, marginBottom: 10 }}>
                <div style={th}>{(r as any)?.label ?? id}</div>
                <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.86rem", lineHeight: 1.55, color: "var(--text-2)", display: "grid", gap: 4 }}>
                  {(ev.claims ?? []).slice(0, 4).map((k, i) => (
                    <li key={k.claim_id ?? i}><span style={{ color: k.polarity === "positive" ? "var(--tone-good)" : k.polarity === "negative" ? "var(--tone-bad)" : "var(--muted)" }}>{k.polarity === "positive" ? "↑" : k.polarity === "negative" ? "↓" : "·"}</span> {k.text}{k.source ? <span style={{ color: "var(--muted)" }}> — {k.source}{k.tier ? ` · tier ${k.tier}` : ""}</span> : null}</li>
                  ))}
                </ul>
              </div>
            );
          })}
        </>
      )}

      {c.watches && c.watches.length > 0 && (
        <>
          <h2 style={h2}>What would change the picture</h2>
          {c.watches.map((w) => (
            <div key={w.id ?? w.label} style={{ ...card, marginBottom: 10 }}>
              <div style={{ fontWeight: 600, marginBottom: 6 }}>{w.label}</div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: "0.86rem", lineHeight: 1.55, color: "var(--text-2)", display: "grid", gap: 4 }}>
                {(w.conditions ?? []).map((k, i) => (
                  <li key={k.id ?? i}>{k.note ?? k.label}{k.last_print ? <span style={{ color: "var(--muted)" }}> — last print {k.last_print.period}{k.last_print.value != null ? `: ${k.last_print.value}` : ""}</span> : <span style={{ color: "var(--muted)" }}> — no print on file yet</span>}{k.fired ? <b style={{ color: "var(--tone-bad)" }}> · fired</b> : null}{k.source_url ? <> · <a href={k.source_url} target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent-text)" }}>source</a></> : null}</li>
                ))}
              </ul>
            </div>
          ))}
        </>
      )}

      {c.events && c.events.length > 0 && (
        <>
          <h2 style={h2}>The latest filing</h2>
          {c.events.slice(0, 2).map((e, i) => (
            <p key={e.accession ?? i} style={p}>{day(e.filed)} · {e.headline ?? e.items}{e.url ? <> · <a href={e.url} target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent-text)" }}>open the filing</a></> : null}{e.n_claims ? ` · ${e.n_claims} claims read` : ""}</p>
          ))}
        </>
      )}

      <h2 style={h2}>How this read is made</h2>
      <p style={p}>
        The drivers are the lines {c.symbol} itself reports{st?.archetype ? `, in a ${st.archetype.replace(/_/g, " ")} structure` : ""}{st?.reviewed_by ? `, reviewed by ${st.reviewed_by}` : ""}. Every figure is a dated print from a filing or a release; no model writes a number. &ldquo;Price needs&rdquo; is the first-year rate on a path that fades to the model&apos;s long-run rate, solved so the model price equals today&apos;s, with the other drivers at their own trend. The evidence is the filings&apos; and calls&apos; own sentences, sorted for direction only. The method is on the{" "}
        <a href="/methodology" style={{ color: "var(--accent-text)" }}>methodology page</a>; every read is sealed on the day, then checked against the next print and the market window on <a href="/ledger" style={{ color: "var(--accent-text)" }}>the ledger</a>.
      </p>
      <p style={{ ...p, color: "var(--muted)", fontSize: "0.84rem" }}>{(c as any).note ?? "Research, not advice. Nothing here is a verdict to adopt; the view on this name is yours to write."}</p>

      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 8 }}>
        <a href="/demo" className="landingCtaPrimary">See it live — no signup</a>
        <a href="/connect" className="landingHeroSecondary" style={{ alignSelf: "center" }}>Use this from Claude or ChatGPT →</a>
      </div>
    </article>
  );
}
