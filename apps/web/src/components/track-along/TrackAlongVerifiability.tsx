"use client";

/**
 * TrackAlongVerifiability — the moat surface (design §3): the honest maturity banner, the Ledger Wall of
 * write-once commitments (with forward/backtest badges + committed_at + digests), the interactive
 * "verify it yourself" drawer that re-derives a sealed anchor's SHA-256 IN THE BROWSER, and the clearly
 * separated backtest section. Nothing here claims performance — it proves the process was sealed honestly.
 *
 * The two honesty guards (Part 1) are respected throughout: forward vs backtest anchors are badged and
 * never conflated, and dated-LLM books live only in the archival/backtest area, never the live record.
 */

import React, { useEffect, useMemo, useState } from "react";
import {
  getBookPublicRecord, getForwardLedgerRecord, getAnchorRows,
  type BookPublicRecord, type BookRecordBook, type ForwardLedgerRecord, type ForwardLedgerArm, type AnchorRows,
} from "@/lib/client";
import { LabelChip, ProvenanceChip, StatusChip, LlmChip, HaircutTable, DisclosureBlock, strategyName } from "./labels";

const card: React.CSSProperties = {
  padding: "22px 24px", background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12,
};
const h2: React.CSSProperties = { fontSize: "1.05rem", fontWeight: 800, margin: 0 };
const sub: React.CSSProperties = { marginTop: 8, fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.6 };

function shortHex(d?: string | null): string { return d ? `${d.slice(0, 16)}…` : "—"; }
function humanDate(iso?: string | null): string {
  if (!iso) return "—";
  try { return new Date(iso).toISOString().slice(0, 10); } catch { return iso; }
}

// ---- Client-side digest recompute (reproduces forward_ledger._compute_signal_digest) ----
async function recomputeDigest(ar: AnchorRows): Promise<string | null> {
  try {
    const cols = ar.digest_recipe.digest_columns;
    const lines: string[] = [];
    for (const row of ar.rows) {
      const parts: string[] = [
        String(row["symbol"] ?? ""), String(row["region"] ?? ""), ar.anchor_date, ar.model_version,
      ];
      for (const c of cols) {
        const v = row[c];
        parts.push(v === null || v === undefined || v === "" ? "" : Number(v).toFixed(6));
      }
      lines.push(parts.join("|") + "\n");
    }
    const buf = new TextEncoder().encode(lines.join(""));
    const hash = await crypto.subtle.digest("SHA-256", buf);
    return Array.from(new Uint8Array(hash)).map((b) => b.toString(16).padStart(2, "0")).join("");
  } catch {
    return null;
  }
}

