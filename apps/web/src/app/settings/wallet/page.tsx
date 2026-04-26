"use client";

/**
 * /settings/wallet — wallet balance + ledger history.
 *
 * Shows the user's current spendable balance, Pro free-run allotment, and
 * a chronological ledger of every top-up, debit, and refill. Used for
 * audit ("where did my $10 go?") and Pro subscribers verifying that
 * their monthly free runs arrived.
 */

import "@/app/app.css";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  getWalletBalance,
  getWalletHistory,
  WalletSnapshot,
  WalletLedgerEntry,
} from "@/lib/client";

function fmtUsd(cents: number): string {
  if (cents === 0) return "$0";
  const sign = cents < 0 ? "−" : "";
  const abs = Math.abs(cents);
  if (abs % 100 === 0) return `${sign}$${Math.floor(abs / 100)}`;
  return `${sign}$${(abs / 100).toFixed(2)}`;
}

function fmtReason(reason: string): string {
  switch (reason) {
    case "topup": return "Top-up";
    case "debit_analysis": return "Analysis run";
    case "debit_analysis_free": return "Analysis (included)";
    case "refund_error": return "Refund";
    case "refund_policy": return "Refund (policy)";
    case "refill_monthly": return "Monthly refill";
    case "refill_monthly_noop": return "Monthly refill (no change)";
    case "admin_adjustment": return "Adjustment";
    default: return reason;
  }
}

