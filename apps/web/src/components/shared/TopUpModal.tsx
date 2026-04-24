"use client";

/**
 * TopUpModal — shown when a wallet-metered action throws InsufficientBalanceError.
 *
 * Shows the shortfall, suggests a top-up amount, offers quick-picks, and
 * routes to Stripe Checkout. Minimal — delegates heavy UX to /wallet/topup.
 *
 * Typical usage:
 *   try {
 *     await triggerSymbolReanalysis(symbol);
 *   } catch (e) {
 *     if (e instanceof InsufficientBalanceError) {
 *       setTopUpDetail(e.detail);
 *     } else { throw e; }
 *   }
 *   ...
 *   <TopUpModal open={!!topUpDetail} detail={topUpDetail} onClose={() => setTopUpDetail(null)} />
 */

import { useState } from "react";
import { createWalletTopup } from "@/lib/client";

type TopUpDetail = {
  required_cents?: number;
  balance_cents?: number;
  free_runs_remaining?: number;
  message?: string;
};

type Props = {
  open: boolean;
  detail: TopUpDetail | null;
  onClose: () => void;
  /** Optional amount pre-fill (in USD). Defaults to recommended suggestion. */
  defaultAmountUsd?: number;
};

const QUICK_PICKS = [10, 25, 50, 100];

function fmtUsd(cents: number): string {
  if (cents % 100 === 0) return `$${Math.floor(cents / 100)}`;
  return `$${(cents / 100).toFixed(2)}`;
}

export function TopUpModal({ open, detail, onClose, defaultAmountUsd }: Props) {
  const required = detail?.required_cents ?? 500;
  const balance = detail?.balance_cents ?? 0;
  const shortfallCents = Math.max(0, required - balance);

  // Default suggestion: $25 (covers 5 analyses). Bumps up if shortfall is bigger.
  const suggested = Math.max(defaultAmountUsd ?? 25, Math.ceil(shortfallCents / 100));

  const [amountUsd, setAmountUsd] = useState<string>(String(suggested));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const amountFloat = Number.parseFloat(amountUsd || "0");
  const amountCents = Math.round((Number.isFinite(amountFloat) ? amountFloat : 0) * 100);
  const valid = Number.isFinite(amountFloat) && amountCents >= 500;

  const handleSubmit = async () => {
    if (!valid) {
      setError("Enter an amount of at least $5.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const origin = typeof window !== "undefined" ? window.location.origin : "";
      const successUrl = `${origin}${window.location.pathname}?topup=1`;
      const cancelUrl = `${origin}${window.location.pathname}`;
      const resp = await createWalletTopup(amountCents, successUrl, cancelUrl);
      if (resp?.url) {
        window.location.href = resp.url;
      } else {
        setError("Could not start checkout. Please retry.");
        setSubmitting(false);
      }
    } catch (e: any) {
      setError(e?.message || "Failed to start checkout");
      setSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      onClick={onClose}
      style={{
        position: "fixed", inset: 0, zIndex: 9999,
        background: "rgba(0,0,0,0.5)", display: "flex", alignItems: "center", justifyContent: "center",
        padding: 16,
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          background: "var(--bg)", color: "var(--text)",
          width: "100%", maxWidth: 440,
          borderRadius: 14, padding: "24px 24px 20px",
          border: "1px solid rgba(var(--overlay-rgb), 0.12)",
          boxShadow: "0 12px 48px rgba(0,0,0,0.25)",
        }}
      >
        <h2 style={{ fontSize: "1.2rem", fontWeight: 600, marginBottom: 8 }}>Top up to continue</h2>
        <p style={{ fontSize: 14, color: "var(--muted)", marginBottom: 16, lineHeight: 1.5 }}>
          This analysis costs <strong>{fmtUsd(required)}</strong>.{" "}
          Your balance is <strong>{fmtUsd(balance)}</strong>.
          {shortfallCents > 0 && (
            <>
              {" "}You need at least <strong>{fmtUsd(shortfallCents)}</strong> more.
            </>
          )}
        </p>

        <label style={{ display: "block", fontSize: 12, color: "var(--muted)", marginBottom: 6 }}>
          Add to wallet (USD)
        </label>
        <div style={{ position: "relative", marginBottom: 10 }}>
          <span style={{ position: "absolute", left: 12, top: 11, fontSize: 15, color: "var(--muted)" }}>$</span>
          <input
            type="number"
            min={5}
            max={500}
            step="1"
            value={amountUsd}
            onChange={(e) => setAmountUsd(e.target.value)}
            style={{
              width: "100%",
              padding: "10px 12px 10px 26px",
              fontSize: 15,
              borderRadius: 8,
              border: "1px solid rgba(var(--overlay-rgb), 0.15)",
              background: "transparent",
              color: "var(--text)",
              boxSizing: "border-box",
            }}
          />
        </div>

        <div style={{ display: "flex", gap: 6, marginBottom: 16, flexWrap: "wrap" }}>
          {QUICK_PICKS.map((amt) => (
            <button
              key={amt}
              type="button"
              onClick={() => setAmountUsd(String(amt))}
              style={{
                padding: "4px 10px",
                borderRadius: 999,
                border: `1px solid ${amountUsd === String(amt) ? "var(--accent)" : "rgba(var(--overlay-rgb), 0.15)"}`,
                background: amountUsd === String(amt) ? "rgba(var(--accent-rgb), 0.1)" : "transparent",
                color: "var(--text)",
                fontSize: 12,
                cursor: "pointer",
              }}
            >
              ${amt}
            </button>
          ))}
        </div>

        {error && (
          <div style={{
            color: "#d14c3d", background: "rgba(220, 80, 60, 0.08)",
            padding: "8px 12px", borderRadius: 6, fontSize: 13, marginBottom: 12,
          }}>
            {error}
          </div>
        )}

        <div style={{ display: "flex", gap: 10 }}>
          <button
            onClick={onClose}
            disabled={submitting}
            style={{
              flex: 1,
              padding: "10px 16px", fontSize: 14,
              background: "transparent", color: "var(--text)",
              border: "1px solid rgba(var(--overlay-rgb), 0.15)",
              borderRadius: 8, cursor: submitting ? "not-allowed" : "pointer",
            }}
          >
            Cancel
          </button>
          <button
            onClick={handleSubmit}
            disabled={!valid || submitting}
            style={{
              flex: 2,
              padding: "10px 16px", fontSize: 14, fontWeight: 600,
              background: valid && !submitting ? "var(--accent)" : "rgba(var(--overlay-rgb), 0.1)",
              color: valid && !submitting ? "#fff" : "var(--muted)",
              border: "none", borderRadius: 8,
              cursor: valid && !submitting ? "pointer" : "not-allowed",
            }}
          >
            {submitting ? "Redirecting…" : `Pay $${amountFloat.toFixed(2)} →`}
          </button>
        </div>
      </div>
    </div>
  );
}
