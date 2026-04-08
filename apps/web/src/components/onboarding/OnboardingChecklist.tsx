"use client";

import { useState, useEffect, useCallback } from "react";
import { supabase } from "@/lib/supabase";

type Props = {
  /** Whether user has any portfolio positions loaded */
  hasPositions: boolean;
  /** Whether user has an investment goal set */
  hasGoal: boolean;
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
  { key: "goal", label: "Set an investment goal", description: "Tell Dawo what you're optimizing for", icon: "\u{1F3AF}" },
  { key: "portfolio", label: "Import your portfolio", description: "CSV upload or broker connection", icon: "\u{1F4C8}" },
  { key: "chat", label: "Ask Dawo a question", description: "Try: \"Review my portfolio\"", icon: "\u{1F4AC}" },
];

function getKey(uid: string, item: string) {
  return `dawo_checklist_${item}_${uid}`;
}
function getDismissKey(uid: string) {
  return `dawo_checklist_dismissed_${uid}`;
}

export function OnboardingChecklist({
  hasPositions,
  hasGoal,
  chatMessageCount,
  onSetGoal,
  onImportCsv,
  onFocusChat,
  isDemoSession = false,
}: Props) {
  const [uid, setUid] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState(true); // default hidden until we know
  const [done, setDone] = useState<Record<string, boolean>>({ goal: false, portfolio: false, chat: false });

  // Get user ID on mount
  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => {
      const userId = data?.session?.user?.id;
      if (!userId) return;
      setUid(userId);
      // Check if dismissed
      if (localStorage.getItem(getDismissKey(userId))) {
        setDismissed(true);
      } else {
        setDismissed(false);
      }
      // Load completion state from localStorage
      setDone({
        goal: !!localStorage.getItem(getKey(userId, "goal")),
        portfolio: !!localStorage.getItem(getKey(userId, "portfolio")),
        chat: !!localStorage.getItem(getKey(userId, "chat")),
      });
    });
  }, []);

  // Auto-mark items based on live props
  const markDone = useCallback((item: string) => {
    if (!uid) return;
    localStorage.setItem(getKey(uid, item), "1");
    setDone((prev) => ({ ...prev, [item]: true }));
  }, [uid]);

  useEffect(() => {
    if (hasGoal && !done.goal) markDone("goal");
  }, [hasGoal, done.goal, markDone]);

  useEffect(() => {
    if (hasPositions && !done.portfolio) markDone("portfolio");
  }, [hasPositions, done.portfolio, markDone]);

  useEffect(() => {
    if (chatMessageCount > 0 && !done.chat) markDone("chat");
  }, [chatMessageCount, done.chat, markDone]);

  // Listen for portfolio-imported event
  useEffect(() => {
    const handler = () => markDone("portfolio");
    window.addEventListener("portfolio-imported", handler);
    return () => window.removeEventListener("portfolio-imported", handler);
  }, [markDone]);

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
        <span className="onboardChecklistTitle">Get started</span>
        <span className="onboardChecklistProgress">{completedCount} of {ITEMS.length}</span>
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
