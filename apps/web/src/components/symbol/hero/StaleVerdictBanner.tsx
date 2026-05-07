"use client";

/**
 * StaleVerdictBanner — Phase 7.24/Bug 10 + reanalyse polling.
 *
 * Shown at the top of the research hero when live price has drifted
 * materially from the price the Lead Analyst used when it last ran. At
 * that point the verdict's targets / upside aren't comparable to today's
 * quote (common cause: stock split, large drawdown, material news). The
 * frontend already scrubs the numeric fields; this banner makes the state
 * explicit and lets the user trigger a fresh analysis.
 *
 * State machine (when `reanalysis` + `triggerReanalysis` are provided by
 * the parent):
 *   idle    → "Re-analyze now" button visible
 *   queued  → "Queued · checking every 20s · ETA 4-7 min"
 *   polling → spinner, "Started Ns ago"
 *   ready   → green "Fresh analysis ready" toast (auto-clears)
 *   timeout → "Still running. Refresh page in a few minutes." + manual refresh
 *   blocked → starter quota / pause messaging
 */

import React, { useEffect, useState } from "react";
import { triggerSymbolReanalysis, InsufficientBalanceError } from "@/lib/client";
import { TopUpModal } from "@/components/shared/TopUpModal";
import { refreshWallet } from "@/components/shared/WalletChip";

type ReanalysisState = {
  status: "idle" | "queued" | "polling" | "ready" | "timeout" | "blocked";
  startedAt: number | null;
  runId: string | null;
  error: string | null;
};

