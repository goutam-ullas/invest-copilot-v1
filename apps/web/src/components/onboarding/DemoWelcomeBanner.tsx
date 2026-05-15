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

type DemoWelcomeBannerProps = {
  /** True when in an active demo session. Banner only renders when true. */
  isDemo: boolean;
};

export function DemoWelcomeBanner({ isDemo }: DemoWelcomeBannerProps) {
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

      {modalOpen && <DemoIntroModal onClose={handleModalClose} />}
    </>
  );
}

// ---------------------------------------------------------------------------
// Static intro modal — the "Show me around" payload.
//
// Three short stops summarizing what makes Dawo different from a generic
// portfolio tracker. Modal-style for D1 (no spotlight overlay yet). When
// engagement data shows users WANT to interact with the elements
// directly, we upgrade to a real spotlight tour (Phase D2).
// ---------------------------------------------------------------------------

function DemoIntroModal({ onClose }: { onClose: () => void }) {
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
            margin: "0 0 8px",
          }}
        >
          Three capabilities a regular portfolio tracker doesn't have:
        </p>

        <ul style={{ listStyle: "none", padding: 0, margin: "0 0 18px" }}>
          {[
            {
              // Inline SVG matching the rest of the app icon style
              // (1.5-2 stroke, currentColor). Replaces the emoji icons
              // that read as out-of-style on a muted dark UI.
              icon: (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="11" cy="11" r="8" />
                  <path d="m21 21-4.3-4.3" />
                </svg>
              ),
              title: "Deep research on any holding",
              body:
                "Click any stock to see the full analyst report — scenario-weighted price targets, bull/bear evidence, forensic checks, earnings catalysts.",
            },
            {
              icon: (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                </svg>
              ),
              title: "Ask Dawo in plain English",
              body:
                "Try \"Review this portfolio\" or \"What's the biggest risk?\" — Dawo runs the analysis on these specific holdings, not generic AI prose.",
            },
            {
              icon: (
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                </svg>
              ),
              title: "Institutional risk + forensic surface",
              body:
                "Concentration, VaR/CVaR, stress tests, Beneish/Piotroski/Altman — the metrics professional managers actually use.",
            },
          ].map((stop) => (
            <li
              key={stop.title}
              style={{
                display: "flex",
                gap: 12,
                padding: "12px 0",
                borderBottom: "1px solid rgba(255,255,255,0.06)",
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
                <div style={{ fontWeight: 600, fontSize: "0.90rem", marginBottom: 3 }}>
                  {stop.title}
                </div>
                <div style={{ fontSize: "0.82rem", color: "var(--muted)", lineHeight: 1.5 }}>
                  {stop.body}
                </div>
              </span>
            </li>
          ))}
        </ul>

        <button
          type="button"
          onClick={onClose}
          style={{
            display: "block",
            width: "100%",
            background: "var(--accent, #1A8FD4)",
            color: "#fff",
            border: "none",
            borderRadius: 8,
            padding: "10px 0",
            fontSize: "0.92rem",
            fontWeight: 600,
            cursor: "pointer",
          }}
        >
          Start exploring
        </button>
      </div>
    </div>
  );
}