function VerifyDrawer({ anchor, modelVersion }: { anchor: string; modelVersion: string }) {
  const [ar, setAr] = useState<AnchorRows | null>(null);
  const [recomputed, setRecomputed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(false);

  async function load() {
    setBusy(true); setErr(false);
    try {
      const data = await getAnchorRows(anchor, modelVersion);
      setAr(data);
      if (data?.ok) setRecomputed(await recomputeDigest(data));
    } catch { setErr(true); }
    setBusy(false);
  }

  const matches = ar?.committed_digest && recomputed ? ar.committed_digest === recomputed : null;

  function download() {
    if (!ar) return;
    const blob = new Blob([JSON.stringify({ anchor_date: ar.anchor_date, model_version: ar.model_version,
      committed_digest: ar.committed_digest, digest_recipe: ar.digest_recipe, rows: ar.rows }, null, 2)],
      { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = `dawo-sealed-${ar.model_version.replace(/[:]/g, "_")}-${ar.anchor_date}.json`;
    a.click(); URL.revokeObjectURL(url);
  }

  return (
    <details style={{ marginTop: 10 }} onToggle={(e) => { if ((e.target as HTMLDetailsElement).open && !ar && !busy) load(); }}>
      <summary style={{ cursor: "pointer", fontSize: "0.8rem", fontWeight: 700, color: "var(--accent-text, #4ea1d3)" }}>
        Recompute the {anchor} digest →
      </summary>
      <div style={{ marginTop: 12, fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.6 }}>
        {busy && <div style={{ color: "var(--muted)" }}>Loading sealed rows…</div>}
        {err && <div style={{ color: "var(--tone-bad)" }}>Could not load the sealed rows.</div>}
        {ar?.ok && (
          <>
            <p style={{ margin: "0 0 10px" }}>
              The browser hashes the {ar.n} sealed rows with the published recipe and compares the result to the digest
              committed on <strong>{humanDate(ar.committed_at)}</strong>.
            </p>
            <div style={{
              display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 12,
              padding: "10px 12px", borderRadius: 8,
              background: matches ? "var(--tone-good-bg)" : "var(--card2)",
              border: `1px solid ${matches ? "var(--tone-good-border)" : "var(--border)"}`,
            }}>
              <span style={{ fontSize: "1.1rem" }}>{matches === null ? "…" : matches ? "✅" : "⚠️"}</span>
              <div style={{ fontSize: "0.76rem" }}>
                <div>Committed digest: <code>{shortHex(ar.committed_digest)}</code></div>
                <div>Recomputed in your browser: <code>{shortHex(recomputed)}</code></div>
                <div style={{ fontWeight: 700, color: matches ? "var(--tone-good)" : "var(--muted)", marginTop: 2 }}>
                  {matches === null ? "Recomputing…" : matches ? "Match — the seal is intact." : "Recomputed value differs."}
                </div>
              </div>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
              <button onClick={download} style={{
                padding: "6px 12px", borderRadius: 6, border: "1px solid var(--accent-border)",
                background: "var(--accent-bg)", color: "var(--accent-text, #4ea1d3)", fontSize: "0.76rem",
                fontWeight: 700, cursor: "pointer",
              }}>Download the sealed rows (JSON)</button>
            </div>
            <details>
              <summary style={{ cursor: "pointer", fontSize: "0.76rem", fontWeight: 700, color: "var(--muted)" }}>
                Recipe (any language)
              </summary>
              <div style={{ marginTop: 8 }}>
                <p style={{ margin: "0 0 8px", color: "var(--muted)" }}>{ar.digest_recipe.note}</p>
                <pre style={{
                  overflowX: "auto", padding: "12px 14px", background: "var(--bg-inset)", borderRadius: 8,
                  fontSize: "0.72rem", lineHeight: 1.5, color: "var(--text)", margin: 0,
                }}>{`# Python — reproduce the committed digest from the downloaded rows
import hashlib, json
d = json.load(open("dawo-sealed-....json"))
cols = d["digest_recipe"]["digest_columns"]
h = hashlib.sha256()
for r in d["rows"]:                       # rows are already symbol-sorted
    parts = [str(r["symbol"] or ""), str(r["region"] or ""),
             d["anchor_date"], d["model_version"]]
    for c in cols:
        v = r.get(c)
        parts.append("" if v is None else f"{float(v):.6f}")
    h.update(("|".join(parts) + "\\n").encode())
assert h.hexdigest() == d["committed_digest"]   # -> nothing moved`}</pre>
              </div>
            </details>
          </>
        )}
        {ar && !ar.ok && <div style={{ color: "var(--muted)" }}>No sealed rows are available for this anchor yet.</div>}
      </div>
    </details>
  );
}

type WallRow = {
  pod: string; model_version: string; llm_provenance: string; reasoning_model: string;
  anchor_date: string; n_positions: number; status: string; provenance: string;
  committed_at: string | null; digest: string | null; verified: boolean | null;
  book_return_365d: number | null;
};

function flattenBooks(books: BookRecordBook[]): WallRow[] {
  const out: WallRow[] = [];
  for (const b of books) {
    for (const a of b.anchors) {
      out.push({
        pod: b.book_type, model_version: b.model_version, llm_provenance: b.llm_provenance,
        reasoning_model: b.reasoning_model, anchor_date: a.anchor_date, n_positions: a.n_positions,
        status: a.status, provenance: a.provenance, committed_at: a.committed_at,
        digest: a.commitment_digest, verified: a.commitment_verified, book_return_365d: a.book_return_365d,
      });
    }
  }
  return out;
}

/**
 * The signal-ledger arm's sealed anchors (Anchor / Sealed / Matures / Status / Commitment).
 * This is the per-anchor maturity table that used to live in the standalone ForwardLedgerPanel —
 * folded in here so the whole forward-ledger story (book + signal arm + interactive verify) is one
 * cohesive section instead of two far-apart ones.
 */
function SignalAnchorTable({ anchors }: { anchors: ForwardLedgerArm["anchors"] }) {
  return (
    <div style={{ marginTop: 12, overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.76rem", minWidth: 520 }}>
        <thead>
          <tr style={{ color: "var(--muted)", textAlign: "left" }}>
            <th style={{ padding: "6px 10px 6px 0", fontWeight: 600 }}>Anchor</th>
            <th style={{ padding: "6px 10px", fontWeight: 600 }}>Sealed</th>
            <th style={{ padding: "6px 10px", fontWeight: 600 }}>Matures</th>
            <th style={{ padding: "6px 10px", fontWeight: 600 }}>Status</th>
            <th style={{ padding: "6px 0 6px 10px", fontWeight: 600 }}>Commitment</th>
          </tr>
        </thead>
        <tbody>
          {anchors.map((a) => (
            <tr key={a.anchor_date} style={{ borderTop: "1px solid var(--border-soft)" }}>
              <td style={{ padding: "8px 10px 8px 0", fontWeight: 600 }}>{a.anchor_date}</td>
              <td style={{ padding: "8px 10px", color: "var(--text-2, var(--text))" }}>
                {a.sealed_predictions}
                {a.settled > 0 && <span style={{ color: "var(--muted)" }}> · {a.settled} settled</span>}
              </td>
              <td style={{ padding: "8px 10px", color: "var(--muted)" }}>{a.matures_on}</td>
              <td style={{ padding: "8px 10px" }}>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 4, alignItems: "center" }}>
                  <StatusChip status={a.status} />
                  {a.provenance && a.provenance !== "forward" && <ProvenanceChip provenance={a.provenance} />}
                </div>
              </td>
              <td style={{ padding: "8px 0 8px 10px" }}>
                <code title={a.commitment_digest ?? undefined} style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
                  {shortHex(a.commitment_digest)}
                </code>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function WallTable({ rows }: { rows: WallRow[] }) {
  return (
    <div style={{ marginTop: 12, overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.76rem", minWidth: 640 }}>
        <thead>
          <tr style={{ color: "var(--muted)", textAlign: "left" }}>
            <th style={{ padding: "6px 10px 6px 0", fontWeight: 600 }}>Pod</th>
            <th style={{ padding: "6px 10px", fontWeight: 600 }}>Anchor</th>
            <th style={{ padding: "6px 10px", fontWeight: 600 }}>Positions</th>
            <th style={{ padding: "6px 10px", fontWeight: 600 }}>Status</th>
            <th style={{ padding: "6px 10px", fontWeight: 600 }}>Committed</th>
            <th style={{ padding: "6px 0 6px 10px", fontWeight: 600 }}>Digest</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={`${r.model_version}-${r.pod}-${r.anchor_date}-${i}`} style={{ borderTop: "1px solid var(--border-soft)" }}>
              <td style={{ padding: "8px 10px 8px 0", fontWeight: 700 }}>
                {strategyName(r.pod)}
              </td>
              <td style={{ padding: "8px 10px", color: "var(--text-2, var(--text))" }}>{r.anchor_date}</td>
              <td style={{ padding: "8px 10px", color: "var(--muted)" }}>{r.n_positions}</td>
              <td style={{ padding: "8px 10px" }}>
                <div style={{ display: "flex", gap: 4, flexWrap: "wrap", alignItems: "center" }}>
                  <StatusChip status={r.status} />
                  {r.provenance !== "forward" && <ProvenanceChip provenance={r.provenance} />}
                  {r.book_return_365d != null && (
                    <span style={{ fontWeight: 700, color: r.book_return_365d >= 0 ? "var(--tone-good)" : "var(--tone-bad)" }}>
                      {(r.book_return_365d * 100).toFixed(1)}%
                    </span>
                  )}
                </div>
              </td>
              <td style={{ padding: "8px 10px", color: "var(--muted)", whiteSpace: "nowrap" }}>
                {humanDate(r.committed_at)}
                {r.verified === true && <span title="Current rows still hash to the committed digest." style={{ marginLeft: 6, color: "var(--tone-good)" }}>✅</span>}
                {r.verified === false && <span title="Digest drifted since commitment." style={{ marginLeft: 6, color: "var(--tone-bad)" }}>⚠️</span>}
              </td>
              <td style={{ padding: "8px 0 8px 10px" }}>
                <code title={r.digest ?? undefined} style={{ fontSize: "0.7rem", color: "var(--muted)" }}>{shortHex(r.digest)}</code>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function TrackAlongVerifiability() {
  const [book, setBook] = useState<BookPublicRecord | null>(null);
  const [ledger, setLedger] = useState<ForwardLedgerRecord | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([getBookPublicRecord().catch(() => null), getForwardLedgerRecord().catch(() => null)])
      .then(([b, l]) => { if (!cancelled) { setBook(b); setLedger(l); } })
      .catch(() => { if (!cancelled) setFailed(true); });
    return () => { cancelled = true; };
  }, []);

  const liveRows = useMemo(() => (book?.ok ? flattenBooks(book.books) : []), [book]);
  const archivalRows = useMemo(() => (book?.ok ? flattenBooks(book.archival_backtest_books || []) : []), [book]);
  // Backtest-provenance anchors inside the LIVE (deterministic) books, surfaced separately below.
  const backtestInLive = useMemo(() => liveRows.filter((r) => r.provenance !== "forward"), [liveRows]);
  const forwardInLive = useMemo(() => liveRows.filter((r) => r.provenance === "forward"), [liveRows]);

  // Current-LLM signal arm(s), for the interactive verify drawer (rows are downloadable; book weights are not).
  const currentLlmArms = useMemo(
    () => (ledger?.arms ?? []).filter((a) => a.llm_provenance === "llm_current"),
    [ledger],
  );

  if (failed || (!book && !ledger)) return null;
  if (book && !book.ok && ledger && !ledger.ok) return null;

  const nSealed = liveRows.length + archivalRows.length;
  const nSettledForward = forwardInLive.filter((r) => r.status === "settled").length;
  const asOf = book?.as_of || ledger?.as_of || "";
  const currentLlm = book?.current_llm_model || ledger?.current_llm_model || "the current frontier model";

  return (
    <section style={{ marginTop: 44, marginBottom: 40, display: "flex", flexDirection: "column", gap: 20 }}>
      <div>
        <h2 style={{ fontSize: "1.5rem", fontWeight: 800, margin: 0 }}>Testing strategies in public</h2>
        <p style={{ ...sub, fontSize: "0.9rem" }}>
          Separately from the company-by-company research above, Dawo tests whole
          investment strategies — rules for what to hold and when. This section is the
          record of that work, published as it happens rather than after the fact.
        </p>
        <p style={{ ...sub, fontSize: "0.9rem", marginTop: 10 }}>
          The method is simple and deliberately awkward for us: every set of positions is
          written down, fingerprinted and timestamped <em>before</em> anyone can know how it
          performed. That makes it impossible to quietly drop the tests that went badly,
          which is the usual way published track records flatter themselves. No real money
          is involved.
        </p>
        <p style={{ ...sub, fontSize: "0.86rem", marginTop: 10, color: "var(--muted)" }}>
          Two words recur below. A <strong>strategy</strong> is one set of rules — say,
          &ldquo;hold the cheapest quality companies&rdquo;. The <strong>combined
          portfolio</strong> is what you get from running several together, which is the
          thing actually being measured. Nothing here is investable today.
        </p>
      </div>

      <div style={{ ...card, borderLeft: "3px solid var(--accent)" }}>
        <h2 style={h2}>Where this stands</h2>
        <p style={{ ...sub, marginTop: 6 }}>
          <strong style={{ color: "var(--text)" }}>Nothing has finished yet.</strong> Every
          forward test needs a year to run and the first ones settle in 2027, so there is no
          live performance to report and none is claimed anywhere below.
        </p>
        <p style={{ ...sub, marginTop: 10 }}>
          <strong style={{ color: "var(--text)" }}>The backtests were wrong, and we
          republished them.</strong> An internal review in July 2026 found four defects in
          the research code — losses were being clipped, delisted companies were not marked,
          and short positions were assumed in companies that cannot actually be borrowed.
          Correcting them took the headline result from a 1.70 Sharpe with 7.71% annual alpha
          to a 0.16 Sharpe with 0.08% — statistically indistinguishable from zero. The
          original figures are still shown below alongside each correction, because a
          restatement you cannot audit is just a different claim.
        </p>
      </div>

      {/* Status line — factual. */}
      <div style={{ ...card, background: "var(--accent-bg)", border: "1px solid var(--accent-border)" }}>
        <div style={{ fontSize: "0.9rem", lineHeight: 1.6, color: "var(--text)" }}>
          As of {humanDate(asOf)}: <strong>{nSealed}</strong> anchors sealed, <strong>{nSettledForward}</strong> settled
          to the 12-month horizon. First settlement: 2027.
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 12 }}>
          <LabelChip label="PAPER" tone="muted" />
          <LabelChip label="SEALED FORWARD" tone="accent" />
          <LabelChip label={`Live LLM · ${currentLlm}`} tone="accent" />
          <LabelChip label="No capital moved" tone="muted" />
        </div>
      </div>

      {/* Ledger Wall — the live forward record (current-LLM + deterministic pods). */}
      <div style={card}>
        <h2 style={h2}>What has been sealed so far</h2>
        <p style={sub}>
          Each anchor is a SHA-256 digest over its positions, committed at the sealed date. Dated-model arms are shown
          only in the backtest section below.
        </p>
        {forwardInLive.length > 0 ? <WallTable rows={forwardInLive} />
          : <p style={{ ...sub, marginTop: 12 }}>No forward-sealed pod anchors are loaded yet.</p>}
      </div>

      {/* The sealed signal ledger — a separate, stricter record than the book above, PLUS the
          interactive current-LLM verify. Folds in the standalone ForwardLedgerPanel so the whole
          forward-ledger story lives in one cohesive section. */}
      {currentLlmArms.length > 0 && (
        <details style={card}>
          <summary style={{ cursor: "pointer", listStyle: "revert" }}>
            <span style={{ ...h2, display: "inline" }}>The record of every signal</span>
            <span style={{ fontSize: "0.78rem", color: "var(--muted)", marginLeft: 8 }}>
              {currentLlmArms.length} arms — open to verify a fingerprint
            </span>
          </summary>
          <p style={{ ...sub, marginTop: 10 }}>
            A second record, kept the same way: the model&apos;s view of a fixed list of
            companies, fingerprinted on the day it was formed. The return it will be judged
            against does not exist yet — <strong>nothing here has matured, so no performance
            is claimed.</strong> The rows and the recipe are published, so anyone can
            recompute a fingerprint and check it against what was committed.
          </p>
          <p style={{ ...sub, fontSize: "0.8rem", color: "var(--muted)", marginTop: 8 }}>
            The arms below are the same model asked in different ways, kept apart so one
            cannot quietly stand in for another later.
          </p>
          {currentLlmArms.map((arm) => (
            <div key={arm.model_version} style={{ marginTop: 18 }}>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "baseline" }}>
                <span style={{ fontWeight: 700, fontSize: "0.9rem" }}>{arm.reasoning_model}</span>
                <LlmChip provenance={arm.llm_provenance} model={arm.reasoning_model} />
                <span style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
                  {arm.total_sealed} sealed · <code style={{ fontSize: "0.72rem" }}>{arm.model_version}</code>
                </span>
              </div>
              {arm.performance?.ensemble_ic ? (
                <div style={{ marginTop: 10, fontSize: "0.84rem" }}>
                  Ensemble rank IC{" "}
                  <strong>{arm.performance.ensemble_ic.orth_to_qv?.toFixed(3) ?? "—"}</strong>{" "}
                  <span style={{ color: "var(--muted)" }}>
                    (orthogonal to value + quality; raw {arm.performance.ensemble_ic.raw?.toFixed(3) ?? "—"})
                  </span>
                </div>
              ) : (
                arm.performance_note && (
                  <div style={{ marginTop: 10, fontSize: "0.82rem", color: "var(--muted)" }}>{arm.performance_note}</div>
                )
              )}
              <SignalAnchorTable anchors={arm.anchors} />
              {arm.anchors.filter((a) => a.provenance === "forward").map((a) => (
                <VerifyDrawer key={a.anchor_date} anchor={a.anchor_date} modelVersion={arm.model_version} />
              ))}
            </div>
          ))}
          {ledger?.methodology && Object.keys(ledger.methodology).length > 0 && (
            <details style={{ marginTop: 18 }}>
              <summary style={{ cursor: "pointer", fontSize: "0.84rem", fontWeight: 700, color: "var(--muted)" }}>
                Method
              </summary>
              <ul style={{ margin: "10px 0 0", paddingLeft: 20, display: "flex", flexDirection: "column", gap: 6, fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.6 }}>
                {Object.entries(ledger.methodology).map(([k, v]) => (
                  <li key={k}><strong>{k.replace(/_/g, " ")}</strong> — {v}</li>
                ))}
              </ul>
            </details>
          )}
        </details>
      )}

      {/* The haircut — backtest vs realistic estimate. */}
      <div style={card}>
        <h2 style={h2}>Backtest vs. realistic estimate</h2>
        <div style={{ marginTop: 6 }}><HaircutTable /></div>
      </div>

      {/* Backtest section — clearly amber, below the fold, never forward validation. */}
      {(archivalRows.length > 0 || backtestInLive.length > 0) && (
        <details style={{ ...card, background: "var(--card2)" }}>
          <summary style={{ cursor: "pointer", listStyle: "revert" }}>
            <span style={{ ...h2, display: "inline" }}>Backtest anchors</span>
            <span style={{ fontSize: "0.78rem", color: "var(--muted)", marginLeft: 8 }}>
              {backtestInLive.length + archivalRows.length} rows — open to check a digest
            </span>
          </summary>
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginTop: 10 }}>
            <LabelChip label="BACKTEST — NOT FORWARD" tone="warn" />
          </div>
          <p style={sub}>
            Anchors sealed after their outcome window, or using a dated model. These are in-sample, not forward.
          </p>
          {backtestInLive.length > 0 && <WallTable rows={backtestInLive} />}
          {archivalRows.length > 0 && (
            <div style={{ marginTop: 16 }}>
              <div style={{ fontSize: "0.8rem", fontWeight: 700, color: "var(--muted)", marginBottom: 4 }}>
                Dated-LLM arms (archival)
              </div>
              <WallTable rows={archivalRows} />
            </div>
          )}
        </details>
      )}

      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <DisclosureBlock kind="hypothetical" />
        <DisclosureBlock kind="not_advice" />
      </div>
    </section>
  );
}
