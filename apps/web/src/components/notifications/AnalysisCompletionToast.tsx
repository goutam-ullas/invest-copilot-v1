"use client";

/**
 * AnalysisCompletionToast — Phase C.1 of the deep-research UX rework
 * (2026-05-20).
 *
 * Floating toast that appears in the bottom-right corner when a
 * background Lead Analyst run finishes for the authenticated user.
 * Driven by AnalysisRunsProvider's `pendingCompletionToast`. Clicking
 * the body opens the symbol; the × dismisses. Auto-dismisses after 8s
 * if the user doesn't interact.
 *
 * The text is intentionally information-only ("Your AAPL analysis is
 * ready") with no view-specific framing in the toast body — that keeps
 * notifications regulatory-safe (we're surfacing data, not a buy/sell
 * call).
 */

import { useEffect } from "react";
import { useAnalysisRuns } from "@/providers/AnalysisRunsProvider";
import { useRedesign } from "@/lib/useRedesign";

const AUTO_DISMISS_MS = 8_000;

export function AnalysisCompletionToast() {
  const { pendingCompletionToast, ackCompletionToast, markRead } = useAnalysisRuns();
  const rd = useRedesign();

  useEffect(() => {
    if (!pendingCompletionToast) return;
    const id = window.setTimeout(() => {
      ackCompletionToast();
    }, AUTO_DISMISS_MS);
    return () => window.clearTimeout(id);
  }, [pendingCompletionToast, ackCompletionToast]);

  if (!pendingCompletionToast) return null;

  const onView = () => {
    if (pendingCompletionToast.id) {
      markRead(pendingCompletionToast.id).catch(() => {});
    }
    const sym = pendingCompletionToast.symbol;
    if (typeof window !== "undefined") {
      if (sym) {
        // Land in the decision: open the Brief AND surface the capture
        // (Revisit) via the same defer pattern as FindingCard / the bell, so a
        // freshly-finished analysis lets the user act, not just read. The
        // YourConvictions listener (YourConvictions.tsx:182) catches the event
        // after the Brief mounts.
        window.location.hash = `symbol/${sym}`;
        window.setTimeout(() => {
          window.dispatchEvent(
            new CustomEvent("dawo-conviction-focus", { detail: { symbol: sym } }),
          );
        }, 350);
      } else {
        // No symbol → never a dead click; route to the Updates surface.
        window.location.hash = "updates";
      }
    }
    ackCompletionToast();
  };

  const onDismiss = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (pendingCompletionToast.id) {
      markRead(pendingCompletionToast.id).catch(() => {});
    }
    ackCompletionToast();
  };

  return (
    <div
      role="status"
      aria-live="polite"
      onClick={onView}
      style={{
        position: "fixed",
        bottom: 24,
        right: 24,
        zIndex: 1000,
        display: "flex",
        alignItems: "center",
        gap: 14,
        padding: "12px 16px",
        background: "rgba(26, 143, 212, 0.18)",
        backdropFilter: "blur(8px)",
        border: "1px solid rgba(26, 143, 212, 0.45)",
        borderRadius: 10,
        boxShadow: "0 12px 36px rgba(0, 0, 0, 0.32)",
        color: "var(--text)",
        cursor: "pointer",
        maxWidth: 380,
        animation: "dawoToastIn 0.32s ease-out",
      }}
    >
      <div
        aria-hidden
        style={{
          width: 32,
          height: 32,
          borderRadius: "50%",
          background: "rgba(74, 222, 128, 0.20)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          flexShrink: 0,
        }}
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
          <path
            d="M5 12.5L9.5 17L19 7"
            stroke="var(--tone-good, #4ade80)"
            strokeWidth="2.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: "0.86rem", fontWeight: 600, marginBottom: 2 }}>
          {pendingCompletionToast.symbol} analysis is ready
        </div>
        {rd ? (
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 4,
              fontSize: "0.74rem",
              fontWeight: 600,
              color: "var(--accent)",
            }}
          >
            <span>Review &amp; make your call</span>
            <svg
              width="11"
              height="11"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.4"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden
            >
              <path d="M9 18l6-6-6-6" />
            </svg>
          </div>
        ) : (
          <div
            style={{
              fontSize: "0.74rem",
              color: "var(--muted, rgba(255,255,255,0.7))",
            }}
          >
            Click to view the research card.
          </div>
        )}
      </div>
      <button
        onClick={onDismiss}
        aria-label="Dismiss"
        style={{
          background: "transparent",
          border: "none",
          color: "var(--muted, rgba(255,255,255,0.5))",
          cursor: "pointer",
          fontSize: "1rem",
          padding: 4,
          flexShrink: 0,
        }}
      >
        ✕
      </button>
      <style>{`
        @keyframes dawoToastIn {
          0% { transform: translateY(20px); opacity: 0; }
          100% { transform: translateY(0); opacity: 1; }
        }
      `}</style>
    </div>
  );
}
