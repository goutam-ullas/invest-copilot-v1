"use client";

/**
 * The PFIC cost calculator — the product's acquisition wedge.
 *
 * A US resident holding legacy Indian mutual funds is taxed under the section
 * 1291 excess-distribution regime, and usually finds out at their first filing
 * or, worse, on sale. This page gives them the number, which is available
 * nowhere else.
 *
 * Two things the UI must get right, both regulatory rather than aesthetic:
 *
 * - It shows the **year-by-year derivation**, never a bare total. The figure
 *   has to be checkable by the reader and by their accountant, and a single
 *   number invites belief rather than verification.
 * - It computes and it does not advise. No "you should", no suggestion to sell,
 *   switch or elect. The backend refuses to emit such language; the front end
 *   must not reintroduce it in copy.
 *
 * While the statutory tables are awaiting professional review the backend
 * returns 503, and this page says so plainly rather than pretending to be
 * broken.
 */

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";

type Lot = { id: number; acquired: string; units: string; cost: string };

type YearRow = {
  year: number;
  allocated: number;
  rate: number;
  tax: number;
  interest: number;
  treatment: string;
};

type Result = {
  ok: boolean;
  total_gain?: number;
  deferred_tax?: number;
  interest_charge?: number;
  current_year_tax?: number;
  total_charge?: number;
  share_of_gain_consumed?: number | null;
  years?: YearRow[];
  note?: string;
  not_modelled?: string[];
  review_status?: string;
  error?: string;
  missing?: string[];
  missing_count?: number;
};

type Status = { serving: boolean; reason: string | null; review_status: string };

const usd = (value: number) =>
  value.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });

const pct = (value: number) => `${(value * 100).toFixed(1)}%`;

// The exact wording shown to the user, sent with the opt-in and stored beside
// it. If this string changes, what a past subscriber agreed to does not.
const CONSENT_TEXT =
  "Email me when the PFIC rules, these rates, or this calculator change. No marketing, unsubscribe any time.";

let nextLotId = 1;
const emptyLot = (): Lot => ({ id: nextLotId++, acquired: "", units: "", cost: "" });

