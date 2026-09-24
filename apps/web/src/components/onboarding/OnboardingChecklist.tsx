"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { supabase } from "@/lib/supabase";
import { fetchGoals, portfolioPositions, updatePreferences } from "@/lib/client";
import { MANUAL_CHECK_COMPLETED_EVENT } from "@/lib/manualConcentration";

type Props = {
  /** Number of chat messages sent this session */
  chatMessageCount: number;
  /** Callbacks to trigger actions */
  onSetGoal: () => void;
  onImportCsv: () => void;
  onFocusChat: () => void;
  /** Is demo session (don't show checklist) */
  isDemoSession?: boolean;
};

type CheckItem = {
  key: string;
  label: string;
  description: string;
  icon: string;
};

const ITEMS: CheckItem[] = [
  { key: "portfolio", label: "Run exposure check", description: "Manual entry, CSV, screenshot, or read-only broker", icon: "1" },
  { key: "goal", label: "Choose a target", description: "Set a target mix or single-company limit", icon: "2" },
  { key: "chat", label: "Ask the decision question", description: "Try: \"What would cutting my largest position cost?\"", icon: "3" },
];

function getKey(uid: string, item: string) {
  return `dawo_checklist_${item}_${uid}`;
}
function getDismissKey(uid: string) {
  return `dawo_checklist_dismissed_${uid}`;
}

export function OnboardingChecklist({
  chatMessageCount,
  onSetGoal,
  onImportCsv,
  onFocusChat,
  isDemoSession = false,
}: Props) {
  const [uid, setUid] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState(true); // default hidden until we know
  const [done, setDone] = useState<Record<string, boolean>>({ goal: false, portfolio: false, chat: false });

  // Get user ID on mount + detect existing state
  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      const userId = data?.session?.user?.id;
      if (!userId) return;
      setUid(userId);

      // Check if dismissed
      if (localStorage.getItem(getDismissKey(userId))) {
        setDismissed(true);
        return; // No need to load state if dismissed
      }
      setDismissed(false);

      // Load completion state from localStorage
      const savedDone = {
        goal: !!localStorage.getItem(getKey(userId, "goal")),
        portfolio: !!localStorage.getItem(getKey(userId, "portfolio")),
        chat: !!localStorage.getItem(getKey(userId, "chat")),
      };
      setDone(savedDone);

      // Detect pre-existing goals and positions from the backend
      if (!savedDone.goal) {
        fetchGoals().then((res) => {
          const goals = res?.goals;
          if (goals && goals.length > 0) {
            localStorage.setItem(getKey(userId, "goal"), "1");
            setDone((prev) => ({ ...prev, goal: true }));
          }
        }).catch(() => {});
      }
      if (!savedDone.portfolio) {
        portfolioPositions().then((res) => {
          if (res?.positions && res.positions.length > 0) {
            localStorage.setItem(getKey(userId, "portfolio"), "1");
            setDone((prev) => ({ ...prev, portfolio: true }));
          }
        }).catch(() => {});
      }
    });
  }, []);

  // Mark item as done
  const markDone = useCallback((item: string) => {
    if (!uid) return;
    localStorage.setItem(getKey(uid, item), "1");
    setDone((prev) => ({ ...prev, [item]: true }));
  }, [uid]);

  // Auto-mark chat when user sends a message
  useEffect(() => {
    if (chatMessageCount > 0 && !done.chat) markDone("chat");
  }, [chatMessageCount, done.chat, markDone]);

  // Listen for goal-saved and portfolio-imported events
  useEffect(() => {
    const onGoal = () => markDone("goal");
    const onPortfolio = () => markDone("portfolio");
    window.addEventListener("goal-saved", onGoal);
    window.addEventListener("portfolio-imported", onPortfolio);
    window.addEventListener(MANUAL_CHECK_COMPLETED_EVENT, onPortfolio);
    return () => {
      window.removeEventListener("goal-saved", onGoal);
      window.removeEventListener("portfolio-imported", onPortfolio);
      window.removeEventListener(MANUAL_CHECK_COMPLETED_EVENT, onPortfolio);
    };
  }, [markDone]);

  // When all steps are done, persist onboarding_done to backend as safety net
  const persistedRef = useRef(false);
  useEffect(() => {
    if (!uid || persistedRef.current) return;
    const allDone = done.goal && done.portfolio && done.chat;
    if (allDone) {
      persistedRef.current = true;
      try { localStorage.setItem(`onboarding_done_${uid}`, "1"); } catch {}
      updatePreferences({ onboarding_done: true }).catch(() => {});
    }
  }, [done, uid]);

  // Don't show for demo, dismissed, or no uid
  if (isDemoSession || dismissed || !uid) return null;

  const completedCount = Object.values(done).filter(Boolean).length;

  // Auto-dismiss when all done
  if (completedCount === ITEMS.length) return null;

  const handleClick = (key: string) => {
    if (key === "goal") onSetGoal();
    else if (key === "portfolio") onImportCsv();
    else if (key === "chat") onFocusChat();
  };

  const handleDismiss = () => {
    if (uid) localStorage.setItem(getDismissKey(uid), "1");
    setDismissed(true);
  };

  return (
    <div className="onboardChecklist">
      <div className="onboardChecklistHeader">
        <span className="onboardChecklistTitle rd-display">Run the first check</span>
        <span className="onboardChecklistProgress rd-num">{completedCount} of {ITEMS.length}</span>
        <button className="onboardChecklistDismiss" onClick={handleDismiss} title="Dismiss">✕</button>
      </div>
      {ITEMS.map((item) => (
        <button
          key={item.key}
          className={`onboardChecklistItem ${done[item.key] ? "onboardChecklistDone" : ""}`}
          onClick={() => !done[item.key] && handleClick(item.key)}
          disabled={done[item.key]}
        >
          <span className="onboardChecklistIcon">
            {done[item.key] ? "\u2713" : item.icon}
          </span>
          <span className="onboardChecklistLabel">
            {item.label}
            <span className="onboardChecklistDesc">{item.description}</span>
          </span>
        </button>
      ))}
    </div>
  );
}
