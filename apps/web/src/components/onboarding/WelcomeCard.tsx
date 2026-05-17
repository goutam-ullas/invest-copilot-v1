"use client";

/**
 * WelcomeCard — unified first-run surface for new authenticated users.
 *
 * 2026-05-17. Replaces:
 *   - DemoWelcomeBanner role for non-demo users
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
 *   - Hidden in demo session (the existing DemoWelcomeBanner covers that).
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
import { fetchGoals, brokerConnections } from "@/lib/client";

type WelcomeCardProps = {
  // When true (real CSV/broker import landed), `hasRealPortfolio`
  // flips. Parent drives this via the existing `portfolio-real-imported`
  // event so we don't have to listen for it inside.
  hasRealPortfolio: boolean;
  // Trigger handlers — parent wires these to existing TopNav/SlideOver
  // flows so we reuse the same modals.
  onOpenGoalSheet: () => void;
  onOpenCsvImport: () => void;
  onOpenBrokerConnect: () => void;
};

function hiddenKey(uid: string) { return `dawo_welcome_hidden_${uid}`; }
function collapsedKey(uid: string) { return `dawo_welcome_collapsed_${uid}`; }

export function WelcomeCard({
  hasRealPortfolio,
  onOpenGoalSheet,
  onOpenCsvImport,
  onOpenBrokerConnect,
}: WelcomeCardProps) {
  const [userId, setUserId] = useState<string | null>(null);
  const [hidden, setHidden] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [goalSet, setGoalSet] = useState(false);
  const [brokerConnected, setBrokerConnected] = useState(false);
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
        // Fetch goal + broker status in parallel. Both are best-effort;
        // on failure we treat the item as not-yet-done.
        const [goalsRes, brokersRes] = await Promise.allSettled([
          fetchGoals(),
          brokerConnections(),
        ]);
        if (cancelled) return;
        if (goalsRes.status === "fulfilled") {
          const goals = (goalsRes.value as any)?.goals || [];
          setGoalSet(Array.isArray(goals) && goals.length > 0);
        }
        if (brokersRes.status === "fulfilled") {
          const conns = (brokersRes.value as any)?.connections || [];
          setBrokerConnected(Array.isArray(conns) && conns.length > 0);
        }
        setStatusReady(true);
      } catch {
        if (!cancelled) setStatusReady(true);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // Listen for the same events GoalFormPanel + broker flows already
  // fire so we update without a full reload.
  useEffect(() => {
    const onGoalSaved = () => setGoalSet(true);
    const onBrokerConnected = () => setBrokerConnected(true);
    window.addEventListener("goal-saved", onGoalSaved);
    window.addEventListener("broker-connected", onBrokerConnected);
    return () => {
      window.removeEventListener("goal-saved", onGoalSaved);
      window.removeEventListener("broker-connected", onBrokerConnected);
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

  const allDone = goalSet && hasRealPortfolio && brokerConnected;
  if (hidden || allDone) return null;

  const completedCount =
    Number(goalSet) + Number(hasRealPortfolio) + Number(brokerConnected);

  // Collapsed pill — small chip at the top of the portfolio screen so
  // the user can return to the checklist without losing screen space.
  if (collapsed) {
    return (
      <div className="welcomeCardPill" role="status" aria-label="Welcome checklist">
        <span className="welcomeCardPillTag">WELCOME</span>
        <span className="welcomeCardPillText">
          Get started — {completedCount}/3 complete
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
          <span className="welcomeCardEmoji" aria-hidden>👋</span>
          <span>Welcome to Dawo</span>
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
          : "You're exploring with sample data. Make Dawo yours:"}
      </div>
      <ul className="welcomeCardChecklist">
        <li className="welcomeCardItem welcomeCardItemDone">
          <span className="welcomeCardItemCheck" aria-hidden>✓</span>
          <span className="welcomeCardItemLabel">Account created</span>
        </li>
        <Item
          done={goalSet}
          label="Set your investment goal"
          action="Set goal →"
          onClick={onOpenGoalSheet}
        />
        <Item
          done={hasRealPortfolio}
          label="Import your portfolio"
          action="Upload CSV →"
          onClick={onOpenCsvImport}
        />
        <Item
          done={brokerConnected}
          label="Connect a broker"
          action="Connect →"
          onClick={onOpenBrokerConnect}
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