export default function PficCalculator({
  schemeName,
  schemeCode,
}: {
  schemeName?: string;
  schemeCode?: string;
}) {
  const [status, setStatus] = useState<Status | null>(null);
  const [lots, setLots] = useState<Lot[]>([emptyLot()]);
  const [unitsSold, setUnitsSold] = useState("");
  const [price, setPrice] = useState("");
  const [disposed, setDisposed] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch("/api/public/pfic/status")
      .then((r) => (r.ok ? r.json() : null))
      .then((body) => body && setStatus(body))
      .catch(() => setStatus(null));
  }, []);

  const totalUnits = lots.reduce((sum, lot) => sum + (parseFloat(lot.units) || 0), 0);

  const submit = useCallback(async () => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const response = await fetch("/api/public/pfic/calculate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lots: lots.map((lot) => ({
            acquired: lot.acquired,
            units: parseFloat(lot.units),
            cost: parseFloat(lot.cost),
          })),
          units_sold: parseFloat(unitsSold),
          price_per_unit: parseFloat(price),
          disposition_date: disposed,
        }),
      });

      if (response.status === 503) {
        setError(
          "This calculator is not open yet: its statutory rate tables are awaiting review by a qualified tax professional. We would rather show you nothing than show you a number we cannot stand behind.",
        );
        return;
      }

      const body = (await response.json()) as Result;
      if (body.ok) {
        setResult(body);
      } else if (body.error === "rate_coverage_gap") {
        setError(
          `We cannot price this holding yet. It reaches back further than our verified interest-rate tables, and ${body.missing_count ?? "several"} quarterly rates are still being sourced. We will not estimate them.`,
        );
      } else {
        setError(describeError(body.error));
      }
    } catch {
      setError("Something went wrong reaching the calculator. Please try again.");
    } finally {
      setBusy(false);
    }
  }, [lots, unitsSold, price, disposed]);

  const ready =
    lots.every((lot) => lot.acquired && lot.units && lot.cost) &&
    unitsSold !== "" &&
    price !== "" &&
    disposed !== "";

  return (
    <main style={S.page}>
      <div style={S.wrap}>
        <header style={S.header}>
          <p style={S.eyebrow}>Free tool · US taxpayers</p>
          <h1 style={S.h1}>
            What are your Indian mutual funds costing you under the PFIC rules?
          </h1>
          <p style={S.stand}>
            {schemeName ? (
              <>
                <strong>{schemeName}</strong> is, like almost every Indian mutual fund, a
                Passive Foreign Investment Company for US tax purposes.{" "}
              </>
            ) : (
              <>Indian mutual funds are Passive Foreign Investment Companies for US tax purposes. </>
            )}
            Without a QEF or mark-to-market election, gains are taxed under the
            excess-distribution regime: spread across every day you held them, charged at each
            year&rsquo;s top rate, with interest running from that year&rsquo;s filing deadline.
            Enter what you bought and we will show the whole derivation.
          </p>
        </header>

        {status && !status.serving && status.reason === "awaiting_tax_review" && (
          <div style={S.notice}>
            <strong style={S.noticeTitle}>Awaiting professional review</strong>
            <p style={S.noticeBody}>
              The computation and its statutory rate tables are with a qualified US tax
              professional. Until that review is complete this calculator returns nothing.
              We would rather be late than wrong about your money.
            </p>
          </div>
        )}

        <section style={S.card} aria-label="Your holding">
          <h2 style={S.h2}>What you bought</h2>
          <p style={S.hint}>
            Add one row per purchase. A monthly SIP is one row per instalment — each has its
            own holding period, and combining them would overstate the charge.
          </p>

          <div style={S.lotHead}>
            <span>Purchase date</span>
            <span>Units</span>
            <span>Cost (USD)</span>
            <span />
          </div>

          {lots.map((lot, index) => (
            <div key={lot.id} style={S.lotRow}>
              <input
                type="date"
                value={lot.acquired}
                aria-label={`Purchase date, row ${index + 1}`}
                onChange={(e) => updateLot(setLots, lot.id, { acquired: e.target.value })}
                style={S.input}
              />
              <input
                type="number"
                min="0"
                step="any"
                placeholder="1000"
                value={lot.units}
                aria-label={`Units, row ${index + 1}`}
                onChange={(e) => updateLot(setLots, lot.id, { units: e.target.value })}
                style={S.input}
              />
              <input
                type="number"
                min="0"
                step="any"
                placeholder="12000"
                value={lot.cost}
                aria-label={`Cost, row ${index + 1}`}
                onChange={(e) => updateLot(setLots, lot.id, { cost: e.target.value })}
                style={S.input}
              />
              <button
                type="button"
                onClick={() => setLots((rows) => (rows.length > 1 ? rows.filter((r) => r.id !== lot.id) : rows))}
                disabled={lots.length === 1}
                aria-label={`Remove row ${index + 1}`}
                style={{ ...S.iconButton, opacity: lots.length === 1 ? 0.35 : 1 }}
              >
                ×
              </button>
            </div>
          ))}

          <button type="button" onClick={() => setLots((rows) => [...rows, emptyLot()])} style={S.ghostButton}>
            + Add a purchase
          </button>

          <h2 style={{ ...S.h2, marginTop: 28 }}>What you are selling</h2>
          <div style={S.saleGrid}>
            <label style={S.field}>
              <span style={S.label}>Units sold</span>
              <input
                type="number"
                min="0"
                step="any"
                placeholder={totalUnits ? String(totalUnits) : "1000"}
                value={unitsSold}
                onChange={(e) => setUnitsSold(e.target.value)}
                style={S.input}
              />
            </label>
            <label style={S.field}>
              <span style={S.label}>Price per unit (USD)</span>
              <input
                type="number"
                min="0"
                step="any"
                placeholder="24.00"
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                style={S.input}
              />
            </label>
            <label style={S.field}>
              <span style={S.label}>Sale date</span>
              <input type="date" value={disposed} onChange={(e) => setDisposed(e.target.value)} style={S.input} />
            </label>
          </div>

          <button type="button" onClick={submit} disabled={!ready || busy} style={{ ...S.primary, opacity: !ready || busy ? 0.5 : 1 }}>
            {busy ? "Calculating…" : "Show me the number"}
          </button>
        </section>

        {error && (
          <div style={S.error} role="alert">
            {error}
          </div>
        )}

        {result?.ok && <ResultView result={result} />}

        {result?.ok && <EmailCapture schemeCode={schemeCode} />}

        <footer style={S.footer}>
          <p>
            This is a computation, not advice. It tells you what the rules do to a holding you
            describe; it does not tell you what to do about it, and it is not a recommendation to
            buy, sell or hold anything. Figures are estimates for US federal tax only.
          </p>
          {result?.not_modelled && (
            <p>
              Not included in this calculation:{" "}
              {result.not_modelled.map((item) => item.replace(/_/g, " ")).join("; ")}.
            </p>
          )}
          <p>Talk to a qualified tax professional before acting on anything you see here.</p>
          <p style={{ marginTop: 10 }}>
            <Link href="/tools/diagnostic" style={{ color: "var(--accent)" }}>
              See everything you hold measured together →
            </Link>
          </p>
        </footer>
      </div>
    </main>
  );
}

