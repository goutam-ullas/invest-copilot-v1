"use client";

/**
 * DemoWelcomeBanner — Phase D1 (2026-05-15).
 *
 * One-shot sticky banner shown at the top of the content zone when a
 * user lands in a fresh demo session. Two CTAs: "Show me around"
 * (opens a static intro modal with the 3 differentiating features)
 * and "Dismiss" (closes silently, never recurs this session).
 *
 * Both choices set `sessionStorage.dawo_demo_welcomed = "1"` so the
 * banner is single-use per session. Re-entering demo from a fresh tab
 * resets the flag (handled in AuthProvider.startDemoSession).
 *
 * Why D1 first (no spotlight tour yet):
 *   - Lowest-risk pattern that surfaces the demo's "what makes this
 *     different" pitch without blocking exploration.
 *   - The PostHog events fired here (demo_welcome_shown,
 *     demo_welcome_action) measure interest — if engagement is low,
 *     we know a heavier spotlight tour wouldn't pay off.
 *   - The modal's content is the same surface a future spotlight tour
 *     would highlight (deep research, AI chat, risk panel), so the
 *     copy investment is reusable.
 */

import { useEffect, useState } from "react";
import { trackEvent } from "@/providers/PostHogProvider";

const STORAGE_KEY = "dawo_demo_welcomed";

/** Phase D1 (iteration 5, 2026-05-15) — actionable feature cards.
 *  Each card in the intro modal now invokes one of these actions,
 *  taking the user directly into the feature instead of just
 *  closing the modal with no follow-on. */
export type DemoIntroAction = "research" | "chat" | "analysis";

type DemoWelcomeBannerProps = {
  /** True when in an active demo session. Banner only renders when true. */
  isDemo: boolean;
  /** Optional callback fired when the user clicks one of the modal's
   *  feature cards. AppLayout wires this to navigate / open research /
   *  send a chat prompt. When undefined, the cards still dismiss the
   *  modal but don't trigger anything (graceful no-op). */
  onAction?: (action: DemoIntroAction) => void;
};

export function DemoWelcomeBanner({ isDemo, onAction }: DemoWelcomeBannerProps) {
  const [visible, setVisible] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);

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
    setModalOpen(true);
    // Banner stays visible behind the modal so user understands what
    // they opted into. markWelcomed fires after they close the modal.
  };

  const handleDismiss = () => {
    trackEvent("demo_welcome_action", { action: "dismiss" });
    markWelcomed();
  };

  const handleModalClose = () => {
    setModalOpen(false);
    markWelcomed();
    trackEvent("demo_welcome_modal_closed");
  };

  if (!visible) return null;

  // Iteration 4 — fixes the visual stacking bug where the banner
  // appeared "hidden behind" the persistent header. Root cause:
  // `.persistentHeader` (the Total Value / Day Change / Positions
  // strip directly below this banner) uses
  // `margin: -24px -32px 16px` (desktop) / `-16px -16px 12px`
  // (mobile) to bleed edge-to-edge into the contentZone padding.
  // That negative TOP margin pulled the persistent header UP into
  // our banner space, overlapping the banner with an opaque bg.
  //
  // Fix (two-part):
  //   1. Bottom margin of 32px so the persistent header's -24px
  //      top-margin lands 8px below the banner's visual bottom,
  //      with clean separation (no overlap at any breakpoint).
  //   2. position: relative + zIndex: 2 — if any future negative
  //      margins still bring the persistent header up, the banner
  //      still wins the paint order.
  //
  // Stays within contentZone padding (no edge-to-edge bleed) so
  // it's safe across desktop / tablet / mobile breakpoints without
  // needing responsive margins.
  return (
    <>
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
          // Wins stacking against any sibling with negative margins.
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
            <span style={{ color: "var(--text)", fontWeight: 600 }}>
              You're in demo
            </span>
            <span style={{ color: "var(--muted)" }}>
              {" — "}
              Sample 8-stock portfolio with full research + risk depth.
            </span>
          </span>
        </span>
        <span style={{ display: "flex", alignItems: "center", gap: 14, flexShrink: 0 }}>
          {/* Primary CTA as a text link to match the trialBannerLink
              pattern — no boxed button on a ticker-style banner. */}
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
          {/* Secondary action — bare ✕ matching trialBannerDismiss. */}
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

      {modalOpen && (
        <DemoIntroModal
          onClose={handleModalClose}
          onAction={(action) => {
            trackEvent("demo_welcome_action_taken", { action });
            // Close + mark welcomed BEFORE dispatching the action so
            // the banner state is cleaned up while the user's focus
            // moves to the feature they picked.
            markWelcomed();
            setModalOpen(false);
            onAction?.(action);
          }}
        />
      )}
    </>
  );
}

