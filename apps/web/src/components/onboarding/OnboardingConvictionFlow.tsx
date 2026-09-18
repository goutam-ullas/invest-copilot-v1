"use client";

/**
 * OnboardingConvictionFlow — the activation centerpiece (30-day MVP, M2).
 *
 * A brand-new user's first session must end with them AUTHORING ONE CONVICTION,
 * not landing in a dashboard. We deliver that wow on a DEMO holding first (no
 * broker-link ask) and convert to connecting their own holdings AFTER.
 *
 * The vision (verbatim intent): "Your biggest open question is NVDA — here's
 * Dawo's read — do you still hold, add, trim, or exit, and why?" Lead with the
 * QUESTION Dawo surfaced, not Dawo's verdict (the cold-start wow is "Dawo found
 * the question I didn't know to ask"). Research-not-advice throughout: the user
 * authors the call; Dawo supplies the evidence + keeps the record + alerts when
 * the facts change — never "we recommend."
 *
 * The loop, additive + flag-gated (`useRedesign`):
 *   1. intro   — "Your biggest open question is {SYM}." (highest-weight holding;
 *                getOpenQuestions()[0] when available, else the largest holding.)
 *   2. read    — "See Dawo's read →" routes into the existing Brief, which (via
 *                the session flag we set) leads with the question, not the verdict.
 *   3. capture — the existing ConvictionCapture on the Brief hero. We listen for
 *                the `dawo-conviction-committed` event it broadcasts.
 *   4. confirm — "You've authored your first conviction — Dawo will tell you when
 *                the facts change." → THEN the connect step ("connect your own
 *                holdings"). Marks first-conviction done.
 *
 * Session-mode note: the capture POSTs /engines/thesis/examined-conviction,
 * which requires a real backend session. BOTH onboarding paths satisfy this —
 * the ephemeral demo session (dawo_demo_token, a seeded backend JWT) and the
 * real Supabase user who loaded the sample portfolio (the sample is imported to
 * their real backend account via portfolioImportCsv). There is no client-only
 * sample with no token; the capture persists in both cases.
 *
 * Flag-off (or for already-onboarded users): renders nothing. Byte-identical.
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRedesign } from "@/lib/useRedesign";
import { getOpenQuestions } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";

const SESSION_SYMBOL_KEY = "dawo_onboarding_symbol";
/** Set by /demo when it lands the visitor on a symbol read directly. */
const LANDED_ON_READ_KEY = "dawo_demo_landed_on_read";
/** Set by /demo when it lands the visitor on the portfolio-first demo. */
const LANDED_ON_PORTFOLIO_KEY = "dawo_demo_landed_on_portfolio";