function EmailCapture({ schemeCode }: { schemeCode?: string }) {
  const [email, setEmail] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "done" | "error">("idle");

  // Deliberately placed AFTER the result, never before it. The number is the
  // thing of value and it is given away unconditionally; asking first would
  // make it a toll, which is the opposite of how this earns trust.
  const submit = async () => {
    setState("sending");
    try {
      const response = await fetch("/api/public/pfic/subscribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email,
          consent_text: CONSENT_TEXT,
          source_path: typeof window !== "undefined" ? window.location.pathname : null,
          scheme_code: schemeCode ?? null,
        }),
      });
      setState(response.ok ? "done" : "error");
    } catch {
      setState("error");
    }
  };

  if (state === "done") {
    return (
      <section style={S.capture}>
        <p style={{ ...S.captureBody, margin: 0 }}>
          Thank you — we&rsquo;ll write when the rules or the rates change, and not otherwise.
        </p>
      </section>
    );
  }

  return (
    <section style={S.capture} aria-label="Stay informed">
      <h2 style={{ ...S.h2, marginBottom: 4 }}>These rules keep moving</h2>
      <p style={S.captureBody}>
        Interest rates reset quarterly and the tax treatment is under active change on both
        sides. Leave an address and we&rsquo;ll tell you when something here stops being true.
      </p>
      <div style={S.captureRow}>
        <input
          type="email"
          value={email}
          placeholder="contact@example.com"
          aria-label="Email address"
          onChange={(e) => setEmail(e.target.value)}
          style={{ ...S.input, flex: 1, minWidth: 200 }}
        />
        <button
          type="button"
          onClick={submit}
          disabled={!email.includes("@") || state === "sending"}
          style={{ ...S.primary, opacity: !email.includes("@") || state === "sending" ? 0.5 : 1 }}
        >
          {state === "sending" ? "…" : "Keep me posted"}
        </button>
      </div>
      <p style={S.consent}>{CONSENT_TEXT}</p>
      {state === "error" && (
        <p style={{ ...S.consent, color: "var(--tone-bad)" }}>
          That didn&rsquo;t go through. Please try again.
        </p>
      )}
    </section>
  );
}