// ---------------------------------------------------------------------------
// Intro modal — the "Show me around" payload.
//
// Iteration 5 (2026-05-15): the original "Start exploring" footer was
// purely cosmetic — it closed the modal but didn't actually take the
// user anywhere. Users reported that nothing happened after clicking it.
// Fix: the 3 feature cards are now clickable buttons that DO the
// thing (open research / open chat / navigate to analysis). The footer
// becomes a plain "Dismiss" so the explore-on-my-own path is still
// available.
// ---------------------------------------------------------------------------

function DemoIntroModal({
  onClose,
  onAction,
}: {
  onClose: () => void;
  onAction: (action: DemoIntroAction) => void;
}) {
  // Close on Escape — keyboard accessibility.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="What makes Dawo different"
      onClick={(e) => {
        // Click on backdrop closes; click inside modal does not.
        if (e.target === e.currentTarget) onClose();
      }}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 1000,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 16,
        background: "rgba(8, 10, 16, 0.65)",
        backdropFilter: "blur(4px)",
      }}
    >
      <div
        style={{
          maxWidth: 520,
          width: "100%",
          background: "var(--card2, #1a1c20)",
          border: "1px solid var(--border, rgba(255,255,255,0.12))",
          borderRadius: 12,
          padding: 24,
          color: "var(--text)",
          boxShadow: "0 16px 48px rgba(0,0,0,0.6)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            marginBottom: 16,
          }}
        >
          <h3 style={{ margin: 0, fontSize: "1.02rem", fontWeight: 600, letterSpacing: "-0.01em" }}>
            What makes Dawo different
          </h3>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            style={{
              background: "transparent",
              border: "none",
              color: "var(--muted)",
              cursor: "pointer",
              fontSize: "1.2rem",
              lineHeight: 1,
              padding: "4px 8px",
            }}
          >
            ✕
          </button>
        </div>

        <p
          style={{
            fontSize: "0.82rem",
            color: "var(--muted)",
            lineHeight: 1.5,
            margin: "0 0 12px",
          }}
        >
          Pick one to start with — or dismiss and explore on your own.
        </p>

        <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 14 }}>
          {([
            {
              action: "research" as const,
              icon: (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="11" cy="11" r="8" />
                  <path d="m21 21-4.3-4.3" />
                </svg>
              ),
              title: "Open deep research on a stock",
              body:
                "Full analyst report — scenario-weighted targets, bull/bear evidence, forensic checks, earnings catalysts.",
              cta: "Open AAPL →",
            },
            {
              action: "chat" as const,
              icon: (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                </svg>
              ),
              title: "Ask Dawo to review this portfolio",
              body:
                "Plain English — Dawo runs the actual analysis on these specific holdings, not generic AI prose.",
              cta: "Open chat →",
            },
            {
              action: "analysis" as const,
              icon: (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                </svg>
              ),
              title: "See the risk + forensic surface",
              body:
                "Concentration, VaR/CVaR, stress tests, Beneish/Piotroski/Altman — what professional managers actually use.",
              cta: "Open Analysis →",
            },
          ] as const).map((stop) => (
            <button
              key={stop.action}
              type="button"
              onClick={() => onAction(stop.action)}
              style={{
                display: "flex",
                gap: 12,
                alignItems: "flex-start",
                padding: "12px 14px",
                background: "rgba(255, 255, 255, 0.02)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
                borderRadius: 8,
                cursor: "pointer",
                textAlign: "left",
                color: "var(--text)",
                fontFamily: "inherit",
                transition: "background 0.12s ease, border-color 0.12s ease",
              }}
              onMouseEnter={(e) => {
                e.currentTarget.style.background = "rgba(26, 143, 212, 0.08)";
                e.currentTarget.style.borderColor = "rgba(26, 143, 212, 0.32)";
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.background = "rgba(255, 255, 255, 0.02)";
                e.currentTarget.style.borderColor = "var(--border, rgba(255,255,255,0.08))";
              }}
            >
              <span
                aria-hidden="true"
                style={{
                  flexShrink: 0,
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  width: 32,
                  height: 32,
                  borderRadius: 8,
                  background: "rgba(26, 143, 212, 0.12)",
                  color: "var(--accent, #1A8FD4)",
                  marginTop: 1,
                }}
              >
                {stop.icon}
              </span>
              <span style={{ flex: 1, minWidth: 0 }}>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                    marginBottom: 3,
                  }}
                >
                  <div style={{ fontWeight: 600, fontSize: "0.90rem" }}>{stop.title}</div>
                  <span style={{ fontSize: "0.80rem", color: "var(--accent, #1A8FD4)", fontWeight: 600, flexShrink: 0 }}>
                    {stop.cta}
                  </span>
                </div>
                <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.5 }}>
                  {stop.body}
                </div>
              </span>
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={onClose}
          style={{
            display: "block",
            width: "100%",
            background: "transparent",
            color: "var(--muted)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderRadius: 8,
            padding: "9px 0",
            fontSize: "0.86rem",
            fontWeight: 500,
            cursor: "pointer",
          }}
        >
          Dismiss — I'll explore on my own
        </button>
      </div>
    </div>
  );
}
