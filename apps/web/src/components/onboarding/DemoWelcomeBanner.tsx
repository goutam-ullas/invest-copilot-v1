"use client";

/**
 * DemoWelcomeBanner — Phase D1 (2026-05-15).
 *
 * Iteration 6: extracted the tour modal into its own file
 * (DemoTourModal.tsx) so it can be re-opened from anywhere — most
 * importantly, from the persistent "?" button in TopNav. This banner
 * is now responsible only for the one-shot welcome strip; opening
 * the actual tour modal is the caller's concern.
 *
 * Single-use per demo session: once dismissed (via ✕ or via the
 * "Show me around" CTA), `sessionStorage.dawo_demo_welcomed = "1"`
 * is set and the banner does not reappear. New tabs or refreshes
 * after `startDemoSession` reset the flag.
 *
 * Persistent re-access path: TopNav renders a "?" button while
 * isDemoSession=true that opens the same tour modal, regardless of
 * the welcomed flag.
 */

import { useEffect, useState } from "react";
import { trackEvent } from "@/providers/PostHogProvider";

const STORAGE_KEY = "dawo_demo_welcomed";

type DemoWelcomeBannerProps = {
  /** True when in an active demo session. Banner only renders when true. */
  isDemo: boolean;
  /** Called when the user clicks "Show me around" on the banner.
   *  AppLayout opens the shared DemoTourModal in response. */
  onOpenTour: () => void;
};

export function DemoWelcomeBanner({ isDemo, onOpenTour }: DemoWelcomeBannerProps) {
  const [visible, setVisible] = useState(false);

  // Decide visibility on mount. SSR-safe: gate behind window.
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (!isDemo) {
      setVisible(false);
      return;
    }
    const seen = sessionStorage.getItem(STORAGE_KEY);
    if (!seen) {
      setVisible(true);
      trackEvent("demo_welcome_shown");
    }
  }, [isDemo]);

  const markWelcomed = () => {
    try {
      sessionStorage.setItem(STORAGE_KEY, "1");
    } catch {}
    setVisible(false);
  };

  const handleTour = () => {
    trackEvent("demo_welcome_action", { action: "tour" });
    onOpenTour();
    // Mark welcomed AFTER opening the modal — the modal handles its
    // own dismissal; we just hide the banner so it doesn't reappear
    // for the rest of the session.
    markWelcomed();
  };

  const handleDismiss = () => {
    trackEvent("demo_welcome_action", { action: "dismiss" });
    markWelcomed();
  };

  if (!visible) return null;

  return (
    <div
      role="region"
      aria-label="Welcome to demo"
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        flexWrap: "wrap",
        gap: 10,
        padding: "10px 14px",
        margin: "0 0 32px",
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderLeft: "3px solid var(--accent, #1A8FD4)",
        borderRadius: 6,
        fontSize: "0.84rem",
        color: "var(--text)",
        lineHeight: 1.4,
        position: "relative",
        zIndex: 2,
      }}
    >
      <span style={{ display: "flex", alignItems: "center", gap: 9, flex: "1 1 auto", minWidth: 0 }}>
        <svg
          width="15"
          height="15"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          style={{ color: "var(--accent, #1A8FD4)", flexShrink: 0 }}
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="9" />
          <circle cx="12" cy="12" r="5" />
          <circle cx="12" cy="12" r="1.5" fill="currentColor" />
        </svg>
        <span>
          <span className="rd-display" style={{ color: "var(--text)", fontWeight: 600 }}>You're in demo</span>
          <span style={{ color: "var(--muted)" }}>
            {" — "}
            <span className="rd-num">Sample 9-stock portfolio</span><span className="demoBannerExtra"> with full research + risk depth</span>.
          </span>
        </span>
      </span>
      <span style={{ display: "flex", alignItems: "center", gap: 14, flexShrink: 0 }}>
        <button
          type="button"
          onClick={handleTour}
          style={{
            background: "transparent",
            border: "none",
            padding: 0,
            color: "var(--accent, #1A8FD4)",
            fontSize: "0.84rem",
            fontWeight: 600,
            cursor: "pointer",
            textDecoration: "underline",
            textUnderlineOffset: 3,
            textDecorationThickness: 1,
            whiteSpace: "nowrap",
          }}
        >
          Show me around
        </button>
        <button
          type="button"
          onClick={handleDismiss}
          aria-label="Dismiss welcome banner"
          style={{
            background: "transparent",
            border: "none",
            color: "var(--muted)",
            opacity: 0.6,
            cursor: "pointer",
            fontSize: "0.95rem",
            lineHeight: 1,
            padding: "2px 4px",
          }}
          onMouseEnter={(e) => { e.currentTarget.style.opacity = "1"; }}
          onMouseLeave={(e) => { e.currentTarget.style.opacity = "0.6"; }}
        >
          ✕
        </button>
      </span>
    </div>
  );
}
