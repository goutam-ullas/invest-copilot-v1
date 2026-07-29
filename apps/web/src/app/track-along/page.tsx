"use client";

/**
 * /track-along — the PAID (Pro) replication dashboard SHELL (design §7.4, Phase 1 item 5).
 *
 * Shows the model's CURRENT book — live pod weights, the monthly rebalance diffs, and the retail ETF-proxy
 * kit with its fidelity backtest. It shows POSITIONS + REASONING, NOT performance (there is no matured
 * forward performance yet — and that's fine; the value here is the current book + the why).
 *
 * COMPLIANCE POSTURE: everything is the model's state, published identically to every subscriber —
 * observational ("the model holds / trimmed X"), never directive ("you should buy X"). Nothing branches on
 * the user's portfolio. Research, not advice; Dawo never trades or moves money. The server gates every
 * endpoint with require_plan("pro"); this page renders a locked preview when the API says not-Pro.
 */

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { AuthProvider } from "@/providers/AuthProvider";
import {
  getRetailProxy, getBookPositions, getBookRebalances,
  type RetailProxy, type BookPositions, type BookRebalances,
} from "@/lib/client";
import { LabelChip, ProvenanceChip, HaircutTable, DisclosureBlock } from "@/components/track-along/labels";
import { MobileMenuToggle } from "@/components/landing/LandingInteractive";

const card: React.CSSProperties = { padding: "20px 22px", background: "var(--card)", border: "1px solid var(--border)", borderRadius: 12 };
const h2: React.CSSProperties = { fontSize: "1.05rem", fontWeight: 800, margin: 0 };
const sub: React.CSSProperties = { marginTop: 6, fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.55 };

const HEADLINE_PODS = [
  { book_type: "macro_rotation", label: "Sector rotation" },
  { book_type: "carry_curve", label: "Duration carry" },
  { book_type: "merger_arb", label: "Merger arb" },
];

function pctW(w: number | null | undefined): string {
  if (typeof w !== "number") return "—";
  return `${(w * 100).toFixed(1)}%`;
}
function humanDate(iso?: string | null): string {
  if (!iso) return "—";
  try { return new Date(iso).toISOString().slice(0, 10); } catch { return iso; }
}

function LockedView() {
  return (
    <div style={{ ...card, textAlign: "center", padding: "48px 24px" }}>
      <div style={{ fontSize: "1.2rem", fontWeight: 800, marginBottom: 8 }}>Track-Along is a Pro feature</div>
      <p style={{ ...sub, maxWidth: 520, margin: "0 auto 18px" }}>
        The public record is free — enough to trust it. Pro unlocks what you need to replicate it: current pod
        weights, the monthly rebalance diffs with reasoning, and the retail ETF-proxy kit. Research, not advice.
      </p>
      <Link href="/pricing" style={{
        padding: "10px 22px", borderRadius: 8, background: "var(--accent, #1A8FD4)", color: "#fff",
        fontSize: "0.86rem", fontWeight: 700, textDecoration: "none",
      }}>Unlock with Pro</Link>
      <div style={{ marginTop: 14 }}>
        <Link href="/methodology" style={{ color: "var(--accent-text, #4ea1d3)", fontSize: "0.8rem" }}>
          See the free sealed record →
        </Link>
      </div>
    </div>
  );
}

