"use client";

/**
 * WelcomeCard — unified first-run surface for new authenticated users.
 *
 * 2026-05-17. Replaces:
 *   - the old first-run banner role for non-demo users
 *   - OnboardingChecklist 3-item list in CopilotPanel
 *   - SAMPLE banner with the "you're exploring sample data" indicator
 *   - FirstRunTour 3-step coachmark overlay
 *
 * The user lands on the home screen, the sample portfolio auto-loads
 * within 1s (see PortfolioScreen.loadSamplePortfolio), and this card
 * appears at the top with a 3-item checklist:
 *
 *     ✓ Account created
 *     ○ Set your investment goal       [Set goal →]
 *     ○ Import your portfolio          [Upload CSV →]
 *     ○ Connect a broker               [Connect →]
 *
 * Behaviour:
 *   - Hidden in demo session (demo tour entry points live in the app chrome).
 *   - Hidden when all 3 actions complete.
 *   - Hidden permanently when user clicks the ✕ dismiss button
 *     (localStorage `dawo_welcome_hidden_{userId}` = "1").
 *   - Collapsed to a pill row when user clicks the ⌃ icon
 *     (localStorage `dawo_welcome_collapsed_{userId}` = "1").
 *
 * Fetches its own status (goal / real portfolio / broker) so the
 * parent (PortfolioScreen) only needs to pass action handlers.
 */

import { useEffect, useState, useCallback } from "react";
import { supabase } from "@/lib/supabase";
import { fetchGoals } from "@/lib/client";
import {
  MANUAL_CHECK_COMPLETED_EVENT,
  readSavedRevisitTriggers,
} from "@/lib/manualConcentration";
import { useAuth } from "@/providers/AuthProvider";

type WelcomeCardProps = {
  // When true (real CSV/broker import landed), `hasRealPortfolio`
  // flips. Parent drives this via the existing `portfolio-real-imported`
  // event so we don't have to listen for it inside.
  hasRealPortfolio: boolean;
  // Trigger handlers — parent wires these to existing TopNav/SlideOver
  // flows so we reuse the same modals.
  onOpenGoalSheet: () => void;
  onOpenCsvImport: () => void;
  onOpenQuickCheck?: () => void;
};

function hiddenKey(uid: string) { return `dawo_welcome_hidden_${uid}`; }
function collapsedKey(uid: string) { return `dawo_welcome_collapsed_${uid}`; }