export type StaleVerdictBannerProps = {
  symbol: string;
  livePrice: number;
  analysisPrice: number;
  analysisTs?: string | null;
  /** "confirmed_split" when stock_splits has a row since the analysis date.
   *  "large_drift" when the price moved enough to scrub but no split was
   *  found. (Legacy "possible_split" treated like confirmed for back-compat.) */
  reasonHint?: "confirmed_split" | "possible_split" | "large_drift" | string | null;
  /** Plain-English reason text — e.g. "1:2 forward split on 2024-06-10;
   *  targets above reflect pre-split values". Displayed inline. */
  reasonText?: string | null;
  /** When provided, the banner is driven by the parent hook's polling
   *  state machine instead of its own internal status. */
  reanalysis?: ReanalysisState;
  /** When provided, used in place of the direct API call so the parent
   *  hook can capture run_id and start polling. */
  triggerReanalysis?: () => Promise<void>;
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

function formatElapsed(ms: number): string {
  const sec = Math.floor(ms / 1000);
  if (sec < 60) return `${sec}s ago`;
  const min = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${min}m ${rem}s ago`;
}

export function StaleVerdictBanner({
  symbol,
  livePrice,
  analysisPrice,
  analysisTs,
  reasonHint,
  reasonText,
  reanalysis,
  triggerReanalysis,
}: StaleVerdictBannerProps) {
  // Legacy local-state fallback when no parent state machine is wired up.
  const [localStatus, setLocalStatus] = useState<
    "idle" | "submitting" | "queued" | "error"
  >("idle");
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const [topUpDetail, setTopUpDetail] = useState<any | null>(null);

  // Tick every second so "Started Ns ago" updates while polling.
  const [, setTick] = useState(0);
  useEffect(() => {
    if (!reanalysis) return;
    if (reanalysis.status !== "queued" && reanalysis.status !== "polling") return;
    const id = window.setInterval(() => setTick((t) => t + 1), 1000);
    return () => window.clearInterval(id);
  }, [reanalysis?.status]);

  const driftPct =
    analysisPrice > 0 ? ((livePrice - analysisPrice) / analysisPrice) * 100 : null;
  const driftLabel = driftPct == null ? "" : `${driftPct >= 0 ? "+" : ""}${driftPct.toFixed(0)}%`;
  const asOfLabel = humanDate(analysisTs);
  const isSplit = reasonHint === "confirmed_split" || reasonHint === "possible_split";
  const eyebrow = isSplit ? "Stock split detected" : "Research outdated";

  // Effective status — prefer parent state machine when wired in.
  const useHookState = Boolean(reanalysis && triggerReanalysis);
  const hookStatus = reanalysis?.status ?? "idle";

  const onRefresh = async () => {
    // Parent-driven path: delegate to the hook so polling kicks in.
    if (useHookState && triggerReanalysis) {
      try {
        await triggerReanalysis();
      } catch (e: any) {
        if (e instanceof InsufficientBalanceError) {
          setTopUpDetail(e.detail);
          return;
        }
      }
      return;
    }

    // Legacy fallback (no hook state).
    if (localStatus === "submitting" || localStatus === "queued") return;
    setLocalStatus("submitting");
    setErrMsg(null);
    try {
      const resp = await triggerSymbolReanalysis(symbol);
      const respStatus = (resp as any)?.status;
      if (respStatus === "pending" || respStatus === "ready") {
        setLocalStatus("queued");
        refreshWallet();
      } else if (respStatus === "blocked") {
        setLocalStatus("error");
        const reason = (resp as any)?.reason;
        if (reason === "starter_quota") {
          setErrMsg("Daily research limit reached — upgrade to Pro for unlimited refreshes.");
        } else if (reason === "la_paused") {
          setErrMsg("Analysis refreshing daily during beta — check back tomorrow.");
        } else {
          setErrMsg("Could not queue the refresh. Try again in a moment.");
        }
      } else {
        setLocalStatus("error");
        setErrMsg("Could not queue the refresh. Try again in a moment.");
      }
    } catch (e: any) {
      if (e instanceof InsufficientBalanceError) {
        setLocalStatus("idle");
        setTopUpDetail(e.detail);
        return;
      }
      setLocalStatus("error");
      setErrMsg(e?.message || "Refresh request failed.");
    }
  };

  // Compute button label + disabled state per status.
  const elapsedMs =
    reanalysis?.startedAt != null ? Date.now() - reanalysis.startedAt : 0;

  let buttonLabel = "Re-analyze now";
  let buttonDisabled = false;
  let buttonTone: "warn" | "good" | "bad" = "warn";

  if (useHookState) {
    if (hookStatus === "queued") {
      buttonLabel = "Queued…";
      buttonDisabled = true;
    } else if (hookStatus === "polling") {
      buttonLabel = `Running · ${formatElapsed(elapsedMs)}`;
      buttonDisabled = true;
    } else if (hookStatus === "ready") {
      buttonLabel = "Fresh analysis ready ✓";
      buttonDisabled = true;
      buttonTone = "good";
    } else if (hookStatus === "timeout") {
      buttonLabel = "Refresh page";
      buttonTone = "warn";
    } else if (hookStatus === "blocked") {
      buttonLabel = "Retry";
      buttonTone = "bad";
    }
  } else {
    if (localStatus === "submitting") {
      buttonLabel = "Queuing…";
      buttonDisabled = true;
    } else if (localStatus === "queued") {
      buttonLabel = "Refresh queued ✓";
      buttonDisabled = true;
      buttonTone = "good";
    } else if (localStatus === "error") {
      buttonLabel = "Retry";
    }
  }

  // Sub-line showing live state of the running analysis.
  let subLine: string | null = null;
  if (useHookState) {
    if (hookStatus === "queued") {
      subLine = "Re-analysis queued. Checking for fresh results every 20 seconds (typical run: 4-7 minutes).";
    } else if (hookStatus === "polling") {
      subLine = `Re-analysis running. Started ${formatElapsed(elapsedMs)}. The page will refresh automatically when ready.`;
    } else if (hookStatus === "ready") {
      subLine = "Fresh analysis loaded.";
    } else if (hookStatus === "timeout") {
      subLine = "Still running after 10 minutes. Try refreshing the page in a few minutes — the new analysis may have just landed.";
    } else if (hookStatus === "blocked" && reanalysis?.error) {
      subLine = reanalysis.error;
    }
  }

  // Banner color shifts based on terminal states.
  const bannerBg =
    hookStatus === "ready"
      ? "rgba(74, 222, 128, 0.10)"
      : hookStatus === "timeout"
      ? "rgba(248, 113, 113, 0.08)"
      : "rgba(251, 191, 36, 0.08)";
  const bannerBorder =
    hookStatus === "ready"
      ? "rgba(74, 222, 128, 0.40)"
      : hookStatus === "timeout"
      ? "rgba(248, 113, 113, 0.40)"
      : "rgba(251, 191, 36, 0.35)";

  const buttonColors: Record<"warn" | "good" | "bad", { bg: string; fg: string; border: string }> = {
    warn: {
      bg: "rgba(251, 191, 36, 0.15)",
      fg: "var(--tone-warn, #fbbf24)",
      border: "rgba(251, 191, 36, 0.5)",
    },
    good: {
      bg: "rgba(74, 222, 128, 0.14)",
      fg: "var(--tone-good, #4ade80)",
      border: "rgba(74, 222, 128, 0.5)",
    },
    bad: {
      bg: "rgba(248, 113, 113, 0.14)",
      fg: "var(--tone-bad, #f87171)",
      border: "rgba(248, 113, 113, 0.5)",
    },
  };
  const btnC = buttonColors[buttonTone];

  // For "timeout" the click handler should reload the page to pick up
  // whatever analysis row may have landed since polling stopped.
  const onButtonClick = () => {
    if (hookStatus === "timeout") {
      if (typeof window !== "undefined") window.location.reload();
      return;
    }
    onRefresh();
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
        background: bannerBg,
        border: `1px solid ${bannerBorder}`,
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
        {subLine && (
          <div
            style={{
              marginTop: 4,
              fontSize: "0.72rem",
              color: "var(--text-muted, rgba(255,255,255,0.65))",
              lineHeight: 1.4,
            }}
          >
            {subLine}
          </div>
        )}
      </div>
      <button
        onClick={onButtonClick}
        disabled={buttonDisabled}
        style={{
          padding: "7px 14px",
          fontSize: "0.76rem",
          fontWeight: 600,
          borderRadius: 6,
          border: `1px solid ${btnC.border}`,
          background: btnC.bg,
          color: btnC.fg,
          cursor: buttonDisabled ? "default" : "pointer",
          whiteSpace: "nowrap",
        }}
      >
        {buttonLabel}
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
