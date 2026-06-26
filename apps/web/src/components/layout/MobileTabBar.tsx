"use client";

import { useChat } from "@/providers/ChatProvider";
import { trackEvent } from "@/providers/PostHogProvider";
import { getEntrySource } from "@/lib/useEntrySource";

export function MobileTabBar() {
  const { artifact, setArtifact, chatDrawerOpen, toggleChatDrawer } = useChat();
  const active = artifact?.type || "";

  // 2026-05-18 — Pulse tab now navigates to the dedicated #updates screen
  // instead of opening the DailyBriefCard artifact. Same source data;
  // unified surface across desktop + mobile.
  const isUpdatesActive =
    typeof window !== "undefined" &&
    window.location.hash === "#updates" &&
    !chatDrawerOpen;

  return (
    <div className="mobileTabBar">
      <button
        className={`mobileTab ${active === "portfolio_summary" && !chatDrawerOpen ? "mobileTabActive" : ""}`}
        onClick={() => {
          setArtifact({ type: "portfolio_summary" });
          if (chatDrawerOpen) toggleChatDrawer();
        }}
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 12V7H5a2 2 0 0 1 0-4h14v4" /><path d="M3 5v14a2 2 0 0 0 2 2h16v-5" /><path d="M18 12a2 2 0 0 0 0 4h4v-4Z" />
        </svg>
        <span>Portfolio</span>
      </button>
      <button
        className={`mobileTab ${isUpdatesActive ? "mobileTabActive" : ""}`}
        onClick={() => {
          trackEvent("updates_visited", { route_source: "mobile_tab", entry_source: getEntrySource() });
          try { window.location.hash = "updates"; } catch { /* noop */ }
          if (chatDrawerOpen) toggleChatDrawer();
        }}
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><polyline points="14 2 14 8 20 8" /><line x1="16" y1="13" x2="8" y2="13" /><line x1="16" y1="17" x2="8" y2="17" />
        </svg>
        <span>Updates</span>
      </button>
      <button
        className={`mobileTab ${active === "portfolio_review" && !chatDrawerOpen ? "mobileTabActive" : ""}`}
        onClick={() => {
          setArtifact({ type: "portfolio_review" });
          if (chatDrawerOpen) toggleChatDrawer();
        }}
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
        </svg>
        <span>Review</span>
      </button>
      <button
        className={`mobileTab ${chatDrawerOpen ? "mobileTabActive" : ""}`}
        onClick={toggleChatDrawer}
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
        <span>Chat</span>
      </button>
    </div>
  );
}
