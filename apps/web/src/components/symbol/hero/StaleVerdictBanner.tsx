"use client";

/**
 * StaleVerdictBanner — Phase 7.24/Bug 10
 *
 * Shown at the top of the research hero when live price has drifted
 * materially from the price the Lead Analyst used when it last ran. At
 * that point the verdict's targets / upside aren't comparable to today's
 * quote (common cause: stock split, large drawdown, material news). The
 * frontend already scrubs the numeric fields; this banner makes the state
 * explicit and lets the user trigger a fresh analysis.
 *
 * Not a hard block — the user can still read the thesis, risks, etc. —
 * but the price-anchored parts of the card are hidden until re-analysis.
 */

import React, { useState } from "react";
import { triggerSymbolReanalysis, InsufficientBalanceError } from "@/lib/client";
import { TopUpModal } from "@/components/shared/TopUpModal";
import { refreshWallet } from "@/components/shared/WalletChip";

export type StaleVerdictBannerProps = {
  symbol: string;
  livePrice: number;
  analysisPrice: number;
  analysisTs?: string | null;
  /** Phase 7.30 — "possible_split" when price ratio matches an integer
   *  forward/reverse split. Banner wording becomes split-specific ("Looks
   *  like a split: targets above reflect pre-split prices.") so users
   *  aren't told an 8:1 split is a "~88% drawdown". */
  reasonHint?: "possible_split" | "large_drift" | string | null;
  /** Phase 7.30 — plain-English reason text from the scrub decision
   *  (e.g. "possible 8:1 forward split; targets above may reflect pre-split
   *  values"). When provided, displayed below the primary line. */
  reasonText?: string | null;
};

function humanDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return null;
    return d.toISOString().slice(0, 10);
  } catch {
    return null;
  }
}

export function StaleVerdictBanner({
  symbol,
  livePrice,
  analysisPrice,
  analysisTs,
  reasonHint,
  reasonText,
}: StaleVerdictBannerProps) {
  const [status, setStatus] = useState<"idle" | "submitting" | "queued" | "error">("idle");
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [topUpDetail, setTopUpDetail] = useState<any | null>(null);

  const driftPct =
    analysisPrice > 0 ? ((livePrice - analysisPrice) / analysisPrice) * 100 : null;
  const driftLabel = driftPct == null ? "" : `${driftPct >= 0 ? "+" : ""}${driftPct.toFixed(0)}%`;
  const asOfLabel = humanDate(analysisTs);
  const isSplit = reasonHint === "possible_split";
  // Phase 7.36 — softer wording: "Research outdated" vs "Verdict outdated".
  // Verdict implies finality / judgment; research view is appropriately
  // tentative when the data the analysis was built on has shifted.
  const eyebrow = isSplit ? "Price split detected" : "Research outdated";

  const onRefresh = async () => {
    if (status === "submitting" || status === "queued") return;
    setStatus("submitting");
    setErrMsg(null);
    try {
      const resp = await triggerSymbolReanalysis(symbol);
      const respStatus = (resp as any)?.status;
      if (respStatus === "pending" || respStatus === "ready") {
        // "ready" = cache hit (already fresh, nothing to do); "pending" =
        // job enqueued. Both are user-success states for "Re-analyze now".
        setStatus("queued");
        refreshWallet(); // balance may have changed (Pro covered re-runs); refresh chip
      } else if (respStatus === "blocked") {
        setStatus("error");
        const reason = (resp as any)?.reason;
        if (reason === "starter_quota") {
          setErrMsg("Daily research limit reached — upgrade to Pro for unlimited refreshes.");
        } else if (reason === "la_paused") {
          setErrMsg("Analysis refreshing daily during beta — check back tomorrow.");
        } else {
          setErrMsg("Could not queue the refresh. Try again in a moment.");
        }
      } else {
        setStatus("error");
        setErrMsg("Could not queue the refresh. Try again in a moment.");
      }
    } catch (e: any) {
      if (e instanceof InsufficientBalanceError) {
        setStatus("idle");
        setTopUpDetail(e.detail);
        return;
      }
      setStatus("error");
      setErrMsg(e?.message || "Refresh request failed.");
    }
  };

  return (
    <>
    <TopUpModal
      open={!!topUpDetail}
      detail={topUpDetail}
      onClose={() => setTopUpDetail(null)}
    />
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 12,
        padding: "10px 14px",
        background: "rgba(251, 191, 36, 0.08)",
        border: "1px solid rgba(251, 191, 36, 0.35)",
        borderRadius: 8,
        flexWrap: "wrap",
      }}
    >
      <div style={{ flex: 1, minWidth: 0 }}>
        <div
          style={{
            fontSize: "0.62rem",
            textTransform: "uppercase",
            letterSpacing: "0.08em",
            color: "var(--tone-warn, #fbbf24)",
            fontWeight: 700,
            marginBottom: 2,
          }}
        >
          {eyebrow}
        </div>
        <div style={{ fontSize: "0.8rem", color: "var(--text)", lineHeight: 1.5 }}>
          {isSplit ? (
            <>
              The last analysis ran at{" "}
              <strong>${analysisPrice.toFixed(2)}</strong>
              {asOfLabel ? ` (${asOfLabel})` : ""} and {symbol} now trades at{" "}
              <strong>${livePrice.toFixed(2)}</strong>
              {reasonText ? ` — ${reasonText.split(";")[0]}` : ""}. Targets are
              hidden until a fresh run uses post-split prices.
            </>
          ) : (
            <>
              The last analysis ran when {symbol} was at{" "}
              <strong>${analysisPrice.toFixed(2)}</strong>
              {asOfLabel ? ` (${asOfLabel})` : ""}. Price has moved{" "}
              <strong>{driftLabel}</strong> since — targets and upside are hidden until
              a fresh run catches up.
            </>
          )}
        </div>
      </div>
      <button
        onClick={onRefresh}
        disabled={status === "submitting" || status === "queued"}
        style={{
          padding: "7px 14px",
          fontSize: "0.76rem",
          fontWeight: 600,
          borderRadius: 6,
          border: "1px solid rgba(251, 191, 36, 0.5)",
          background:
            status === "queued"
              ? "rgba(74, 222, 128, 0.14)"
              : "rgba(251, 191, 36, 0.15)",
          color:
            status === "queued"
              ? "var(--tone-good, #4ade80)"
              : "var(--tone-warn, #fbbf24)",
          cursor:
            status === "submitting" || status === "queued" ? "default" : "pointer",
          whiteSpace: "nowrap",
        }}
      >
        {status === "submitting" && "Queuing…"}
        {status === "queued" && "Refresh queued ✓"}
        {status === "idle" && "Re-analyze now"}
        {status === "error" && "Retry"}
      </button>
      {errMsg && (
        <div
          style={{
            width: "100%",
            fontSize: "0.7rem",
            color: "var(--tone-bad, #f87171)",
          }}
        >
          {errMsg}
        </div>
      )}
    </div>
    </>
  );
}
