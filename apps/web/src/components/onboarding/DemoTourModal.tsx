"use client";

/**
 * DemoTourModal — extracted from DemoWelcomeBanner as part of Phase D1
 * iteration 6 (2026-05-15). The modal is now reusable from two
 * entry points:
 *
 *   1. The first-session DemoWelcomeBanner's "Show me around" CTA
 *   2. The persistent "?" button in TopNav (demo mode only) so users
 *      who dismissed the banner can re-open the tour anytime
 *
 * Both entry points share the same modal + actions; the difference is
 * just which CTA opens it.
 *
 * Three feature cards, each clickable; the chosen action takes the
 * user directly into that feature. Dismiss-and-explore option in the
 * footer.
 */

import { useEffect } from "react";

export type DemoIntroAction = "research" | "chat" | "analysis";

type Props = {
  /** Close the modal without dispatching an action. */
  onClose: () => void;
  /** Fired when the user clicks one of the three feature cards.
   *  The caller is responsible for dispatching the actual app
   *  navigation / chat send / research open. */
  onAction: (action: DemoIntroAction) => void;
};

export function DemoTourModal({ onClose, onAction }: Props) {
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
          <h3 className="rd-display" style={{ margin: 0, fontSize: "1.02rem", fontWeight: 600, letterSpacing: "-0.01em" }}>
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
          {(
            [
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
            ] as const
          ).map((stop) => (
            <button
              key={stop.action}
              type="button"
              onClick={() => onAction(stop.action)}
              style={{
                display: "flex",
                gap: 12,
                alignItems: "flex-start",
                padding: "12px 14px",
                background: "var(--bg-inset)",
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
                e.currentTarget.style.background = "var(--bg-inset)";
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
                  <div className="rd-display" style={{ fontWeight: 600, fontSize: "0.90rem" }}>{stop.title}</div>
                  <span
                    style={{
                      fontSize: "0.80rem",
                      color: "var(--accent, #1A8FD4)",
                      fontWeight: 600,
                      flexShrink: 0,
                    }}
                  >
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
