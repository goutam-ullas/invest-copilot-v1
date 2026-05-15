"use client";

/**
 * DemoFeedbackIntercept — 2026-05-15.
 *
 * One-shot pulse-check that fires ~90s into a demo session. The
 * passive feedback pill in the corner produces low volume; an inline
 * intercept that asks ONE question with a TWO-tap answer converts
 * dramatically better.
 *
 * Behavior:
 *   - Shows once per demo session (sessionStorage flag).
 *   - 90s delay so the user has actually tried something before being
 *     asked. Suppressed entirely if `dawo_demo_pulse_done_v1` is set
 *     (user has already rated or dismissed this session).
 *   - 👍 → captures a positive pulse event + shows "Thanks!" with a
 *     "Tell us more →" link that opens the full feedback panel.
 *   - 👎 → captures a negative pulse event AND auto-opens the full
 *     feedback panel (negative feedback is the signal worth surfacing
 *     friction for).
 *   - ✕ → silent dismiss (captured as `dismissed`).
 *
 * Communication with FeedbackButton: a window CustomEvent
 * `dawo-open-feedback` carries `{ source, category }`. FeedbackButton
 * listens for it and opens its panel pre-tagged. Cleaner than lifting
 * shared state into AppLayout for a once-per-session interaction.
 */

import { useEffect, useState } from "react";
import { useAuth } from "@/providers/AuthProvider";
import { trackEvent } from "@/providers/PostHogProvider";

const SESSION_KEY = "dawo_demo_pulse_done_v1";
const DELAY_MS = 90 * 1000;

type Phase = "hidden" | "asking" | "thanks";