/** The symbol the demo landed on, when it landed on a read. */
function landedOnRead(): string | null {
  try {
    if (sessionStorage.getItem(LANDED_ON_READ_KEY) !== "1") return null;
    const m = window.location.hash.match(/^#symbol\/([A-Za-z0-9.\-]+)/);
    return m ? m[1].toUpperCase() : null;
  } catch {
    return null;
  }
}

function landedOnPortfolio(): boolean {
  try {
    return sessionStorage.getItem(LANDED_ON_PORTFOLIO_KEY) === "1";
  } catch {
    return false;
  }
}

function doneKey(uid: string | null) {
  return `dawo_first_conviction_done_${uid || "anon"}`;
}

type Step = "idle" | "intro" | "reading" | "confirm";

export function OnboardingConvictionFlow({
  /** Resolved session user id (Supabase or demo). Used to scope the once-flag. */
  userId,
  /** True when in an active demo session OR a sample-loaded real account. Either
   *  way the session is backend-authed, so the capture persists. */
  active,
  /** Holdings already in memory — the source for the sample-mode fallback when
   *  the open-questions route is empty. Each row carries `symbol` + a weight
   *  proxy (`mkt_value` / `weight`). */
  holdings,
  /** Route into the existing Brief for `symbol`. */
  onOpenBrief,
  /** Open the CSV/screenshot import (the post-wow "connect your own" step). */
  onImportPortfolio,
  /** Connect a broker (the post-wow "connect your own" step). */
  onConnectBroker,
}: {
  userId: string | null;
  active: boolean;
  holdings: any[];
  onOpenBrief: (symbol: string) => void;
  onImportPortfolio: () => void;
  onConnectBroker: () => void;
}) {
  const rd = useRedesign();
  const [step, setStep] = useState<Step>("idle");
  const [symbol, setSymbol] = useState<string | null>(null);
  const [committedSymbol, setCommittedSymbol] = useState<string | null>(null);
  const startedRef = useRef(false);

  // ── Eligibility + biggest-open-question resolution ────────────────────────
  // Fires once per session when: redesign on, an active backend session, the
  // resolved session user id has landed, the user has NOT already authored a
  // first conviction, and holdings are present.
  useEffect(() => {
    // `userId` resolves via a SEPARATE async effect in AppLayout. If holdings
    // land first we'd otherwise start with userId=null and write/read the
    // once-flag under the shared `dawo_first_conviction_done_anon` key (leaking
    // across users on this browser) AND latch `startedRef` so it never re-keys.
    // Wait for the uid before starting; the effect re-runs when it resolves
    // (userId is in the dep array). Guard BEFORE startedRef is set.
    if (!rd || !active || !userId || startedRef.current) return;
    if (!Array.isArray(holdings) || holdings.length === 0) return;
    // Returning user → never re-trigger.
    try {
      if (localStorage.getItem(doneKey(userId)) === "1") return;
    } catch {
      /* ignore */
    }
    startedRef.current = true;

    let cancelled = false;
    (async () => {
      // Largest client-side holding — the sample-mode fallback, always available.
      const fallback = pickLargestHolding(holdings);
      let chosen: string | null = fallback;
      // Prefer the backend "biggest open question" (held positions with no fresh
      // authored conviction, biggest-first). May 401/empty in edge cases — the
      // fallback above covers it.
      try {
        const res = await getOpenQuestions();
        const top = res?.ok && Array.isArray(res.open) && res.open.length > 0
          ? res.open[0]?.symbol
          : null;
        if (top) chosen = String(top).toUpperCase();
      } catch {
        /* keep fallback */
      }
      if (cancelled || !chosen) {
        startedRef.current = false; // allow a later retry once holdings settle
        return;
      }
      // The portfolio-first demo owns the first screen now. Do not stack the
      // old first-conviction modal on top of the portfolio decision strip.
      if (landedOnPortfolio()) {
        try { sessionStorage.removeItem(LANDED_ON_PORTFOLIO_KEY); } catch { /* ignore */ }
        try { localStorage.setItem(doneKey(userId), "1"); } catch { /* ignore */ }
        try { trackEvent("onboarding_open_question_suppressed", { source: "demo_landed_on_portfolio", holdings: holdings.length }); } catch { /* ignore */ }
        setStep("idle");
        return;
      }
      // The demo landed on the read already: the landing page did the
      // intro's job, so skip the modal, flag the Brief to lead with the
      // question, and wait for the capture the way "See Dawo's read" does.
      const onRead = landedOnRead();
      if (onRead) {
        setSymbol(onRead);
        try { sessionStorage.setItem(SESSION_SYMBOL_KEY, onRead); } catch { /* ignore */ }
        try { sessionStorage.removeItem(LANDED_ON_READ_KEY); } catch { /* ignore */ }
        try { localStorage.setItem(doneKey(userId), "1"); } catch { /* ignore */ }
        setStep("reading");
        try { trackEvent("onboarding_open_question_shown", { symbol: onRead, source: "demo_landed_on_read", holdings: holdings.length }); } catch { /* ignore */ }
        return;
      }
      setSymbol(chosen);
      setStep("intro");
      try {
        trackEvent("onboarding_open_question_shown", {
          symbol: chosen,
          source: chosen === fallback ? "holdings_fallback" : "open_questions",
          holdings: holdings.length,
        });
      } catch {
        /* ignore */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [rd, active, holdings, userId]);

  // ── Listen for the capture commit broadcast from ConvictionCapture ────────
  // Only counts while the flow is mid-read on the chosen symbol; advances to the
  // confirmation + connect step and marks the once-flag.
  useEffect(() => {
    if (step !== "reading" || !symbol) return;
    const onCommitted = (e: Event) => {
      const detail = (e as CustomEvent).detail || {};
      const sym = String(detail.symbol || "").toUpperCase();
      if (sym !== symbol.toUpperCase()) return;
      setCommittedSymbol(symbol);
      try {
        localStorage.setItem(doneKey(userId), "1");
      } catch {
        /* ignore */
      }
      try {
        sessionStorage.removeItem(SESSION_SYMBOL_KEY);
      } catch {
        /* ignore */
      }
      try {
        trackEvent("onboarding_first_conviction_committed", {
          symbol,
          stance_action: detail.stance_action || null,
        });
      } catch {
        /* ignore */
      }
      setStep("confirm");
    };
    window.addEventListener("dawo-conviction-committed", onCommitted);
    return () => window.removeEventListener("dawo-conviction-committed", onCommitted);
  }, [step, symbol, userId]);

  // FIX 4 note: the Brief question-cue session flag (`dawo_onboarding_symbol`)
  // is also cleared when the user enters the read and backs out WITHOUT
  // capturing — but that cleanup lives on the Brief side (SymbolHero unmount),
  // because the orchestrator's `step` never leaves "reading" on a plain
  // back-out (no modal is mounted to drive a transition). Here we only clear it
  // on the two transitions the orchestrator OWNS: commit (the listener above)
  // and dismissIntro (below).

  // Step 2 — route into the Brief, flagged so it leads with the question.
  const handleSeeRead = useCallback(() => {
    if (!symbol) return;
    try {
      sessionStorage.setItem(SESSION_SYMBOL_KEY, symbol.toUpperCase());
    } catch {
      /* ignore */
    }
    // Mark the once-flag the moment the user enters the read. Otherwise a user
    // who clicks "See Dawo's read →" and then leaves the Brief WITHOUT
    // capturing would re-fire this full-screen intro on every reload forever.
    // The big modal now shows at most once per user; the gentler re-nudges
    // remain (the Brief question-cue this session + the Today "open questions"
    // list). An in-session capture still advances to confirm — the commit
    // listener is attached while step==="reading", independent of this flag.
    try {
      localStorage.setItem(doneKey(userId), "1");
    } catch {
      /* ignore */
    }
    try {
      trackEvent("onboarding_brief_opened", { symbol });
    } catch {
      /* ignore */
    }
    setStep("reading");
    onOpenBrief(symbol);
  }, [symbol, userId, onOpenBrief]);

  // Dismiss the intro without committing — set the once-flag so we don't nag,
  // but leave no lingering session flag on the Brief.
  const dismissIntro = useCallback(() => {
    try {
      localStorage.setItem(doneKey(userId), "1");
    } catch {
      /* ignore */
    }
    try {
      sessionStorage.removeItem(SESSION_SYMBOL_KEY);
    } catch {
      /* ignore */
    }
    try {
      trackEvent("onboarding_open_question_dismissed", { symbol });
    } catch {
      /* ignore */
    }
    setStep("idle");
  }, [userId, symbol]);

  const closeConfirm = useCallback(() => setStep("idle"), []);

  // Escape closes whichever modal is showing.
  useEffect(() => {
    if (step !== "intro" && step !== "confirm") return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (step === "intro") dismissIntro();
      else closeConfirm();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [step, dismissIntro, closeConfirm]);

  if (!rd) return null;
  if (step === "intro" && symbol) {
    return (
      <Backdrop onBackdrop={dismissIntro} label={`Your biggest open question is ${symbol}`}>
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <span
            className="rd-sechead"
            style={{
              fontSize: "0.64rem",
              fontWeight: 700,
              letterSpacing: "0.08em",
              textTransform: "uppercase",
              color: "var(--accent-text, var(--accent))",
            }}
          >
            Start with one decision
          </span>
          <h2
            className="rd-display"
            style={{ margin: 0, fontSize: "1.32rem", lineHeight: 1.25, color: "var(--text)" }}
          >
            Your biggest open question is{" "}
            <span style={{ color: "var(--accent-text, var(--accent))" }}>{symbol}</span>.
          </h2>
          <p style={{ margin: 0, fontSize: "0.9rem", lineHeight: 1.6, color: "var(--text-2)" }}>
            It&apos;s the largest thing in this portfolio you haven&apos;t made a call on. Dawo
            has a read on it — including the question worth sitting with. Look at the evidence,
            then author your own call: do you still hold {symbol} — or add, trim, or exit, and
            why?
          </p>
          <p style={{ margin: 0, fontSize: "0.78rem", lineHeight: 1.55, color: "var(--muted)" }}>
            This is your record, not advice. Dawo keeps it and tells you when the facts change.
          </p>
          <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 2, flexWrap: "wrap" }}>
            <button
              type="button"
              onClick={handleSeeRead}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 7,
                background: "var(--accent)",
                color: "#fff",
                border: "1px solid var(--accent)",
                borderRadius: 9,
                padding: "10px 18px",
                fontSize: "0.9rem",
                fontWeight: 600,
                cursor: "pointer",
                fontFamily: "inherit",
              }}
            >
              See Dawo&apos;s read on {symbol} →
            </button>
            <button
              type="button"
              onClick={dismissIntro}
              style={{
                background: "transparent",
                border: "none",
                padding: "8px 4px",
                fontSize: "0.84rem",
                fontWeight: 500,
                color: "var(--muted)",
                cursor: "pointer",
                fontFamily: "inherit",
              }}
            >
              Maybe later
            </button>
          </div>
        </div>
      </Backdrop>
    );
  }

  if (step === "confirm") {
    const sym = committedSymbol || symbol || "your holding";
    return (
      <Backdrop onBackdrop={closeConfirm} label="You authored your first conviction">
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <span
            aria-hidden
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              width: 36,
              height: 36,
              borderRadius: 999,
              background: "var(--tone-good-bg, var(--card2))",
              border: "1px solid var(--tone-good-border, var(--border))",
            }}
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="var(--tone-good)" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="20 6 9 17 4 12" />
            </svg>
          </span>
          <h2
            className="rd-display"
            style={{ margin: 0, fontSize: "1.28rem", lineHeight: 1.25, color: "var(--text)" }}
          >
            You&apos;ve authored your first conviction.
          </h2>
          <p style={{ margin: 0, fontSize: "0.9rem", lineHeight: 1.6, color: "var(--text-2)" }}>
            Your call on {sym} is on the record. Dawo will tell you when the facts change — a new
            filing, an earnings surprise, a rating shift — so you revisit a decision because
            something moved, not because the price twitched.
          </p>
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 10,
              padding: "13px 15px",
              background: "var(--card2)",
              border: "1px solid var(--border)",
              borderRadius: 12,
            }}
          >
            <div className="rd-display" style={{ fontSize: "0.96rem", color: "var(--text)" }}>
              Now do this for what you actually own.
            </div>
            <div style={{ fontSize: "0.82rem", lineHeight: 1.55, color: "var(--text-2)" }}>
              Connect your holdings so Dawo can surface your real open questions and keep your
              conviction record for the names you hold.
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginTop: 2 }}>
              <button
                type="button"
                onClick={() => {
                  try { trackEvent("onboarding_connect_clicked", { method: "broker" }); } catch { /* ignore */ }
                  closeConfirm();
                  onConnectBroker();
                }}
                style={{
                  background: "var(--accent)",
                  color: "#fff",
                  border: "1px solid var(--accent)",
                  borderRadius: 9,
                  padding: "9px 16px",
                  fontSize: "0.86rem",
                  fontWeight: 600,
                  cursor: "pointer",
                  fontFamily: "inherit",
                }}
              >
                Connect a broker
              </button>
              <button
                type="button"
                onClick={() => {
                  try { trackEvent("onboarding_connect_clicked", { method: "import" }); } catch { /* ignore */ }
                  closeConfirm();
                  onImportPortfolio();
                }}
                style={{
                  background: "transparent",
                  color: "var(--text)",
                  border: "1px solid var(--border-strong, var(--border))",
                  borderRadius: 9,
                  padding: "9px 16px",
                  fontSize: "0.86rem",
                  fontWeight: 600,
                  cursor: "pointer",
                  fontFamily: "inherit",
                }}
              >
                Upload screenshot or CSV
              </button>
            </div>
          </div>
          <button
            type="button"
            onClick={closeConfirm}
            style={{
              alignSelf: "flex-start",
              background: "transparent",
              border: "none",
              padding: "6px 2px",
              fontSize: "0.82rem",
              fontWeight: 500,
              color: "var(--muted)",
              cursor: "pointer",
              fontFamily: "inherit",
            }}
          >
            Keep exploring the sample first
          </button>
        </div>
      </Backdrop>
    );
  }

  // step === "reading" → nothing to render here; the Brief (routed into) carries
  // the question-first cue + the capture form. We only re-surface on commit.
  // step === "idle" → nothing.
  return null;
}

