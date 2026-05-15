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
          gap: 12,
          padding: "10px 16px",
          margin: "0 0 12px",
          background: "rgba(26, 143, 212, 0.08)",
          border: "1px solid rgba(26, 143, 212, 0.25)",
          borderRadius: 8,
          fontSize: "0.88rem",
          color: "var(--text)",
          lineHeight: 1.45,
        }}
      >
        <span style={{ display: "flex", alignItems: "center", gap: 8, flex: "1 1 auto", minWidth: 0 }}>
          <span aria-hidden="true" style={{ fontSize: "1.1rem" }}>🎯</span>
          <span>
            <strong style={{ color: "var(--accent, #1A8FD4)" }}>You're in demo.</strong>{" "}
            Explore a sample 8-stock portfolio with full risk + research depth.
          </span>
        </span>
        <span style={{ display: "flex", gap: 8, flexShrink: 0 }}>
          <button
            type="button"
            onClick={handleTour}
            style={{
              background: "var(--accent, #1A8FD4)",
              color: "#fff",
              border: "none",
              borderRadius: 6,
              padding: "6px 14px",
              fontSize: "0.84rem",
              fontWeight: 600,
              cursor: "pointer",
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
              color: "var(--muted)",
              border: "1px solid var(--border, rgba(255,255,255,0.12))",
              borderRadius: 6,
              padding: "6px 12px",
              fontSize: "0.84rem",
              cursor: "pointer",
              whiteSpace: "nowrap",
            }}
          >
            Dismiss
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
          <h3 style={{ margin: 0, fontSize: "1.1rem", fontWeight: 700 }}>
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
            fontSize: "0.86rem",
            color: "var(--muted)",
            lineHeight: 1.5,
            margin: "0 0 18px",
          }}
        >
          Three things you can do in this demo that you can't do with a
          regular portfolio tracker:
        </p>

        <ul style={{ listStyle: "none", padding: 0, margin: "0 0 18px" }}>
          {[
            {
              icon: "🔬",
              title: "Deep research on any holding",
              body:
                "Click any stock — you'll get the full analyst report: scenario-weighted price targets, bull/bear evidence, forensic checks, and earnings catalysts. Not just a chart.",
            },
            {
              icon: "💬",
              title: "Ask Dawo anything in plain English",
              body:
                "Open the chat panel and try \"Review this portfolio\" or \"What's the biggest risk?\" — Dawo actually runs the analysis on these specific holdings, not generic AI prose.",
            },
            {
              icon: "🛡️",
              title: "Real risk + forensic surface",
              body:
                "Hit the Analysis tab for HHI concentration, VaR/CVaR, stress tests, and Beneish/Piotroski/Altman forensic flags — the metrics professional managers actually use.",
            },
          ].map((stop) => (
            <li
              key={stop.title}
              style={{
                display: "flex",
                gap: 12,
                padding: "10px 0",
                borderBottom: "1px solid rgba(255,255,255,0.06)",
              }}
            >
              <span aria-hidden="true" style={{ fontSize: "1.5rem", flexShrink: 0 }}>
                {stop.icon}
              </span>
              <span>
                <div style={{ fontWeight: 600, fontSize: "0.92rem", marginBottom: 4 }}>
                  {stop.title}
                </div>
                <div style={{ fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.5 }}>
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