function fmtDate(iso: string): string {
  try {
    const d = new Date(iso);
    if (!Number.isFinite(d.getTime())) return iso;
    return d.toLocaleDateString(undefined, {
      year: "numeric", month: "short", day: "numeric",
      hour: "2-digit", minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export default function WalletSettingsPage() {
  const router = useRouter();
  const [wallet, setWallet] = useState<WalletSnapshot | null>(null);
  const [entries, setEntries] = useState<WalletLedgerEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const [w, h] = await Promise.all([getWalletBalance(), getWalletHistory(100)]);
        setWallet(w);
        setEntries(h?.entries || []);
      } catch (e: any) {
        setError(e?.message || "Failed to load wallet");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  return (
    <main style={{ maxWidth: 760, margin: "48px auto", padding: "0 20px" }}>
      <div style={{ marginBottom: 24 }}>
        {/* Phase 7.50 — back to wherever the user came from. Users can
            land on /settings/wallet from /settings, from the wallet
            chip in the top bar (anywhere in the app), or from a deep
            link, so a hardcoded "← Settings" was wrong outside the
            settings flow. */}
        <button
          onClick={() => router.back()}
          style={{
            color: "var(--muted)", fontSize: 13, background: "transparent",
            border: "none", padding: 0, cursor: "pointer",
          }}
        >
          ← Back
        </button>
      </div>

      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", marginBottom: 24, gap: 12, flexWrap: "wrap" }}>
        <div>
          <h1 style={{ fontSize: "1.9rem", marginBottom: 4 }}>Wallet</h1>
          <p style={{ color: "var(--muted)", fontSize: 14 }}>Pay-per-use analysis balance & history</p>
        </div>
        <Link
          href="/wallet/topup"
          style={{
            padding: "8px 16px",
            background: "var(--accent)",
            color: "#fff",
            borderRadius: 8,
            textDecoration: "none",
            fontSize: 14,
            fontWeight: 600,
          }}
        >
          Top up →
        </Link>
      </div>

      {/* Summary cards */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 12, marginBottom: 32 }}>
        <div style={{ border: "1px solid rgba(var(--overlay-rgb), 0.1)", borderRadius: 12, padding: 16 }}>
          <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 4 }}>Spendable balance</div>
          <div style={{ fontSize: "1.6rem", fontWeight: 600 }}>{fmtUsd(wallet?.balance_cents ?? 0)}</div>
        </div>
        <div style={{ border: "1px solid rgba(var(--overlay-rgb), 0.1)", borderRadius: 12, padding: 16 }}>
          <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 4 }}>Included this month</div>
          <div style={{ fontSize: "1.6rem", fontWeight: 600 }}>{wallet?.monthly_free_runs ?? 0}</div>
          <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2 }}>free analyses</div>
        </div>
        <div style={{ border: "1px solid rgba(var(--overlay-rgb), 0.1)", borderRadius: 12, padding: 16 }}>
          <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 4 }}>Lifetime spent</div>
          <div style={{ fontSize: "1.6rem", fontWeight: 600 }}>{fmtUsd(wallet?.lifetime_spent_cents ?? 0)}</div>
        </div>
        <div style={{ border: "1px solid rgba(var(--overlay-rgb), 0.1)", borderRadius: 12, padding: 16 }}>
          <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 4 }}>Lifetime topped up</div>
          <div style={{ fontSize: "1.6rem", fontWeight: 600 }}>{fmtUsd(wallet?.lifetime_topped_up_cents ?? 0)}</div>
        </div>
      </div>

      <h2 style={{ fontSize: "1.1rem", marginBottom: 12 }}>History</h2>

      {error && (
        <div style={{ color: "#d14c3d", padding: "10px 14px", background: "rgba(220, 80, 60, 0.08)", borderRadius: 6, marginBottom: 12 }}>
          {error}
        </div>
      )}

      {loading ? (
        <div style={{ color: "var(--muted)", padding: 20 }}>Loading…</div>
      ) : entries.length === 0 ? (
        <div style={{ color: "var(--muted)", padding: 20, textAlign: "center", border: "1px dashed rgba(var(--overlay-rgb), 0.15)", borderRadius: 10 }}>
          No activity yet. Top up to run your first analysis.
        </div>
      ) : (
        <div style={{ border: "1px solid rgba(var(--overlay-rgb), 0.08)", borderRadius: 10, overflow: "hidden" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr style={{ background: "rgba(var(--overlay-rgb), 0.03)", color: "var(--muted)" }}>
                <th style={{ textAlign: "left", padding: "10px 14px", fontWeight: 500, fontSize: 11, textTransform: "uppercase", letterSpacing: 0.5 }}>Date</th>
                <th style={{ textAlign: "left", padding: "10px 14px", fontWeight: 500, fontSize: 11, textTransform: "uppercase", letterSpacing: 0.5 }}>Activity</th>
                <th style={{ textAlign: "right", padding: "10px 14px", fontWeight: 500, fontSize: 11, textTransform: "uppercase", letterSpacing: 0.5 }}>Amount</th>
                <th style={{ textAlign: "right", padding: "10px 14px", fontWeight: 500, fontSize: 11, textTransform: "uppercase", letterSpacing: 0.5 }}>Balance</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((e) => {
                const isDebit = e.delta_cents < 0;
                const freeRunDelta = e.free_runs_delta;
                let amountLabel: string;
                if (e.delta_cents === 0 && freeRunDelta !== 0) {
                  amountLabel = freeRunDelta > 0 ? `+${freeRunDelta} free` : `${freeRunDelta} free`;
                } else {
                  amountLabel = fmtUsd(e.delta_cents);
                }
                const symbol = (e.metadata as any)?.symbol;
                const activityLabel = symbol ? `${fmtReason(e.reason)} — ${symbol}` : fmtReason(e.reason);
                return (
                  <tr key={e.id} style={{ borderTop: "1px solid rgba(var(--overlay-rgb), 0.06)" }}>
                    <td style={{ padding: "10px 14px", color: "var(--muted)", whiteSpace: "nowrap" }}>{fmtDate(e.ts)}</td>
                    <td style={{ padding: "10px 14px" }}>{activityLabel}</td>
                    <td style={{
                      padding: "10px 14px", textAlign: "right",
                      color: isDebit ? "#d14c3d" : (e.delta_cents > 0 ? "#2e8a5f" : "var(--text)"),
                      fontVariantNumeric: "tabular-nums",
                      fontWeight: 500,
                    }}>
                      {amountLabel}
                    </td>
                    <td style={{ padding: "10px 14px", textAlign: "right", color: "var(--muted)", fontVariantNumeric: "tabular-nums" }}>
                      {fmtUsd(e.balance_cents_after)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <p style={{ fontSize: 12, color: "var(--muted)", marginTop: 24, lineHeight: 1.6 }}>
        Each on-demand analysis costs {fmtUsd(wallet?.analysis_cost_cents ?? 500)}. Pro subscribers
        get {wallet?.monthly_free_runs != null ? "a monthly allotment of" : "a monthly allotment of"} included analyses that
        don't touch your wallet balance. Wallet top-ups never expire.
      </p>
    </main>
  );
}
