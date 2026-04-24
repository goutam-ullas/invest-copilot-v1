"use client";

/**
 * WalletChip — compact balance indicator in the top bar.
 *
 * Shows the user's current spendable USD balance plus any Pro free-run
 * entitlements. Clicking the chip navigates to /wallet/topup.
 *
 * Polling is intentionally conservative (60s) — balance changes are user-
 * initiated (top-up, analysis trigger) and we refresh immediately on those
 * events via the `dawo:wallet:refresh` window event.
 */

import { useEffect, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { getWalletBalance, WalletSnapshot } from "@/lib/client";

const WALLET_REFRESH_EVENT = "dawo:wallet:refresh";
const POLL_INTERVAL_MS = 60_000;

/** Dispatch this anywhere in the app to force an immediate balance refetch. */
export function refreshWallet() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(WALLET_REFRESH_EVENT));
  }
}

function formatUsd(cents: number): string {
  if (cents % 100 === 0) return `$${Math.floor(cents / 100)}`;
  return `$${(cents / 100).toFixed(2)}`;
}

export function WalletChip() {
  const router = useRouter();
  const [wallet, setWallet] = useState<WalletSnapshot | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const snap = await getWalletBalance();
      if (snap) setWallet(snap);
    } catch {
      // Non-fatal — leave chip in last-known state.
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    const interval = setInterval(load, POLL_INTERVAL_MS);
    const handler = () => load();
    if (typeof window !== "undefined") {
      window.addEventListener(WALLET_REFRESH_EVENT, handler);
    }
    return () => {
      clearInterval(interval);
      if (typeof window !== "undefined") {
        window.removeEventListener(WALLET_REFRESH_EVENT, handler);
      }
    };
  }, [load]);

  if (loading || !wallet) {
    return null; // render nothing until first fetch resolves
  }

  const balance = wallet.balance_cents || 0;
  const freeRuns = wallet.monthly_free_runs || 0;
  const perAnalysis = wallet.analysis_cost_cents || 500;
  const low = balance < perAnalysis && freeRuns === 0;

  // Label:
  //   Pro w/ free runs: "$25 · 7 free"
  //   All others:      "$25"
  const primary = formatUsd(balance);
  const suffix = freeRuns > 0 ? ` · ${freeRuns} free` : "";

  return (
    <button
      className={`walletChip${low ? " walletChipLow" : ""}`}
      onClick={() => router.push("/wallet/topup")}
      title={
        freeRuns > 0
          ? `$${(balance / 100).toFixed(2)} wallet + ${freeRuns} included analyses this month. Click to top up.`
          : `$${(balance / 100).toFixed(2)} wallet. Click to top up.`
      }
    >
      <span className="walletChipAmount">{primary}{suffix}</span>
      <span className="walletChipArrow" aria-hidden>+</span>
    </button>
  );
}