function ResultView({ result }: { result: Result }) {
  if (!result.years?.length) {
    return (
      <section style={S.card}>
        <h2 style={S.h2}>No charge arises</h2>
        <p style={S.hint}>{result.note}</p>
      </section>
    );
  }

  return (
    <section style={S.card} aria-label="Result">
      <h2 style={S.h2}>What the excess-distribution rules do to this sale</h2>

      <div style={S.headline}>
        <div>
          <span style={S.headlineNumber}>
            {result.share_of_gain_consumed != null ? pct(result.share_of_gain_consumed) : "—"}
          </span>
          <span style={S.headlineLabel}>of your gain consumed</span>
        </div>
        <div style={S.headlineSplit}>
          <Figure label="Gain" value={result.total_gain} />
          <Figure label="Deferred tax" value={result.deferred_tax} />
          <Figure label="Interest charge" value={result.interest_charge} />
          <Figure label="Current-year tax" value={result.current_year_tax} />
          <Figure label="Total" value={result.total_charge} emphasis />
        </div>
      </div>

      <h3 style={S.h3}>Year by year</h3>
      <p style={S.hint}>
        Your gain is spread evenly across every day you held the fund. Each earlier year is taxed
        as though it had been underpaid tax for that year — which is why the oldest slices carry
        the most interest.
      </p>

      <div style={S.tableWrap}>
        <table style={S.table}>
          <thead>
            <tr>
              <th style={S.th}>Year</th>
              <th style={{ ...S.th, textAlign: "right" }}>Allocated</th>
              <th style={{ ...S.th, textAlign: "right" }}>Rate</th>
              <th style={{ ...S.th, textAlign: "right" }}>Tax</th>
              <th style={{ ...S.th, textAlign: "right" }}>Interest</th>
              <th style={S.th}>Treatment</th>
            </tr>
          </thead>
          <tbody>
            {result.years.map((row) => (
              <tr key={row.year}>
                <td style={S.td}>{row.year}</td>
                <td style={{ ...S.td, ...S.num }}>{usd(row.allocated)}</td>
                <td style={{ ...S.td, ...S.num }}>{pct(row.rate)}</td>
                <td style={{ ...S.td, ...S.num }}>{usd(row.tax)}</td>
                <td style={{ ...S.td, ...S.num }}>{row.interest ? usd(row.interest) : "—"}</td>
                <td style={{ ...S.td, color: "var(--muted)" }}>
                  {row.treatment === "current_year_ordinary" ? "current year" : "prior year, deferred"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {result.review_status === "unreviewed" && (
        <p style={S.provisional}>
          Provisional: these figures use rate tables that have not yet completed professional
          review.
        </p>
      )}
    </section>
  );
}

function Figure({ label, value, emphasis }: { label: string; value?: number; emphasis?: boolean }) {
  return (
    <div>
      <span style={S.figLabel}>{label}</span>
      <span style={{ ...S.figValue, color: emphasis ? "var(--tone-bad)" : "var(--text)" }}>
        {value != null ? usd(value) : "—"}
      </span>
    </div>
  );
}

function updateLot(setLots: React.Dispatch<React.SetStateAction<Lot[]>>, id: number, patch: Partial<Lot>) {
  setLots((rows) => rows.map((row) => (row.id === id ? { ...row, ...patch } : row)));
}

function describeError(code?: string): string {
  switch (code) {
    case "units_sold_exceeds_units_held":
      return "You are selling more units than the purchases add up to.";
    case "disposition_not_after_acquisition":
      return "The sale date needs to be after the earliest purchase date.";
    case "units_must_be_positive":
      return "Every purchase needs a positive number of units.";
    case "no_lots":
      return "Add at least one purchase.";
    default:
      return "We could not compute this. Check the dates and amounts and try again.";
  }
}

const S: Record<string, React.CSSProperties> = {
  page: { background: "var(--bg)", color: "var(--text)", minHeight: "100vh", padding: "48px 20px 96px" },
  wrap: { maxWidth: 860, margin: "0 auto" },
  header: { marginBottom: 32 },
  eyebrow: {
    fontSize: "var(--fs-label)", letterSpacing: ".08em", textTransform: "uppercase",
    color: "var(--accent)", margin: "0 0 12px", fontWeight: 600,
  },
  h1: { fontSize: "var(--fs-display)", lineHeight: 1.12, margin: "0 0 16px", letterSpacing: "-0.02em" },
  stand: { fontSize: "var(--fs-subtitle)", lineHeight: 1.6, color: "var(--text-2)", margin: 0, maxWidth: "62ch" },
  card: {
    background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12,
    padding: 24, marginBottom: 20, boxShadow: "var(--elev-1)",
  },
  h2: { fontSize: "var(--fs-title)", margin: "0 0 6px", letterSpacing: "-0.01em" },
  h3: { fontSize: "var(--fs-subtitle)", margin: "28px 0 6px" },
  hint: { fontSize: "var(--fs-small)", color: "var(--muted)", margin: "0 0 16px", lineHeight: 1.55, maxWidth: "62ch" },
  lotHead: {
    display: "grid", gridTemplateColumns: "1.2fr 1fr 1fr 36px", gap: 10,
    fontSize: "var(--fs-caption)", color: "var(--muted)", textTransform: "uppercase",
    letterSpacing: ".06em", marginBottom: 6,
  },
  lotRow: { display: "grid", gridTemplateColumns: "1.2fr 1fr 1fr 36px", gap: 10, marginBottom: 8 },
  input: {
    background: "var(--input-bg)", border: "1px solid var(--border)", borderRadius: 8,
    padding: "10px 12px", color: "var(--text)", fontSize: "var(--fs-body)", width: "100%",
  },
  iconButton: {
    background: "transparent", border: "1px solid var(--border)", borderRadius: 8,
    color: "var(--muted)", cursor: "pointer", fontSize: 18, lineHeight: 1,
  },
  ghostButton: {
    background: "transparent", border: "1px dashed var(--border-strong)", borderRadius: 8,
    color: "var(--text-2)", padding: "8px 14px", cursor: "pointer", fontSize: "var(--fs-small)", marginTop: 4,
  },
  saleGrid: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 12, marginBottom: 20 },
  field: { display: "flex", flexDirection: "column", gap: 6 },
  label: { fontSize: "var(--fs-caption)", color: "var(--muted)", textTransform: "uppercase", letterSpacing: ".06em" },
  primary: {
    background: "var(--accent)", color: "var(--text-inv)", border: "none", borderRadius: 8,
    padding: "12px 22px", fontSize: "var(--fs-body)", fontWeight: 600, cursor: "pointer",
  },
  notice: {
    background: "var(--tone-warn-bg)", border: "1px solid var(--tone-warn)", borderRadius: 12,
    padding: "16px 20px", marginBottom: 20,
  },
  noticeTitle: { color: "var(--tone-warn)", fontSize: "var(--fs-small)", display: "block", marginBottom: 6 },
  noticeBody: { margin: 0, fontSize: "var(--fs-small)", color: "var(--text-2)", lineHeight: 1.55 },
  error: {
    background: "var(--tone-bad-bg)", border: "1px solid var(--tone-bad)", borderRadius: 12,
    padding: "16px 20px", marginBottom: 20, fontSize: "var(--fs-small)", lineHeight: 1.55, color: "var(--text)",
  },
  headline: {
    display: "flex", flexWrap: "wrap", gap: 28, alignItems: "flex-start",
    padding: "18px 0", borderTop: "1px solid var(--border-soft)", borderBottom: "1px solid var(--border-soft)",
    margin: "12px 0 4px",
  },
  headlineNumber: { display: "block", fontSize: 44, fontWeight: 700, letterSpacing: "-0.03em", color: "var(--tone-bad)", lineHeight: 1 },
  headlineLabel: { display: "block", fontSize: "var(--fs-small)", color: "var(--muted)", marginTop: 6 },
  headlineSplit: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))", gap: 14, flex: 1, minWidth: 260 },
  figLabel: { display: "block", fontSize: "var(--fs-caption)", color: "var(--muted)", textTransform: "uppercase", letterSpacing: ".05em" },
  figValue: { display: "block", fontSize: "var(--fs-body)", fontWeight: 600, fontVariantNumeric: "tabular-nums", marginTop: 3 },
  tableWrap: { overflowX: "auto", border: "1px solid var(--border)", borderRadius: 8 },
  table: { width: "100%", borderCollapse: "collapse", fontSize: "var(--fs-small)", minWidth: 560 },
  th: {
    textAlign: "left", padding: "10px 12px", background: "var(--card2)", color: "var(--muted)",
    fontSize: "var(--fs-caption)", textTransform: "uppercase", letterSpacing: ".06em",
    borderBottom: "1px solid var(--border)", whiteSpace: "nowrap", fontWeight: 600,
  },
  td: { padding: "10px 12px", borderBottom: "1px solid var(--border-soft)" },
  num: { textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" },
  provisional: { fontSize: "var(--fs-caption)", color: "var(--tone-warn)", marginTop: 12 },
  capture: {
    background: "var(--accent-bg)", border: "1px solid var(--accent-border)",
    borderRadius: 12, padding: 24, marginBottom: 20,
  },
  captureBody: { fontSize: "var(--fs-small)", color: "var(--text-2)", lineHeight: 1.55, margin: "0 0 14px", maxWidth: "60ch" },
  captureRow: { display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" },
  consent: { fontSize: "var(--fs-caption)", color: "var(--muted)", margin: "10px 0 0", lineHeight: 1.5, maxWidth: "62ch" },
  footer: {
    fontSize: "var(--fs-caption)", color: "var(--muted)", lineHeight: 1.6,
    borderTop: "1px solid var(--border-soft)", paddingTop: 18, marginTop: 8,
  },
};