/** Pick the largest holding by mkt_value (fallback to weight, then first). */
function pickLargestHolding(holdings: any[]): string | null {
  if (!Array.isArray(holdings) || holdings.length === 0) return null;
  let best: { symbol: string; size: number } | null = null;
  for (const h of holdings) {
    const sym = String(h?.symbol || "").toUpperCase();
    if (!sym) continue;
    const size = Number(h?.mkt_value) || Number(h?.weight) || 0;
    if (!best || size > best.size) best = { symbol: sym, size };
  }
  if (best?.symbol) return best.symbol;
  return String(holdings[0]?.symbol || "").toUpperCase() || null;
}

/** Centered modal shell — tokens-only, calm Editorial-Terminal voice.
 *  a11y: moves focus into the dialog on open (first focusable element) and
 *  traps Tab within it (cycle first↔last), so keyboard / screen-reader users
 *  don't land on `<body>` behind the scrim. Escape is owned by the caller. */
function Backdrop({
  children,
  onBackdrop,
  label,
}: {
  children: React.ReactNode;
  onBackdrop: () => void;
  label: string;
}) {
  const dialogRef = useRef<HTMLDivElement | null>(null);

  const focusables = useCallback((): HTMLElement[] => {
    const root = dialogRef.current;
    if (!root) return [];
    return Array.from(
      root.querySelectorAll<HTMLElement>(
        'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])',
      ),
    ).filter((el) => !el.hasAttribute("disabled") && el.tabIndex !== -1);
  }, []);

  // Move focus into the dialog on open — the first focusable (the primary CTA).
  useEffect(() => {
    const els = focusables();
    if (els.length > 0) els[0].focus();
    else dialogRef.current?.focus();
    // Run once on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Trap Tab within the dialog (cycle first↔last). Escape stays the caller's.
  const onKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key !== "Tab") return;
      const els = focusables();
      if (els.length === 0) {
        e.preventDefault();
        return;
      }
      const first = els[0];
      const last = els[els.length - 1];
      const activeEl = document.activeElement as HTMLElement | null;
      if (e.shiftKey) {
        if (activeEl === first || !dialogRef.current?.contains(activeEl)) {
          e.preventDefault();
          last.focus();
        }
      } else if (activeEl === last) {
        e.preventDefault();
        first.focus();
      }
    },
    [focusables],
  );

  return (
    <div
      onClick={(e) => {
        if (e.target === e.currentTarget) onBackdrop();
      }}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 1200,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 16,
        background: "var(--scrim, rgba(8,10,16,0.65))",
        backdropFilter: "blur(4px)",
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        style={{
          maxWidth: 540,
          width: "100%",
          background: "var(--card, #16181c)",
          border: "1px solid var(--border-strong, var(--border))",
          borderRadius: 16,
          padding: 26,
          color: "var(--text)",
          boxShadow: "0 24px 64px rgba(0,0,0,0.55)",
          outline: "none",
        }}
      >
        {children}
      </div>
    </div>
  );
}