export function DemoFeedbackIntercept() {
  const { isDemoSession } = useAuth();
  const [phase, setPhase] = useState<Phase>("hidden");

  // Schedule the intercept on demo session start.
  useEffect(() => {
    if (!isDemoSession) return;
    try {
      if (sessionStorage.getItem(SESSION_KEY) === "1") return;
    } catch {
      // Storage disabled — still show, harmless if it re-shows.
    }
    const t = setTimeout(() => {
      setPhase("asking");
      trackEvent("demo_feedback_intercept_shown", { delay_ms: DELAY_MS });
    }, DELAY_MS);
    return () => clearTimeout(t);
  }, [isDemoSession]);

  const markDone = () => {
    try { sessionStorage.setItem(SESSION_KEY, "1"); } catch {}
  };

  const handleThumbsUp = () => {
    trackEvent("demo_feedback_intercept_rated", { rating: "up" });
    markDone();
    setPhase("thanks");
  };

  const handleThumbsDown = () => {
    trackEvent("demo_feedback_intercept_rated", { rating: "down" });
    markDone();
    setPhase("hidden");
    // Auto-open the full panel so the user can elaborate while the
    // friction is fresh. FeedbackButton listens for this event.
    try {
      window.dispatchEvent(
        new CustomEvent("dawo-open-feedback", {
          detail: { source: "demo_intercept", category: "general", prefill: "What's not working: " },
        }),
      );
    } catch {}
  };

  const handleDismiss = () => {
    trackEvent("demo_feedback_intercept_dismissed");
    markDone();
    setPhase("hidden");
  };

  const handleTellMore = () => {
    trackEvent("demo_feedback_intercept_tell_more");
    setPhase("hidden");
    try {
      window.dispatchEvent(
        new CustomEvent("dawo-open-feedback", {
          detail: { source: "demo_intercept_positive", category: "praise" },
        }),
      );
    } catch {}
  };

  if (phase === "hidden") return null;

  return (
    <div
      role="dialog"
      aria-label="Quick feedback"
      style={{
        position: "fixed",
        right: 24,
        // Sit just above the feedback FAB (FAB is 38px + 24px from
        // bottom = 62px reserved; we sit at 78px with 8px gap).
        bottom: 78,
        zIndex: 121,
        width: 300,
        maxWidth: "calc(100vw - 32px)",
        padding: "14px 16px",
        background: "var(--card2, #1a1c20)",
        border: "1px solid var(--border, rgba(255,255,255,0.14))",
        borderLeft: "3px solid var(--accent, #1A8FD4)",
        borderRadius: 10,
        boxShadow: "0 12px 36px rgba(0,0,0,0.5)",
        animation: "feedbackInterceptIn 220ms ease-out",
      }}
    >
      <button
        type="button"
        onClick={handleDismiss}
        aria-label="Dismiss"
        style={{
          position: "absolute",
          top: 8,
          right: 8,
          width: 22,
          height: 22,
          padding: 0,
          background: "transparent",
          border: "none",
          color: "var(--muted)",
          cursor: "pointer",
          fontSize: "0.9rem",
          lineHeight: 1,
        }}
      >
        ✕
      </button>

      {phase === "asking" ? (
        <>
          <div
            style={{
              fontSize: "0.62rem",
              fontWeight: 800,
              letterSpacing: "0.08em",
              textTransform: "uppercase",
              color: "var(--accent, #1A8FD4)",
              marginBottom: 4,
            }}
          >
            Quick check
          </div>
          <div
            style={{
              fontSize: "0.9rem",
              fontWeight: 600,
              color: "var(--text)",
              marginBottom: 10,
              lineHeight: 1.35,
            }}
          >
            How&apos;s your demo so far?
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button
              type="button"
              onClick={handleThumbsUp}
              aria-label="Thumbs up — going well"
              style={interceptThumbStyle("up")}
            >
              <span aria-hidden="true" style={{ fontSize: "1.1rem" }}>👍</span>
              <span style={{ fontSize: "0.82rem", fontWeight: 600 }}>Going well</span>
            </button>
            <button
              type="button"
              onClick={handleThumbsDown}
              aria-label="Thumbs down — something's off"
              style={interceptThumbStyle("down")}
            >
              <span aria-hidden="true" style={{ fontSize: "1.1rem" }}>👎</span>
              <span style={{ fontSize: "0.82rem", fontWeight: 600 }}>Something&apos;s off</span>
            </button>
          </div>
        </>
      ) : (
        // phase === "thanks"
        <>
          <div
            style={{
              fontSize: "0.9rem",
              fontWeight: 600,
              color: "var(--text)",
              marginBottom: 6,
              display: "flex",
              alignItems: "center",
              gap: 8,
            }}
          >
            <span aria-hidden="true">🙏</span>
            Thanks — appreciate it!
          </div>
          <div
            style={{
              fontSize: "0.78rem",
              color: "var(--muted)",
              lineHeight: 1.5,
              marginBottom: 10,
            }}
          >
            We&apos;re building this in the open. Anything you&apos;d love to see
            improved?
          </div>
          <button
            type="button"
            onClick={handleTellMore}
            style={{
              background: "var(--accent, #1A8FD4)",
              color: "#fff",
              border: "none",
              borderRadius: 7,
              padding: "7px 12px",
              fontSize: "0.82rem",
              fontWeight: 600,
              cursor: "pointer",
              fontFamily: "inherit",
            }}
          >
            Tell us more →
          </button>
        </>
      )}

      {/* Animation keyframe defined inline so the component is fully
          self-contained. */}
      <style jsx>{`
        @keyframes feedbackInterceptIn {
          from { opacity: 0; transform: translateY(8px); }
          to   { opacity: 1; transform: translateY(0); }
        }
      `}</style>
    </div>
  );
}

function interceptThumbStyle(kind: "up" | "down"): React.CSSProperties {
  return {
    flex: 1,
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    gap: 6,
    padding: "8px 10px",
    background: "rgba(255,255,255,0.04)",
    border: `1px solid ${kind === "up" ? "rgba(74,222,128,0.35)" : "rgba(248,113,113,0.35)"}`,
    color: "var(--text)",
    borderRadius: 8,
    cursor: "pointer",
    fontFamily: "inherit",
    transition: "background 0.15s, border-color 0.15s, transform 0.1s",
  };
}
