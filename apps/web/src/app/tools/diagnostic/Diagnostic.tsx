"use client";

/**
 * The cross-border diagnostic — the paid deliverable.
 *
 * Everything a client already holds, measured in one place, usually for the
 * first time. Two disciplines shape the interface:
 *
 * It reports and does not advise. There is no "you should", no suggested
 * allocation, no ranked list of what to fix. Concentration is stated as a
 * measured share with evidence about that *class* of position attached — the
 * same words for anyone in the same band. The backend refuses to emit anything
 * else and the copy here must not smuggle it back in.
 *
 * It shows its own basis. Every report says which legal reviews it rests on and
 * whether they were signed or merely assumed. A reader should never have to
 * wonder whether they are looking at reviewed work, so the disclosure sits at
 * the top of the result rather than in a footnote.
 */

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";

type Row = {
  id: number;
  label: string;
  value: string;
  currency: string;
  country: string;
  assetClass: string;
  issuer: string;
  employer: boolean;
  expenseRatio: string;
};

type Obligation = {
  code: string;
  title: string;
  threshold_note: string;
  source: string;
  because: string;
};

type Report = {
  ok: boolean;
  residence_country: string;
  reporting_currency: string;
  total_value: number;
  currency_exposure: {
    share_in_other_currencies: number;
    share_by_currency: Record<string, number>;
  };
  country_exposure: { share_outside_residence: number; countries_held: number };
  concentration: {
    largest_issuer: string | null;
    largest_issuer_share: number;
    employer_stock_share: number;
    top_three_share: number;
    class_evidence: string;
  };
  cost: {
    annual_cost: number;
    weighted_expense_ratio: number | null;
    coverage_share: number;
    holdings_without_a_known_cost: string[];
    not_included: string[];
  };
  obligations?: { triggered: Obligation[]; not_triggered: Obligation[]; caveat: string };
  indian_assets?: { value: number; share_of_total: number };
  withheld_sections?: { section: string; detail: string }[];
  basis: { fully_signed: boolean; disclosures: string[] };
  scope: { what_this_is: string; what_this_is_not: string[]; not_modelled: string[] };
  error?: string;
  detail?: string;
};

const CORRIDORS = [
  { code: "US", label: "United States", currency: "USD" },
  { code: "UK", label: "United Kingdom", currency: "GBP" },
  { code: "NL", label: "Netherlands", currency: "EUR" },
];

const money = (v: number, ccy: string) =>
  v.toLocaleString(undefined, { style: "currency", currency: ccy, maximumFractionDigits: 0 });
const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

let nextId = 1;
const emptyRow = (): Row => ({
  id: nextId++, label: "", value: "", currency: "USD", country: "US",
  assetClass: "equity_fund", issuer: "", employer: false, expenseRatio: "",
});

