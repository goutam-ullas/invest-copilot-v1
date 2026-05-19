"use client";

import { useAuth } from "@/providers/AuthProvider";
import { supabase } from "@/lib/supabase";
import { useState, useEffect, useRef } from "react";
import { getInsightsUnreadCount } from "@/lib/client";
import type { Screen } from "./AppLayout";

type Props = {
  screen: Screen;
  onNavigate: (s: Screen) => void;
  copilotOpen: boolean;
  onToggleCopilot: () => void;
  onImportCsv?: () => void;
  onConnectBroker?: () => void;
  onSetGoal?: () => void;
  /** Phase D1 iteration 6 (2026-05-15) — when set, renders a "?"
   *  button alongside the "Exit demo" CTA that reopens the demo
   *  tour modal. AppLayout passes this only while isDemoSession is
   *  true so the button stays demo-scoped. */
  onOpenDemoTour?: () => void;
};

const NAV_ITEMS: { key: Screen; label: string }[] = [
  // 2026-05-18 — "Updates" is the new front door for the daily insights feed
  // (was buried inside Analysis). Placed first so it's the leftmost tab.
  { key: "updates", label: "Updates" },
  // 2026-05-19 — Portfolio + Analysis merged into a single unified
  // diagnostic surface. Analysis content (Performance / Exposure /
  // Risk / Findings) now lives inside Portfolio. `#analysis` aliases
  // to `#portfolio` in hashRoute for legacy URLs.
  { key: "portfolio", label: "Portfolio" },
  // 2026-05-19 — Opportunities promoted from buried sub-sections in
  // Portfolio + Analysis to a first-class top-level tab. Sits before
  // Research because the natural reading flow is curated-feed first
  // ("what should I look at"), freeform exploration second ("tell me
  // more about NVDA").
  { key: "opportunities", label: "Opportunities" },
  { key: "research", label: "Research" },
];

