"use client";

/**
 * DemoFeedbackIntercept — 2026-05-15 (extended for signed-in beta users).
 *
 * One-shot pulse-check that fires ~90s into a session. The passive
 * feedback pill in the corner produces low volume; an inline intercept
 * that asks ONE question with a TWO-tap answer converts dramatically
 * better.
 *
 * Originally demo-only; now fires for signed-in users too (currently all
 * beta testers — the intercept is exactly the kind of low-friction
 * feedback path that maximises their signal). Persistence moved from
 * sessionStorage → localStorage with a 7-day cooldown so beta users
 * coming back tomorrow don't get re-asked.
 *
 * Behavior:
 *   - Fires once per cooldown window (7 days). Stored in localStorage.
 *   - 90s delay so the user has actually tried something before being
 *     asked.
 *   - Question text branches by audience:
 *       demo  → "How's your demo so far?"
 *       auth  → "How's Dawo working for you?"
 *   - 👍 → captures a positive pulse event + shows "Thanks!" with a
 *     "Tell us more →" link that opens the full feedback panel.
 *   - 👎 → captures a negative pulse event AND auto-opens the full
 *     feedback panel (negative feedback is the signal worth surfacing
 *     friction for).
 *   - ✕ → silent dismiss (captured as `dismissed`).
 *
 * Communication with FeedbackButton: a window CustomEvent
 * `dawo-open-feedback` carries `{ source, category, prefill }`.
 * FeedbackButton listens for it and opens its panel pre-tagged.
 *
 * PostHog events (the `demo_*` prefix was dropped to reflect the
 * broader audience):
 *   - feedback_intercept_shown      (delay_ms, is_demo)
 *   - feedback_intercept_rated      (rating, is_demo)
 *   - feedback_intercept_dismissed  (is_demo)
 *   - feedback_intercept_tell_more  (is_demo)
 */

import { useEffect, useState } from "react";
import { useAuth } from "@/providers/AuthProvider";
import { trackEvent } from "@/providers/PostHogProvider";

// 2026-05-15 — bumped key (v1 → v2) because semantics changed:
//   v1 was sessionStorage-only + demo-only flag.
//   v2 is localStorage + carries a "done_at" timestamp so we can
//   implement a cooldown (7 days) before re-asking signed-in users.
// Signed-in users (currently all beta testers) now also get the
// intercept, but at most once per cooldown window.
const STORAGE_KEY = "dawo_pulse_done_v2";
const DELAY_MS = 90 * 1000;
const COOLDOWN_MS = 7 * 24 * 60 * 60 * 1000; // 7 days

type Phase = "hidden" | "asking" | "thanks";

function isWithinCooldown(): boolean {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return false;
    const ts = Number(raw);
    if (!Number.isFinite(ts) || ts <= 0) return false;
    return Date.now() - ts < COOLDOWN_MS;
  } catch {
    return false;
  }
}

export function DemoFeedbackIntercept() {
  const { isDemoSession } = useAuth();
  const [phase, setPhase] = useState<Phase>("hidden");

  // Fire once per cooldown window (7 days). Now triggers for BOTH demo
  // visitors AND signed-in users — signed-in users are currently all
  // beta testers and the intercept is exactly the kind of low-friction
  // feedback path that maximizes their signal.
  useEffect(() => {
    // Demo sessions no longer get the "How's your demo so far?" pulse — it
    // interrupted/cluttered the demo (esp. on mobile, overlapping the empty
    // state) for users still finding their feet. The signed-in beta-feedback
    // variant ("How's Dawo working for you?") still fires.
    if (isDemoSession) return;
    if (isWithinCooldown()) return;
    const t = setTimeout(() => {
      setPhase("asking");
      trackEvent("feedback_intercept_shown", {
        delay_ms: DELAY_MS,
        is_demo: isDemoSession,
      });
    }, DELAY_MS);
    return () => clearTimeout(t);
  }, [isDemoSession]);

  const markDone = () => {
    try { localStorage.setItem(STORAGE_KEY, String(Date.now())); } catch {}
  };

  const handleThumbsUp = () => {
    trackEvent("feedback_intercept_rated", { rating: "up", is_demo: isDemoSession });
    markDone();
    setPhase("thanks");
  };

  const handleThumbsDown = () => {
    trackEvent("feedback_intercept_rated", { rating: "down", is_demo: isDemoSession });
    markDone();
    setPhase("hidden");
    // Auto-open the full panel so the user can elaborate while the
    // friction is fresh. FeedbackButton listens for this event.
    try {
      window.dispatchEvent(
        new CustomEvent("dawo-open-feedback", {
          detail: { source: "pulse_intercept", category: "general", prefill: "What's not working: " },
        }),
      );
    } catch {}
  };

  const handleDismiss = () => {
    trackEvent("feedback_intercept_dismissed", { is_demo: isDemoSession });
    markDone();
    setPhase("hidden");
  };

  const handleTellMore = () => {
    trackEvent("feedback_intercept_tell_more", { is_demo: isDemoSession });
    setPhase("hidden");
    try {
      window.dispatchEvent(
        new CustomEvent("dawo-open-feedback", {
          detail: { source: "pulse_intercept_positive", category: "praise" },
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
        // Path B1 (2026-05-17) — use the MobileBottomStack toast tier
        // instead of a hand-tuned offset. On mobile this auto-sits
        // ABOVE the FAB row instead of overlapping it (was bottom:78
        // which collided with the FAB's bottom:80). On desktop the
        // fallback keeps the original feel.
        bottom: "var(--mbs-toast-bottom, 78px)",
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
            {isDemoSession
              ? "How's your demo so far?"
              : "How's Dawo working for you?"}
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
    background: "var(--bg-inset)",
    border: `1px solid ${kind === "up" ? "rgba(74,222,128,0.35)" : "rgba(248,113,113,0.35)"}`,
    color: "var(--text)",
    borderRadius: 8,
    cursor: "pointer",
    fontFamily: "inherit",
    transition: "background 0.15s, border-color 0.15s, transform 0.1s",
  };
}
