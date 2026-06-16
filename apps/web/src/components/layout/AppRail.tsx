"use client";

/**
 * AppRail — the logged-in left vertical nav rail (2026-06-16).
 *
 * Replaces the top header (TopNav) on desktop with a thin 48px icon rail:
 *   • TOP cluster    — brand mark + primary nav (Today / Portfolio / Ideas)
 *   • BOTTOM cluster — running-analyses, notifications, workspaces, a "+"
 *                      actions popover (Goal/Import/Connect), and the account
 *                      avatar menu. In a demo session this becomes Tour /
 *                      Sign-up / Exit-demo (mirrors TopNav's demo branch).
 *
 * The rail lives inside `.appLayoutBody` (overflow:hidden), so EVERY menu it
 * opens uses `position: fixed` (the `.navRailPopover` class, and `railMenu`
 * on the three shared widgets) to escape the clip and open from the
 * bottom-left, just right of the rail.
 *
 * Desktop-only — hidden ≤768px via CSS; mobile keeps TopNav + the bottom tab
 * bar untouched. Reuses the existing `.navRail*` CSS + TopNav's SVGs/menu.
 */

import { useAuth } from "@/providers/AuthProvider";
import { supabase } from "@/lib/supabase";
import React, { useEffect, useRef, useState } from "react";
import type { Screen } from "./AppLayout";
import { RunningAnalysesBadge } from "@/components/notifications/RunningAnalysesBadge";
import { NotificationBell } from "@/components/notifications/NotificationBell";
import { WorkspaceSwitcher } from "./WorkspaceSwitcher";

type Props = {
  screen: Screen;
  onNavigate: (s: Screen) => void;
  onImportCsv?: () => void;
  onConnectBroker?: () => void;
  onSetGoal?: () => void;
  onOpenDemoTour?: () => void;
};

const NAV_ITEMS: { key: Screen; label: string; icon: React.ReactNode }[] = [
  {
    key: "updates",
    label: "Today",
    icon: (
      <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="4" width="18" height="18" rx="2" />
        <line x1="16" y1="2" x2="16" y2="6" /><line x1="8" y1="2" x2="8" y2="6" /><line x1="3" y1="10" x2="21" y2="10" />
      </svg>
    ),
  },
  {
    key: "portfolio",
    label: "Portfolio",
    icon: (
      <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <rect x="2" y="7" width="20" height="14" rx="2" />
        <path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16" />
      </svg>
    ),
  },
  {
    key: "opportunities",
    label: "Ideas",
    icon: (
      <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <polyline points="23 6 13.5 15.5 8.5 10.5 1 18" />
        <polyline points="17 6 23 6 23 12" />
      </svg>
    ),
  },
];