export function TopNav({ screen, onNavigate, copilotOpen, onToggleCopilot, onImportCsv, onConnectBroker, onSetGoal, onOpenDemoTour }: Props) {
  const { email, planTier, isDemoSession, endDemoSession } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuContainerRef = useRef<HTMLDivElement | null>(null);
  const initials = email
    ? email.slice(0, 2).toUpperCase()
    : "?";

  // 2026-05-18 — unread badge on the Updates tab. Polls /unread-count
  // every 60s. Also subscribes to the `dawo:insight-viewed` window
  // event dispatched by UpdatesScreen on view, so the badge decrements
  // optimistically without waiting for the next poll.
  const [unreadCount, setUnreadCount] = useState<number>(0);
  useEffect(() => {
    let cancelled = false;
    const tick = async () => {
      try {
        const r = await getInsightsUnreadCount();
        if (!cancelled && r) setUnreadCount(r.count || 0);
      } catch { /* best-effort */ }
    };
    tick();
    const t = setInterval(tick, 60_000);
    const onViewed = () => setUnreadCount((c) => Math.max(0, c - 1));
    window.addEventListener("dawo:insight-viewed", onViewed);
    return () => {
      cancelled = true;
      clearInterval(t);
      window.removeEventListener("dawo:insight-viewed", onViewed);
    };
  }, []);

  // Close menu on outside click/touch — replaces the desktop-only onMouseLeave pattern
  // so the menu is reachable + dismissable on touch devices.
  useEffect(() => {
    if (!menuOpen) return;
    const handler = (e: MouseEvent | TouchEvent) => {
      const target = e.target as Node | null;
      if (target && menuContainerRef.current && !menuContainerRef.current.contains(target)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    document.addEventListener("touchstart", handler);
    return () => {
      document.removeEventListener("mousedown", handler);
      document.removeEventListener("touchstart", handler);
    };
  }, [menuOpen]);

  const handleExitDemo = () => {
    endDemoSession();
    window.location.href = "/";
  };

  return (
    <header className="topNav">
      <div className="topNavLeft">
        <span className="topNavLogo" onClick={isDemoSession ? handleExitDemo : () => onNavigate("portfolio")} title={isDemoSession ? "Exit demo" : "Dawo"}>
          Dawo
        </span>
        {planTier && planTier !== "starter" && !isDemoSession && (
          <span className="topNavBadge">PRO</span>
        )}
        {isDemoSession && (
          <span className="topNavDemoBadge">DEMO</span>
        )}
      </div>

      <nav className="topNavLinks">
        {NAV_ITEMS.map((item) => {
          const showBadge = item.key === "updates" && unreadCount > 0;
          return (
            <button
              key={item.key}
              className={`topNavLink ${screen === item.key ? "topNavLinkActive" : ""}`}
              onClick={() => onNavigate(item.key)}
              style={{ position: "relative" }}
            >
              {item.label}
              {showBadge && (
                <span
                  aria-label={`${unreadCount} unread updates`}
                  style={{
                    marginLeft: 6,
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: "center",
                    minWidth: 18,
                    height: 18,
                    padding: "0 5px",
                    fontSize: "0.65rem",
                    fontWeight: 700,
                    color: "#fff",
                    background: "rgba(239,68,68,0.95)",
                    borderRadius: 9,
                    lineHeight: 1,
                  }}
                >
                  {unreadCount > 99 ? "99+" : unreadCount}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <div className="topNavRight">
        {isDemoSession ? (
          <>
            {/* Phase D1 iteration 6 — persistent demo-tour re-entry.
                Stays available throughout the demo session so users
                who dismissed the welcome banner can re-open the
                tour modal anytime. Sized + styled to match the
                Exit-demo button next to it. */}
            {onOpenDemoTour && (
              <button
                type="button"
                onClick={onOpenDemoTour}
                className="topNavExitDemoBtn"
                aria-label="Show demo tour"
                title="What can I do in this demo?"
                style={{ paddingLeft: 10, paddingRight: 10 }}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="10" />
                  <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
                  <line x1="12" y1="17" x2="12.01" y2="17" />
                </svg>
                Tour
              </button>
            )}
            <a href="/login" onClick={() => endDemoSession()} className="topNavSignupBtn">Sign up free</a>
            <button className="topNavExitDemoBtn" onClick={handleExitDemo}>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>
              </svg>
              Exit demo
            </button>
          </>
        ) : (
          <>
            {onSetGoal && (
              <button className="topNavActionBtn" onClick={onSetGoal} title="Set an investment goal">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>
                </svg>
                <span className="topNavActionLabel">Goal</span>
              </button>
            )}
            {onImportCsv && (
              <button className="topNavActionBtn" onClick={onImportCsv} title="Import portfolio CSV">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>
                </svg>
                <span className="topNavActionLabel">Import</span>
              </button>
            )}
            {onConnectBroker && (
              <button className="topNavActionBtn" onClick={onConnectBroker} title="Connect brokerage account">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>
                  <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>
                </svg>
                <span className="topNavActionLabel">Connect</span>
              </button>
            )}
          </>
        )}

        <button
          className="topNavCopilotBtn"
          onClick={onToggleCopilot}
          aria-label={copilotOpen ? "Hide Ask Dawo" : "Ask Dawo"}
          title={copilotOpen ? "Hide Ask Dawo" : "Ask Dawo"}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
          </svg>
        </button>

        {!isDemoSession && (
          <div ref={menuContainerRef} style={{ position: "relative", display: "inline-block" }}>
            <div className="topNavAvatar" onClick={() => setMenuOpen((p) => !p)}>
              {initials}
            </div>

            {menuOpen && (
              <div className="topNavMenu">
                <div className="topNavMenuEmail">{email}</div>
                <a href="/settings" className="topNavMenuItem">Settings</a>
                <button className="topNavMenuItem" onClick={() => supabase.auth.signOut().then(() => window.location.reload())}>Sign out</button>
              </div>
            )}
          </div>
        )}
      </div>
    </header>
  );
}