export default function Diagnostic() {
  const [residence, setResidence] = useState("US");
  const [currency, setCurrency] = useState("USD");
  const [taxYear, setTaxYear] = useState("2026");
  const [rows, setRows] = useState<Row[]>([emptyRow()]);
  const [holdsPfic, setHoldsPfic] = useState(false);
  const [nonReporting, setNonReporting] = useState(false);
  const [recentlyArrived, setRecentlyArrived] = useState(false);
  const [disposals, setDisposals] = useState("");
  const [foreignTax, setForeignTax] = useState("");
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [corridors, setCorridors] = useState<Record<string, boolean> | null>(null);

  useEffect(() => {
    fetch("/api/diagnostic/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((b) => b && setCorridors(b.corridors))
      .catch(() => setCorridors(null));
  }, []);

  const patch = (id: number, next: Partial<Row>) =>
    setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...next } : r)));

  const ready = rows.every((r) => r.label.trim() && parseFloat(r.value) > 0);

  const submit = useCallback(async () => {
    setBusy(true);
    setError(null);
    setReport(null);
    try {
      const response = await fetch("/api/diagnostic/report", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          holdings: rows.map((r) => ({
            label: r.label,
            value: parseFloat(r.value),
            currency: r.currency.toUpperCase(),
            country: r.country.toUpperCase(),
            asset_class: r.assetClass,
            issuer: r.issuer || null,
            is_employer_stock: r.employer,
            expense_ratio: r.expenseRatio ? parseFloat(r.expenseRatio) : null,
          })),
          residence_country: residence,
          spending_currency: currency,
          tax_year: parseInt(taxYear, 10),
          holds_pfic: holdsPfic,
          holds_non_reporting_offshore_fund: nonReporting,
          recently_arrived: recentlyArrived,
          disposals_in_year: disposals ? parseFloat(disposals) : 0,
          foreign_tax_paid: foreignTax ? parseFloat(foreignTax) : 0,
        }),
      });
      const body = (await response.json()) as Report;
      if (response.ok) setReport(body);
      else if (body.error === "awaiting_legal_review")
        setError(body.detail ?? "This corridor is awaiting a legal review.");
      else if (body.error === "residence_country_not_supported")
        setError("We only produce diagnostics for residences where counsel has considered the perimeter.");
      else setError("That report could not be produced. Check the entries and try again.");
    } catch {
      setError("Could not reach the diagnostic service.");
    } finally {
      setBusy(false);
    }
  }, [rows, residence, currency, taxYear, holdsPfic, nonReporting, recentlyArrived, disposals, foreignTax]);

  return (
    <main style={S.page}>
      <div style={S.wrap}>
        <header style={{ marginBottom: 28 }}>
          <p style={S.eyebrow}>Cross-border diagnostic</p>
          <h1 style={S.h1}>Everything you hold, in one place, measured</h1>
          <p style={S.stand}>
            Your Indian holdings and your local ones, seen together — currency exposure,
            concentration, what it costs you a year, and which reporting obligations a position
            of this shape triggers. It measures. It does not tell you what to do.
          </p>
        </header>

        {corridors && (
          <div style={S.corridorBar}>
            {CORRIDORS.map((c) => (
              <span key={c.code} style={corridors[c.code.toLowerCase()] ? S.corridorOn : S.corridorOff}>
                {c.code} {corridors[c.code.toLowerCase()] ? "available" : "awaiting review"}
              </span>
            ))}
          </div>
        )}

        <section style={S.card}>
          <h2 style={S.h2}>1. Where you live</h2>
          <div style={S.grid3}>
            <label style={S.field}>
              <span style={S.label}>Country of residence</span>
              <select
                value={residence}
                aria-label="Country of residence"
                onChange={(e) => {
                  setResidence(e.target.value);
                  const found = CORRIDORS.find((c) => c.code === e.target.value);
                  if (found) setCurrency(found.currency);
                }}
                style={S.input}
              >
                {CORRIDORS.map((c) => (
                  <option key={c.code} value={c.code}>{c.label}</option>
                ))}
              </select>
            </label>
            <label style={S.field}>
              <span style={S.label}>Currency you spend</span>
              <input value={currency} aria-label="Spending currency"
                onChange={(e) => setCurrency(e.target.value.toUpperCase())} style={S.input} />
            </label>
            <label style={S.field}>
              <span style={S.label}>Tax year</span>
              <select value={taxYear} aria-label="Tax year"
                onChange={(e) => setTaxYear(e.target.value)} style={S.input}>
                {["2024", "2025", "2026"].map((y) => <option key={y} value={y}>{y}</option>)}
              </select>
            </label>
          </div>
        </section>

        <section style={S.card}>
          <h2 style={S.h2}>2. What you hold</h2>
          <p style={S.hint}>
            Everything, on both sides. The point of the exercise is seeing it together — most
            people have never summed it.
          </p>
          {rows.map((row, index) => (
            <div key={row.id} style={S.holdingCard}>
              <div style={S.grid3}>
                <label style={S.field}>
                  <span style={S.label}>Name</span>
                  <input value={row.label} placeholder="HDFC Top 100"
                    aria-label={`Holding name ${index + 1}`}
                    onChange={(e) => patch(row.id, { label: e.target.value })} style={S.input} />
                </label>
                <label style={S.field}>
                  <span style={S.label}>Value</span>
                  <input type="number" min="0" value={row.value} placeholder="60000"
                    aria-label={`Value ${index + 1}`}
                    onChange={(e) => patch(row.id, { value: e.target.value })} style={S.input} />
                </label>
                <label style={S.field}>
                  <span style={S.label}>Currency</span>
                  <input value={row.currency} aria-label={`Currency ${index + 1}`}
                    onChange={(e) => patch(row.id, { currency: e.target.value.toUpperCase() })} style={S.input} />
                </label>
              </div>
              <div style={S.grid3}>
                <label style={S.field}>
                  <span style={S.label}>Country</span>
                  <input value={row.country} aria-label={`Country ${index + 1}`}
                    onChange={(e) => patch(row.id, { country: e.target.value.toUpperCase() })} style={S.input} />
                </label>
                <label style={S.field}>
                  <span style={S.label}>Issuer (optional)</span>
                  <input value={row.issuer} placeholder="MegaCorp"
                    aria-label={`Issuer ${index + 1}`}
                    onChange={(e) => patch(row.id, { issuer: e.target.value })} style={S.input} />
                </label>
                <label style={S.field}>
                  <span style={S.label}>Annual cost (e.g. 0.0003)</span>
                  <input type="number" step="any" min="0" value={row.expenseRatio}
                    aria-label={`Expense ratio ${index + 1}`}
                    onChange={(e) => patch(row.id, { expenseRatio: e.target.value })} style={S.input} />
                </label>
              </div>
              <div style={S.rowFoot}>
                <label style={S.check}>
                  <input type="checkbox" checked={row.employer}
                    onChange={(e) => patch(row.id, { employer: e.target.checked })} />
                  <span>This is my employer&rsquo;s stock</span>
                </label>
                <button type="button" disabled={rows.length === 1}
                  onClick={() => setRows((rs) => (rs.length > 1 ? rs.filter((r) => r.id !== row.id) : rs))}
                  style={{ ...S.ghost, opacity: rows.length === 1 ? 0.4 : 1 }}>Remove</button>
              </div>
            </div>
          ))}
          <button type="button" onClick={() => setRows((rs) => [...rs, emptyRow()])} style={S.ghost}>
            + Add a holding
          </button>
        </section>

        <section style={S.card}>
          <h2 style={S.h2}>3. A few facts</h2>
          <p style={S.hint}>These decide which obligations apply. If unsure, leave unticked.</p>
          <label style={S.check}>
            <input type="checkbox" checked={holdsPfic} onChange={(e) => setHoldsPfic(e.target.checked)} />
            <span>I hold Indian mutual funds (ordinarily PFICs for US purposes)</span>
          </label>
          <label style={S.check}>
            <input type="checkbox" checked={nonReporting} onChange={(e) => setNonReporting(e.target.checked)} />
            <span>I hold offshore funds without UK reporting fund status</span>
          </label>
          <label style={S.check}>
            <input type="checkbox" checked={recentlyArrived} onChange={(e) => setRecentlyArrived(e.target.checked)} />
            <span>I became resident here recently, after years abroad</span>
          </label>
          <div style={{ ...S.grid3, marginTop: 14 }}>
            <label style={S.field}>
              <span style={S.label}>Disposals this year</span>
              <input type="number" min="0" value={disposals} placeholder="0"
                aria-label="Disposals in year"
                onChange={(e) => setDisposals(e.target.value)} style={S.input} />
            </label>
            <label style={S.field}>
              <span style={S.label}>Foreign tax paid</span>
              <input type="number" min="0" value={foreignTax} placeholder="0"
                aria-label="Foreign tax paid"
                onChange={(e) => setForeignTax(e.target.value)} style={S.input} />
            </label>
          </div>
          <button type="button" onClick={submit} disabled={!ready || busy}
            style={{ ...S.primary, marginTop: 18, opacity: !ready || busy ? 0.5 : 1 }}>
            {busy ? "Measuring…" : "Produce the diagnostic"}
          </button>
        </section>

        {error && <div style={S.error} role="alert">{error}</div>}
        {report?.ok && <ReportView report={report} currency={currency} />}

        <footer style={S.footer}>
          <p>
            A measurement, not a recommendation. It does not tell you what to buy, sell or hold,
            does not determine that any particular tax form is required in your case, and does not
            prepare or file anything. Take it to a qualified professional.
          </p>
          <p><Link href="/library" style={S.link}>How we test things →</Link></p>
        </footer>
      </div>
    </main>
  );
}