function ProxyCard({ proxy }: { proxy: RetailProxy }) {
  const fb = proxy.fidelity_backtest;
  const perf = fb?.proxy_performance;
  const vs = fb?.vs_sp500;
  return (
    <div style={card}>
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginBottom: 4 }}>
        <h2 style={h2}>Retail ETF-proxy kit</h2>
        <LabelChip label="PAPER" tone="muted" />
        <LabelChip label={`Version ${proxy.version}`} tone="accent" />
      </div>
      <p style={sub}>
        The closest a long-only, no-futures, no-shorting retail account gets to the book&apos;s shape (low beta,
        alternatives-tilted, diversified). {proxy.n_etfs} ETFs, rebalanced monthly on a deterministic rule.
        Published identically to everyone — not a recommendation to buy.
      </p>

      {/* Sleeves + fidelity */}
      <div style={{ marginTop: 14, overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.78rem", minWidth: 560 }}>
          <thead>
            <tr style={{ color: "var(--muted)", textAlign: "left" }}>
              <th style={{ padding: "6px 10px 6px 0", fontWeight: 600 }}>Sleeve</th>
              <th style={{ padding: "6px 10px", fontWeight: 600 }}>ETFs</th>
              <th style={{ padding: "6px 10px", fontWeight: 600 }}>Fidelity</th>
              <th style={{ padding: "6px 0 6px 10px", fontWeight: 600 }}>What&apos;s lost</th>
            </tr>
          </thead>
          <tbody>
            {proxy.sleeves.map((s) => (
              <tr key={s.sleeve} style={{ borderTop: "1px solid var(--border-soft)" }}>
                <td style={{ padding: "8px 10px 8px 0", fontWeight: 700 }}>{s.sleeve}</td>
                <td style={{ padding: "8px 10px" }}>
                  {s.etfs.map(([tk, w]) => (
                    <span key={tk} style={{ marginRight: 8, whiteSpace: "nowrap" }}>
                      <strong>{tk}</strong> <span style={{ color: "var(--muted)" }}>{pctW(w)}</span>
                    </span>
                  ))}
                </td>
                <td style={{ padding: "8px 10px" }}>
                  <LabelChip label={s.fidelity} tone={s.fidelity.startsWith("high") ? "good" : s.fidelity.startsWith("low") ? "bad" : "warn"} />
                </td>
                <td style={{ padding: "8px 0 8px 10px", color: "var(--muted)", lineHeight: 1.45 }}>{s.lost}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Fidelity backtest */}
      {fb?.ok && perf && vs && (
        <div style={{ marginTop: 18 }}>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 8 }}>
            <div style={{ fontSize: "0.86rem", fontWeight: 700 }}>Fidelity backtest</div>
            <LabelChip label="BACKTEST" tone="warn" />
            <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>
              {fb.window?.months} months · {fb.window?.start} → {fb.window?.end}
            </span>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))", gap: 10 }}>
            {[
              { k: "Sharpe", v: perf["sharpe"]?.toFixed(2), tone: "warn" },
              { k: "Ann. return", v: perf["ann_return"] != null ? `${(Number(perf["ann_return"]) * 100).toFixed(1)}%` : "—" },
              { k: "Ann. vol", v: perf["ann_vol"] != null ? `${(Number(perf["ann_vol"]) * 100).toFixed(1)}%` : "—" },
              { k: "Max drawdown", v: perf["max_drawdown"] != null ? `${(Number(perf["max_drawdown"]) * 100).toFixed(1)}%` : "—" },
              { k: "Beta to S&P", v: vs.beta_to_spy?.toFixed(2), tone: "accent" },
              { k: "Corr to S&P", v: vs.correlation_to_spy?.toFixed(2), tone: "accent" },
            ].map((m) => (
              <div key={m.k} style={{ padding: "10px 12px", background: "var(--card2)", border: "1px solid var(--border-soft)", borderRadius: 8 }}>
                <div style={{ fontSize: "0.66rem", color: "var(--muted)", marginBottom: 2 }}>{m.k}</div>
                <div style={{ fontSize: "1.1rem", fontWeight: 800, color: m.tone === "warn" ? "var(--tone-warn)" : m.tone === "accent" ? "var(--accent-text, #4ea1d3)" : "var(--text)" }}>
                  {m.v ?? "—"}
                </div>
              </div>
            ))}
          </div>
          <ul style={{ margin: "12px 0 0", paddingLeft: 18, fontSize: "0.72rem", color: "var(--muted)", lineHeight: 1.55, display: "flex", flexDirection: "column", gap: 3 }}>
            {(fb.caveats ?? []).map((c, i) => <li key={i}>{c}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}

function PodCard({ label, positions, rebalances }: { label: string; positions?: BookPositions; rebalances?: BookRebalances }) {
  if (!positions?.ok) return null;
  const latestRebalance = rebalances?.ok ? rebalances.rebalances[0] : undefined;
  return (
    <div style={card}>
      <div style={{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap", marginBottom: 4 }}>
        <h2 style={{ ...h2, fontSize: "0.95rem" }}>{label}</h2>
        <LabelChip label="PAPER" tone="muted" />
        <ProvenanceChip provenance={positions.provenance} />
        <span style={{ fontSize: "0.72rem", color: "var(--muted)" }}>as of {positions.anchor_date} · {positions.n} names</span>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
        <div>
          <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--muted)", marginBottom: 6 }}>Current weights</div>
          {positions.positions.slice(0, 8).map((p) => (
            <div key={p.symbol} style={{ display: "flex", justifyContent: "space-between", fontSize: "0.78rem", padding: "3px 0", borderBottom: "1px solid var(--border-soft)" }}>
              <span style={{ fontWeight: 600 }}>{p.symbol}</span>
              <span style={{ color: "var(--muted)" }}>{pctW(p.weight)}</span>
            </div>
          ))}
        </div>
        <div>
          <div style={{ fontSize: "0.72rem", fontWeight: 700, color: "var(--muted)", marginBottom: 6 }}>
            Latest rebalance {latestRebalance ? `(${latestRebalance.anchor_date})` : ""}
          </div>
          {latestRebalance && latestRebalance.changes.length > 0 ? (
            latestRebalance.changes.slice(0, 8).map((c) => (
              <div key={c.symbol} style={{ display: "flex", justifyContent: "space-between", gap: 8, fontSize: "0.76rem", padding: "3px 0", borderBottom: "1px solid var(--border-soft)" }}>
                <span style={{ fontWeight: 600 }}>{c.symbol}</span>
                <span style={{
                  color: c.change === "added" || c.change === "increased" ? "var(--tone-good)"
                    : c.change === "removed" || c.change === "decreased" ? "var(--tone-bad)" : "var(--muted)",
                }}>
                  {c.change} {c.change !== "removed" ? `→ ${pctW(c.new_weight)}` : ""}
                </span>
              </div>
            ))
          ) : (
            <div style={{ fontSize: "0.76rem", color: "var(--muted)" }}>No prior anchor to diff against yet.</div>
          )}
        </div>
      </div>
    </div>
  );
}

function Dashboard() {
  const [proxy, setProxy] = useState<RetailProxy | null>(null);
  const [pods, setPods] = useState<Record<string, { positions?: BookPositions; rebalances?: BookRebalances }>>({});
  const [locked, setLocked] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const p = await getRetailProxy();
        if (cancelled) return;
        if ((p as any)?.status === 403 || (p && (p as any).error === "upgrade_required")) { setLocked(true); setLoading(false); return; }
        setProxy(p);
      } catch (e: any) {
        // require_plan returns 403 for non-Pro; treat as locked.
        if (String(e?.message || e).includes("403") || String(e?.status) === "403") { setLocked(true); setLoading(false); return; }
      }
      // Best-effort pod fetches (independent).
      for (const pod of HEADLINE_PODS) {
        try {
          const [pos, reb] = await Promise.all([
            getBookPositions(pod.book_type).catch(() => undefined),
            getBookRebalances(pod.book_type).catch(() => undefined),
          ]);
          if (!cancelled) setPods((prev) => ({ ...prev, [pod.book_type]: { positions: pos, rebalances: reb } }));
        } catch { /* skip pod */ }
      }
      if (!cancelled) setLoading(false);
    })();
    return () => { cancelled = true; };
  }, []);

  if (loading) return <div style={{ padding: 80, textAlign: "center", color: "var(--muted)" }}>Loading the model book…</div>;
  if (locked) return <LockedView />;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div style={{ ...card, background: "var(--accent-bg)", border: "1px solid var(--accent-border)" }}>
        <div style={{ fontSize: "0.86rem", lineHeight: 1.6 }}>
          <strong>This is the model&apos;s current book.</strong> Positions and the reasoning behind each monthly
          change — the same bytes for every subscriber. No performance is claimed until the sealed ledger matures
          (first reads 2027). Observational, not advice: Dawo publishes the model and never trades or moves money.
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 10 }}>
          <LabelChip label="PAPER" tone="muted" />
          <LabelChip label="PRO" tone="accent" />
          <LabelChip label="No performance claimed yet" tone="muted" />
        </div>
      </div>

      {proxy?.book_type && <ProxyCard proxy={proxy} />}

      {HEADLINE_PODS.map((pod) => (
        <PodCard key={pod.book_type} label={pod.label}
          positions={pods[pod.book_type]?.positions} rebalances={pods[pod.book_type]?.rebalances} />
      ))}

      <div style={{ marginTop: 4 }}>
        <div style={{ fontSize: "0.86rem", fontWeight: 700, marginBottom: 8 }}>When performance arrives, here is the haircut</div>
        <div style={card}><HaircutTable /></div>
      </div>

      <DisclosureBlock kind="not_advice" />
    </div>
  );
}

export default function TrackAlongPage() {
  return (
    <AuthProvider skipRedirect>
      <div className="landing">
        <nav className="landingNav">
          <a href="/" className="landingBrand">Dawo</a>
          <div className="landingNavLinks">
            <a href="/methodology" className="landingNavLink">Methodology</a>
            <a href="/login" className="landingNavLink">Sign in</a>
            <a href="/demo" className="landingNavCta">See it live</a>
          </div>
          <MobileMenuToggle />
        </nav>
        <main style={{ maxWidth: 1000, margin: "0 auto", padding: "40px 24px 80px", color: "var(--text)" }}>
          <header style={{ marginBottom: 24 }}>
            <h1 style={{ fontSize: "2rem", fontWeight: 800, margin: 0 }}>Track-Along</h1>
            <p style={{ marginTop: 8, fontSize: "0.92rem", color: "var(--muted)", lineHeight: 1.55 }}>
              Follow the systematic paper book: current pod weights, every monthly rebalance with the reasoning,
              and a retail ETF-proxy you can approximate yourself — fidelity honestly disclosed.
            </p>
          </header>
          <Dashboard />
        </main>
      </div>
    </AuthProvider>
  );
}
