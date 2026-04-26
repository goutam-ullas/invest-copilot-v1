"use client";

/**
 * /wallet/topup — custom-amount wallet top-up via Stripe Checkout.
 *
 * User picks any USD amount ≥ $5 (and ≤ $500 per transaction). On submit,
 * we hit POST /wallet/topup which returns a Stripe Checkout URL; browser
 * redirects there. After payment, Stripe redirects back to /wallet/topup?success=1
 * and the webhook credits the wallet asynchronously.
 *
 * "Quick-pick" chips are pure convenience — they just prefill the input.
 * There are no fixed credit packs (the user directive: arbitrary $ amounts).
 */

import "@/app/app.css";
import { useEffect, useState, Suspense } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import Link from "next/link";
import {
  getWalletBalance,
  getWalletConfig,
  createWalletTopup,
  WalletSnapshot,
  WalletConfig,
} from "@/lib/client";
import { refreshWallet } from "@/components/shared/WalletChip";

const QUICK_PICKS = [10, 25, 50, 100];

function fmtUsd(cents: number): string {
  if (cents % 100 === 0) return `$${Math.floor(cents / 100)}`;
  return `$${(cents / 100).toFixed(2)}`;
}

/**
 * Wrap the inner component in <Suspense> because Next.js 15 requires
 * useSearchParams() to live under a suspense boundary for static prerender
 * to succeed. Without this, `vercel build` fails with:
 *   "useSearchParams() should be wrapped in a suspense boundary at page /wallet/topup"
 */
export default function WalletTopupPage() {
  return (
    <Suspense fallback={<div style={{ padding: 48, color: "var(--muted)" }}>Loading…</div>}>
      <WalletTopupInner />
    </Suspense>
  );
}