function ReportView({ report, currency }: { report: Report; currency: string }) {
  const c = report.concentration;
  return (
    <section style={S.card} aria-label="Diagnostic report">
      {!report.basis.fully_signed && report.basis.disclosures.length > 0 && (
        <div style={S.disclosure}>
          <strong style={{ display: "block", marginBottom: 6 }}>About this report</strong>
          {report.basis.disclosures.map((d) => (
            <p key={d} style={{ margin: "0 0 6px", fontSize: "var(--fs-small)" }}>{d}</p>
          ))}
        </div>
      )}

      <h2 style={S.h2}>What you hold</h2>
      <div style={S.stats}>
        <Stat label="Total" value={money(report.total_value, currency)} />
        <Stat label="Not in your spending currency"
          value={pct(report.currency_exposure.share_in_other_currencies)} />
        <Stat label="Outside your country of residence"
          value={pct(report.country_exposure.share_outside_residence)} />
        <Stat label="Largest single issuer" value={pct(c.largest_issuer_share)}
          sub={c.largest_issuer ?? undefined} />
      </div>

      <h3 style={S.h3}>Concentration</h3>
      <p style={S.body}>
        Your largest single position is <strong>{pct(c.largest_issuer_share)}</strong> of the total
        {c.largest_issuer ? <> ({c.largest_issuer})</> : null}. Your top three are{" "}
        <strong>{pct(c.top_three_share)}</strong>.
        {c.employer_stock_share > 0 && (
          <> Employer stock is <strong>{pct(c.employer_stock_share)}</strong>.</>
        )}
      </p>
      <p style={S.evidence}>{c.class_evidence}</p>

      <h3 style={S.h3}>What it costs you</h3>
      <p style={S.body}>
        <strong>{money(report.cost.annual_cost, currency)}</strong> a year in fund charges we can
        see, covering {pct(report.cost.coverage_share)} of the portfolio by value.
        {report.cost.holdings_without_a_known_cost.length > 0 && (
          <> No cost is known for: {report.cost.holdings_without_a_known_cost.join(", ")}.</>
        )}
      </p>
      <p style={S.caveat}>
        Not included: {report.cost.not_included.map((x) => x.replace(/_/g, " ")).join("; ")}.
      </p>

      {report.obligations && (
        <>
          <h3 style={S.h3}>Reporting obligations</h3>
          {report.obligations.triggered.map((o) => (
            <div key={o.code} style={S.oblig}>
              <div style={S.obligHead}>
                <strong>{o.title}</strong>
                <span style={S.chipOn}>Triggered</span>
              </div>
              <p style={S.obligBody}>{o.because}</p>
              <p style={S.obligNote}>{o.threshold_note}</p>
              <p style={S.source}>{o.source}</p>
            </div>
          ))}
          {report.obligations.not_triggered.length > 0 && (
            <details style={S.details}>
              <summary style={S.summary}>
                {report.obligations.not_triggered.length} that do not appear to apply
              </summary>
              {report.obligations.not_triggered.map((o) => (
                <div key={o.code} style={{ ...S.oblig, opacity: 0.75 }}>
                  <div style={S.obligHead}><strong>{o.title}</strong><span style={S.chipOff}>Not triggered</span></div>
                  <p style={S.obligBody}>{o.because}</p>
                </div>
              ))}
            </details>
          )}
          <p style={S.caveat}>{report.obligations.caveat}</p>
        </>
      )}

      {report.indian_assets && (
        <>
          <h3 style={S.h3}>Indian holdings</h3>
          <p style={S.body}>
            <strong>{money(report.indian_assets.value, currency)}</strong> —{" "}
            {pct(report.indian_assets.share_of_total)} of the total.
          </p>
        </>
      )}

      {report.withheld_sections?.map((w) => (
        <div key={w.section} style={S.withheld}>
          <strong>Section withheld: {w.section.replace(/_/g, " ")}</strong>
          <p style={{ margin: "6px 0 0", fontSize: "var(--fs-small)" }}>{w.detail}</p>
        </div>
      ))}

      <h3 style={S.h3}>What this is not</h3>
      <ul style={S.list}>
        {report.scope.what_this_is_not.map((x) => <li key={x}>{x}</li>)}
      </ul>
      <p style={S.caveat}>
        Not modelled: {report.scope.not_modelled.map((x) => x.replace(/_/g, " ")).join("; ")}.
      </p>
    </section>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div>
      <span style={S.statValue}>{value}</span>
      <span style={S.statLabel}>{label}</span>
      {sub && <span style={S.statSub}>{sub}</span>}
    </div>
  );
}