export function AppRail({ screen, onNavigate, onImportCsv, onConnectBroker, onSetGoal, onOpenDemoTour }: Props) {
  const { email, planTier, isDemoSession, endDemoSession } = useAuth();
  const [menu, setMenu] = useState<null | "actions" | "account">(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const initials = email ? email.slice(0, 2).toUpperCase() : "?";

  // Close my popovers on outside click/touch. The fixed-position popovers are
  // still DOM descendants of `rootRef`, so clicks inside them don't close.
  useEffect(() => {
    if (!menu) return;
    const handler = (e: MouseEvent | TouchEvent) => {
      const t = e.target as Node | null;
      if (t && rootRef.current && !rootRef.current.contains(t)) setMenu(null);
    };
    document.addEventListener("mousedown", handler);
    document.addEventListener("touchstart", handler);
    return () => {
      document.removeEventListener("mousedown", handler);
      document.removeEventListener("touchstart", handler);
    };
  }, [menu]);

  const handleExitDemo = () => {
    endDemoSession();
    window.location.href = "/";
  };

  return (
    <nav className="navRail" ref={rootRef} aria-label="Primary">
      <div className="navRailTop">
        {/* Brand mark */}
        <button
          type="button"
          className="navRailLogo"
          onClick={() => onNavigate("portfolio")}
          title="Dawo"
          aria-label="Dawo home"
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/logo-mark.png" alt="" />
        </button>

        {/* Primary nav */}
        {NAV_ITEMS.map((item) => (
          <button
            key={item.key}
            type="button"
            className={`navRailBtn${screen === item.key ? " navRailBtnActive" : ""}`}
            onClick={() => onNavigate(item.key)}
            title={item.label}
            aria-current={screen === item.key ? "page" : undefined}
          >
            {item.icon}
            <span className="navRailLabel">{item.label}</span>
          </button>
        ))}
      </div>

      <div className="navRailBottom">
        {isDemoSession ? (
          <>
            {onOpenDemoTour && (
              <button type="button" className="navRailBtn" onClick={onOpenDemoTour} title="What can I do in this demo?" aria-label="Demo tour">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="10" /><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" /><line x1="12" y1="17" x2="12.01" y2="17" />
                </svg>
                <span className="navRailLabel">Tour</span>
              </button>
            )}
            <RunningAnalysesBadge railMenu />
            <a href="/signup" className="navRailBtn" title="Create a free account" aria-label="Sign up free" style={{ color: "var(--accent)", textDecoration: "none" }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><line x1="19" y1="8" x2="19" y2="14" /><line x1="22" y1="11" x2="16" y2="11" />
              </svg>
              <span className="navRailLabel">Sign up</span>
            </a>
            <button type="button" className="navRailBtn" onClick={handleExitDemo} title="Exit demo" aria-label="Exit demo">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><polyline points="16 17 21 12 16 7" /><line x1="21" y1="12" x2="9" y2="12" />
              </svg>
              <span className="navRailLabel">Exit</span>
            </button>
          </>
        ) : (
          <>
            <RunningAnalysesBadge railMenu />
            <NotificationBell railMenu />
            <WorkspaceSwitcher railMenu />

            {/* "+" actions popover — Goal / Import / Connect */}
            {(onSetGoal || onImportCsv || onConnectBroker) && (
              <button
                type="button"
                className={`navRailBtn${menu === "actions" ? " navRailBtnActive" : ""}`}
                onClick={() => setMenu((m) => (m === "actions" ? null : "actions"))}
                title="Quick actions"
                aria-label="Quick actions"
                aria-expanded={menu === "actions"}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <line x1="12" y1="5" x2="12" y2="19" /><line x1="5" y1="12" x2="19" y2="12" />
                </svg>
                <span className="navRailLabel">Add</span>
              </button>
            )}
            {menu === "actions" && (
              <div className="navRailPopover" role="menu">
                {onSetGoal && (
                  <button type="button" className="navRailPopoverItem" role="menuitem" onClick={() => { setMenu(null); onSetGoal(); }}>
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="10" /><circle cx="12" cy="12" r="6" /><circle cx="12" cy="12" r="2" /></svg>
                    Set a goal
                  </button>
                )}
                {onImportCsv && (
                  <button type="button" className="navRailPopoverItem" role="menuitem" onClick={() => { setMenu(null); onImportCsv(); }}>
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><polyline points="17 8 12 3 7 8" /><line x1="12" y1="3" x2="12" y2="15" /></svg>
                    Import CSV
                  </button>
                )}
                {onConnectBroker && (
                  <button type="button" className="navRailPopoverItem" role="menuitem" onClick={() => { setMenu(null); onConnectBroker(); }}>
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" /><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" /></svg>
                    Connect broker
                  </button>
                )}
              </div>
            )}

            {/* Account avatar + menu */}
            <button
              type="button"
              className="navRailAvatar"
              onClick={() => setMenu((m) => (m === "account" ? null : "account"))}
              title={email || "Account"}
              aria-label="Account menu"
              aria-expanded={menu === "account"}
            >
              {initials}
              {planTier && planTier !== "starter" && <span className="navRailProDot" aria-hidden />}
            </button>
            {menu === "account" && (
              <div className="navRailPopover" role="menu">
                <div className="navRailPopoverEmail">{email}{planTier && planTier !== "starter" ? " · PRO" : ""}</div>
                <a href="/settings" className="navRailPopoverItem" role="menuitem">
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" /></svg>
                  Settings
                </a>
                <button type="button" className="navRailPopoverItem" role="menuitem" onClick={() => supabase.auth.signOut().then(() => window.location.reload())}>
                  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><polyline points="16 17 21 12 16 7" /><line x1="21" y1="12" x2="9" y2="12" /></svg>
                  Sign out
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </nav>
  );
}