function WalletTopupInner() {
  const searchParams = useSearchParams();
  const router = useRouter();

  const [wallet, setWallet] = useState<WalletSnapshot | null>(null);
  const [config, setConfig] = useState<WalletConfig | null>(null);
  const [amountUsd, setAmountUsd] = useState<string>("25");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const justSucceeded = searchParams.get("success") === "1";

  useEffect(() => {
    (async () => {
      try {
        const [w, c] = await Promise.all([getWalletBalance(), getWalletConfig()]);
        setWallet(w);
        setConfig(c);
      } catch (e: any) {
        setError(e?.message || "Failed to load wallet");
      }
    })();
    if (justSucceeded) {
      // Webhook may not have landed yet — nudge refresh.
      refreshWallet();
    }
  }, [justSucceeded]);

  const minUsd = (config?.min_topup_cents ?? 500) / 100;
  const maxUsd = (config?.max_topup_cents ?? 50000) / 100;
  const perAnalysisUsd = (config?.analysis_cost_cents ?? 500) / 100;

  const amountFloat = Number.parseFloat(amountUsd || "0");
  const amountCents = Math.round((Number.isFinite(amountFloat) ? amountFloat : 0) * 100);
  const amountValid =
    Number.isFinite(amountFloat) && amountCents >= (config?.min_topup_cents ?? 500) && amountCents <= (config?.max_topup_cents ?? 50000);
  const analysesFromAmount = amountCents >= (config?.analysis_cost_cents ?? 500)
    ? Math.floor(amountCents / (config?.analysis_cost_cents ?? 500))
    : 0;

  const handleSubmit = async () => {
    if (!amountValid) {
      setError(`Enter an amount between $${minUsd.toFixed(0)} and $${maxUsd.toFixed(0)}.`);
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const origin = typeof window !== "undefined" ? window.location.origin : "";
      const successUrl = `${origin}/wallet/topup?success=1`;
      const cancelUrl = `${origin}/wallet/topup?cancel=1`;
      const resp = await createWalletTopup(amountCents, successUrl, cancelUrl);
      if (resp?.url) {
        window.location.href = resp.url;
      } else {
        setError("Stripe did not return a checkout URL. Please retry.");
        setSubmitting(false);
      }
    } catch (e: any) {
      setError(e?.message || "Failed to start checkout");
      setSubmitting(false);
    }
  };

  return (
    <main style={{ maxWidth: 560, margin: "48px auto", padding: "0 20px" }}>
      <div style={{ marginBottom: 24 }}>
        {/* Phase 7.50 — back to wherever the user came from (analysis,
            portfolio, settings, etc.), not hardcoded /dashboard. */}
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

      <h1 style={{ fontSize: "1.9rem", marginBottom: 8 }}>Top up your wallet</h1>
      <p style={{ color: "var(--muted)", fontSize: 14, marginBottom: 24 }}>
        Each on-demand analysis costs {fmtUsd(config?.analysis_cost_cents ?? 500)}. Wallet balance never expires.
      </p>

      {/* Current balance card */}
      <div
        style={{
          border: "1px solid rgba(var(--overlay-rgb), 0.1)",
          borderRadius: 12,
          padding: 16,
          marginBottom: 24,
          background: "rgba(var(--overlay-rgb), 0.03)",
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div>
            <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 4 }}>Current balance</div>
            <div style={{ fontSize: "1.5rem", fontWeight: 600 }}>
              {fmtUsd(wallet?.balance_cents ?? 0)}
            </div>
          </div>
          {(wallet?.monthly_free_runs ?? 0) > 0 && (
            <div style={{ textAlign: "right" }}>
              <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 4 }}>Included this month</div>
              <div style={{ fontSize: "1.1rem", fontWeight: 500 }}>{wallet?.monthly_free_runs} analyses</div>
            </div>
          )}
        </div>
      </div>

      {justSucceeded && (
        <div
          style={{
            border: "1px solid rgba(60, 180, 120, 0.35)",
            background: "rgba(60, 180, 120, 0.08)",
            color: "#2e8a5f",
            padding: "12px 14px",
            borderRadius: 10,
            marginBottom: 20,
            fontSize: 14,
          }}
        >
          Thanks! Your top-up has been received. Your balance will update within a few seconds.
        </div>
      )}

      {/* Amount input */}
      <label style={{ display: "block", marginBottom: 8, fontSize: 13, color: "var(--muted)" }}>
        Amount (USD)
      </label>
      <div style={{ position: "relative", marginBottom: 12 }}>
        <span style={{ position: "absolute", left: 14, top: 14, fontSize: 18, color: "var(--muted)" }}>$</span>
        <input
          type="number"
          min={minUsd}
          max={maxUsd}
          step="1"
          value={amountUsd}
          onChange={(e) => setAmountUsd(e.target.value)}
          style={{
            width: "100%",
            padding: "12px 14px 12px 32px",
            fontSize: 18,
            borderRadius: 10,
            border: "1px solid rgba(var(--overlay-rgb), 0.15)",
            background: "transparent",
            color: "var(--text)",
            boxSizing: "border-box",
          }}
          placeholder="25"
        />
      </div>
      <div style={{ fontSize: 12, color: "var(--muted)", marginBottom: 16 }}>
        ${minUsd.toFixed(0)} minimum · ${maxUsd.toFixed(0)} max per transaction
      </div>

      {/* Quick picks */}
      <div style={{ display: "flex", gap: 8, marginBottom: 20, flexWrap: "wrap" }}>
        {QUICK_PICKS.map((amt) => (
          <button
            key={amt}
            type="button"
            onClick={() => setAmountUsd(String(amt))}
            style={{
              padding: "6px 14px",
              borderRadius: 999,
              border: `1px solid ${amountUsd === String(amt) ? "var(--accent)" : "rgba(var(--overlay-rgb), 0.15)"}`,
              background: amountUsd === String(amt) ? "rgba(var(--accent-rgb), 0.1)" : "transparent",
              color: "var(--text)",
              fontSize: 13,
              fontWeight: 500,
              cursor: "pointer",
            }}
          >
            ${amt}
          </button>
        ))}
      </div>

      {/* Value summary */}
      {analysesFromAmount > 0 && amountValid && (
        <div
          style={{
            fontSize: 14,
            color: "var(--text)",
            marginBottom: 16,
            padding: "10px 14px",
            borderRadius: 8,
            background: "rgba(var(--overlay-rgb), 0.04)",
          }}
        >
          <strong>${amountFloat.toFixed(2)}</strong> gets you{" "}
          <strong>{analysesFromAmount} {analysesFromAmount === 1 ? "analysis" : "analyses"}</strong>{" "}
          <span style={{ color: "var(--muted)" }}>(${perAnalysisUsd.toFixed(0)} each)</span>
        </div>
      )}

      {error && (
        <div
          style={{
            color: "#d14c3d",
            background: "rgba(220, 80, 60, 0.08)",
            padding: "10px 14px",
            borderRadius: 8,
            marginBottom: 16,
            fontSize: 14,
          }}
        >
          {error}
        </div>
      )}

      <button
        onClick={handleSubmit}
        disabled={!amountValid || submitting}
        style={{
          width: "100%",
          padding: "12px 20px",
          fontSize: 15,
          fontWeight: 600,
          background: amountValid && !submitting ? "var(--accent)" : "rgba(var(--overlay-rgb), 0.1)",
          color: amountValid && !submitting ? "#fff" : "var(--muted)",
          border: "none",
          borderRadius: 10,
          cursor: amountValid && !submitting ? "pointer" : "not-allowed",
          transition: "opacity 0.15s",
        }}
      >
        {submitting ? "Redirecting to checkout…" : `Continue to Stripe Checkout — $${amountFloat.toFixed(2)}`}
      </button>

      <p style={{ fontSize: 12, color: "var(--muted)", marginTop: 24, lineHeight: 1.5 }}>
        Payments processed by Stripe. Your card details never touch our servers.
        Wallet balance never expires.{" "}
        <Link href="/settings/wallet" style={{ color: "var(--accent-text)" }}>
          View wallet history →
        </Link>
      </p>
    </main>
  );
}