const S: Record<string, React.CSSProperties> = {
  page: { background: "var(--bg)", color: "var(--text)", minHeight: "100vh", padding: "48px 20px 96px" },
  wrap: { maxWidth: 860, margin: "0 auto" },
  eyebrow: { fontSize: "var(--fs-label)", letterSpacing: ".08em", textTransform: "uppercase", color: "var(--accent)", margin: "0 0 12px", fontWeight: 600 },
  h1: { fontSize: "var(--fs-display)", lineHeight: 1.12, margin: "0 0 16px", letterSpacing: "-0.02em" },
  stand: { fontSize: "var(--fs-subtitle)", lineHeight: 1.6, color: "var(--text-2)", margin: 0, maxWidth: "64ch" },
  corridorBar: { display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 20 },
  corridorOn: { fontSize: "var(--fs-caption)", padding: "4px 10px", borderRadius: 20, background: "var(--tone-good-bg)", color: "var(--tone-good)", border: "1px solid var(--tone-good)" },
  corridorOff: { fontSize: "var(--fs-caption)", padding: "4px 10px", borderRadius: 20, background: "var(--tone-warn-bg)", color: "var(--tone-warn)", border: "1px solid var(--tone-warn)" },
  card: { background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12, padding: 24, marginBottom: 16, boxShadow: "var(--elev-1)" },
  h2: { fontSize: "var(--fs-title)", margin: "0 0 6px", letterSpacing: "-0.01em" },
  h3: { fontSize: "var(--fs-subtitle)", margin: "30px 0 8px", letterSpacing: "-0.01em" },
  hint: { fontSize: "var(--fs-small)", color: "var(--muted)", margin: "0 0 16px", lineHeight: 1.55, maxWidth: "64ch" },
  body: { fontSize: "var(--fs-body)", lineHeight: 1.62, color: "var(--text-2)", margin: "0 0 10px", maxWidth: "64ch" },
  evidence: { fontSize: "var(--fs-small)", lineHeight: 1.6, color: "var(--text-2)", margin: "0 0 8px", maxWidth: "64ch", padding: "12px 16px", background: "var(--card2)", borderRadius: 8, borderLeft: "3px solid var(--accent)" },
  grid3: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 12, marginBottom: 10 },
  field: { display: "flex", flexDirection: "column", gap: 6 },
  label: { fontSize: "var(--fs-caption)", color: "var(--muted)", textTransform: "uppercase", letterSpacing: ".05em" },
  input: { background: "var(--input-bg)", border: "1px solid var(--border)", borderRadius: 8, padding: "10px 12px", color: "var(--text)", fontSize: "var(--fs-body)", width: "100%" },
  holdingCard: { border: "1px solid var(--border-soft)", borderRadius: 10, padding: 16, marginBottom: 12, background: "var(--card2)" },
  rowFoot: { display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap", marginTop: 6 },
  check: { display: "flex", alignItems: "center", gap: 8, fontSize: "var(--fs-small)", color: "var(--text-2)", margin: "8px 0", cursor: "pointer" },
  ghost: { background: "transparent", border: "1px dashed var(--border-strong)", borderRadius: 8, color: "var(--text-2)", padding: "8px 14px", cursor: "pointer", fontSize: "var(--fs-small)" },
  primary: { background: "var(--accent)", color: "var(--text-inv)", border: "none", borderRadius: 8, padding: "12px 22px", fontSize: "var(--fs-body)", fontWeight: 600, cursor: "pointer" },
  error: { background: "var(--tone-bad-bg)", border: "1px solid var(--tone-bad)", borderRadius: 12, padding: "16px 20px", marginBottom: 16, fontSize: "var(--fs-small)", lineHeight: 1.55 },
  disclosure: { background: "var(--tone-warn-bg)", border: "1px solid var(--tone-warn)", borderRadius: 8, padding: "14px 18px", marginBottom: 20, color: "var(--text-2)", lineHeight: 1.55 },
  stats: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 18, padding: "16px 0", borderTop: "1px solid var(--border-soft)", borderBottom: "1px solid var(--border-soft)", margin: "8px 0 4px" },
  statValue: { display: "block", fontSize: 26, fontWeight: 700, letterSpacing: "-0.02em", fontVariantNumeric: "tabular-nums" },
  statLabel: { display: "block", fontSize: "var(--fs-caption)", color: "var(--muted)", marginTop: 5, lineHeight: 1.4 },
  statSub: { display: "block", fontSize: "var(--fs-caption)", color: "var(--text-2)", marginTop: 2 },
  oblig: { border: "1px solid var(--border-soft)", borderRadius: 8, padding: "14px 16px", marginBottom: 10, background: "var(--card2)" },
  obligHead: { display: "flex", justifyContent: "space-between", gap: 10, alignItems: "center", flexWrap: "wrap", marginBottom: 6 },
  obligBody: { fontSize: "var(--fs-small)", color: "var(--text-2)", margin: "0 0 6px", lineHeight: 1.55 },
  obligNote: { fontSize: "var(--fs-caption)", color: "var(--muted)", margin: "0 0 6px", lineHeight: 1.5 },
  source: { fontSize: "var(--fs-caption)", color: "var(--muted)", margin: 0, fontStyle: "italic" },
  chipOn: { fontSize: "var(--fs-caption)", padding: "3px 8px", borderRadius: 4, background: "var(--tone-bad-bg)", color: "var(--tone-bad)", border: "1px solid var(--tone-bad)", whiteSpace: "nowrap" },
  chipOff: { fontSize: "var(--fs-caption)", padding: "3px 8px", borderRadius: 4, background: "var(--card)", color: "var(--muted)", border: "1px solid var(--border)", whiteSpace: "nowrap" },
  details: { marginBottom: 12 },
  summary: { cursor: "pointer", fontSize: "var(--fs-small)", color: "var(--accent)", marginBottom: 10 },
  withheld: { background: "var(--tone-warn-bg)", border: "1px solid var(--tone-warn)", borderRadius: 8, padding: "14px 18px", marginTop: 16, color: "var(--text-2)" },
  list: { fontSize: "var(--fs-small)", color: "var(--text-2)", lineHeight: 1.6, paddingLeft: 20, margin: "0 0 12px" },
  caveat: { fontSize: "var(--fs-caption)", color: "var(--muted)", lineHeight: 1.55, margin: "0 0 10px" },
  link: { color: "var(--accent)", textDecoration: "none" },
  footer: { fontSize: "var(--fs-caption)", color: "var(--muted)", lineHeight: 1.6, borderTop: "1px solid var(--border-soft)", paddingTop: 18, marginTop: 30 },
};