export function WelcomeCard({
  hasRealPortfolio,
  onOpenGoalSheet,
  onOpenCsvImport,
  onOpenQuickCheck,
}: WelcomeCardProps) {
  const { countryCode, displayCurrency } = useAuth();
  const [userId, setUserId] = useState<string | null>(null);
  const [hidden, setHidden] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [goalSet, setGoalSet] = useState(false);
  const [manualCheckDone, setManualCheckDone] = useState(false);
  const [statusReady, setStatusReady] = useState(false);

  // Resolve userId + load persisted dismissal flags + fetch status
  // checks. All SSR-safe — runs only after mount.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const { data } = await supabase.auth.getSession();
        const uid = data?.session?.user?.id;
        if (!uid || cancelled) return;
        setUserId(uid);
        try {
          setHidden(localStorage.getItem(hiddenKey(uid)) === "1");
          setCollapsed(localStorage.getItem(collapsedKey(uid)) === "1");
        } catch {}
        // Fetch goal status — best-effort; on failure treat as not-yet-done.
        try {
          const goals = (await fetchGoals()) as any;
          const list = goals?.goals || [];
          if (!cancelled) setGoalSet(Array.isArray(list) && list.length > 0);
        } catch {}
        try {
          const hasManualResult = !!sessionStorage.getItem("dawo_manual_check_result");
          const hasSavedTrigger = readSavedRevisitTriggers(localStorage).length > 0;
          if (!cancelled) setManualCheckDone(hasManualResult || hasSavedTrigger);
        } catch {}
        if (!cancelled) setStatusReady(true);
      } catch {
        if (!cancelled) setStatusReady(true);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // Listen for goal-saved so we update without a full reload.
  useEffect(() => {
    const onGoalSaved = () => setGoalSet(true);
    const onManualCheckCompleted = () => setManualCheckDone(true);
    window.addEventListener("goal-saved", onGoalSaved);
    window.addEventListener(MANUAL_CHECK_COMPLETED_EVENT, onManualCheckCompleted);
    return () => {
      window.removeEventListener("goal-saved", onGoalSaved);
      window.removeEventListener(MANUAL_CHECK_COMPLETED_EVENT, onManualCheckCompleted);
    };
  }, []);

  const dismiss = useCallback(() => {
    if (!userId) return;
    try { localStorage.setItem(hiddenKey(userId), "1"); } catch {}
    setHidden(true);
  }, [userId]);

  const toggleCollapse = useCallback(() => {
    if (!userId) return;
    setCollapsed((prev) => {
      const next = !prev;
      try {
        if (next) localStorage.setItem(collapsedKey(userId), "1");
        else localStorage.removeItem(collapsedKey(userId));
      } catch {}
      return next;
    });
  }, [userId]);

  // Don't render until we know the user + status. Avoids a flash of
  // empty checklist before goal/broker fetches resolve.
  if (!userId || !statusReady) return null;

  const allDone = goalSet && hasRealPortfolio;
  if (hidden || allDone) return null;

  // Account creation is always done (we only render for authenticated users),
  // so it counts toward the total. The manual quick check is shown only while
  // the user is still in sample/no-real-portfolio mode.
  const showQuickCheck = Boolean(!hasRealPortfolio && onOpenQuickCheck);
  const totalCount = showQuickCheck ? 4 : 3;
  const completedCount = 1 + Number(showQuickCheck && manualCheckDone) + Number(goalSet) + Number(hasRealPortfolio);

  // Collapsed pill — small chip at the top of the portfolio screen so
  // the user can return to the checklist without losing screen space.
  if (collapsed) {
    return (
      <div className="welcomeCardPill" role="status" aria-label="Welcome checklist">
        <span className="welcomeCardPillTag">WELCOME</span>
        <span className="welcomeCardPillText">
          Get started — <span className="rd-num">{completedCount}/{totalCount}</span> complete
        </span>
        <button
          className="welcomeCardPillExpand"
          onClick={toggleCollapse}
          aria-label="Expand welcome card"
        >
          ⌄
        </button>
      </div>
    );
  }

  return (
    <div className="welcomeCard" role="region" aria-label="Get started checklist">
      <div className="welcomeCardHeader">
        <div className="welcomeCardTitle">
          <span className="rd-display">Welcome to Dawo</span>
        </div>
        <div className="welcomeCardHeaderActions">
          <button
            className="welcomeCardCollapse"
            onClick={toggleCollapse}
            aria-label="Collapse welcome card"
            title="Collapse"
          >
            ⌃
          </button>
          <button
            className="welcomeCardCollapse"
            onClick={dismiss}
            aria-label="Dismiss welcome card"
            title="Hide permanently"
          >
            ✕
          </button>
        </div>
      </div>
      <div className="welcomeCardSubtitle">
        {hasRealPortfolio
          ? "Set up the rest to unlock Dawo's full analysis."
          : "Sample portfolio mode. Start with rough values, then bring in your holdings when you are ready."}
        <span className="welcomeCardContext">
          Portfolio context: {countryCode} · {displayCurrency} <a href="/settings?section=preferences">Change</a>
        </span>
      </div>
      <ul className="welcomeCardChecklist">
        <li className="welcomeCardItem welcomeCardItemDone">
          <span className="welcomeCardItemCheck" aria-hidden>✓</span>
          <span className="welcomeCardItemLabel">Account created</span>
        </li>
        {showQuickCheck && (
          <Item
            done={manualCheckDone}
            label="Run a big-position check"
            action="Run check →"
            onClick={onOpenQuickCheck ?? (() => undefined)}
          />
        )}
        <Item
          done={goalSet}
          label="Set your investment goal"
          action="Set goal →"
          onClick={onOpenGoalSheet}
        />
        <Item
          done={hasRealPortfolio}
          label="Import your holdings"
          action="Upload CSV →"
          onClick={onOpenCsvImport}
        />
      </ul>
    </div>
  );
}

function Item({
  done,
  label,
  action,
  onClick,
}: {
  done: boolean;
  label: string;
  action: string;
  onClick: () => void;
}) {
  return (
    <li className={`welcomeCardItem ${done ? "welcomeCardItemDone" : ""}`}>
      <span className="welcomeCardItemCheck" aria-hidden>{done ? "✓" : "○"}</span>
      <span className="welcomeCardItemLabel">{label}</span>
      {!done && (
        <button className="welcomeCardItemAction" onClick={onClick}>
          {action}
        </button>
      )}
    </li>
  );
}
