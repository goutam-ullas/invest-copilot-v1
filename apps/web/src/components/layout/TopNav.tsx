"use client";

import { useAuth } from "@/providers/AuthProvider";
import { supabase } from "@/lib/supabase";
import { useState, useEffect, useRef } from "react";
import type { Screen } from "./AppLayout";
import { RunningAnalysesBadge } from "@/components/notifications/RunningAnalysesBadge";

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
  // 2026-05-20 — Updates tab hidden from nav pending redesign. The
  // UpdatesScreen component + #updates hash still resolve (legacy
  // links / mobile shortcuts), but no nav entry surfaces it.
  // 2026-05-19 — Portfolio + Analysis merged into a single unified
  // diagnostic surface. Analysis content (Performance / Exposure /
  // Risk / Findings) now lives inside Portfolio. `#analysis` aliases
  // to `#portfolio` in hashRoute for legacy URLs.
  { key: "portfolio", label: "Portfolio" },
  // 2026-05-19 — Opportunities promoted from buried sub-sections in
  // Portfolio + Analysis to a first-class top-level tab.
  // 2026-05-31 — Research tab retired: its ideas feed duplicated
  // Opportunities, its holdings-with-verdict view already lives in the
  // Portfolio holdings table, and its Watchlist + Macro sub-tabs were
  // folded into Opportunities (Saved segment + Market-backdrop section).
  // `#research`/`#research/*` alias to Opportunities in hashRoute.
  { key: "opportunities", label: "Opportunities" },
];

export function TopNav({ screen, onNavigate, copilotOpen, onToggleCopilot, onImportCsv, onConnectBroker, onSetGoal, onOpenDemoTour }: Props) {
  const { email, planTier, isDemoSession, endDemoSession } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuContainerRef = useRef<HTMLDivElement | null>(null);
  const initials = email
    ? email.slice(0, 2).toUpperCase()
    : "?";

  // 2026-05-20 — Updates unread-count polling retired alongside the
  // hidden Updates tab. Restore both when the Updates surface returns.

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
        {NAV_ITEMS.map((item) => (
          <button
            key={item.key}
            className={`topNavLink ${screen === item.key ? "topNavLinkActive" : ""}`}
            onClick={() => onNavigate(item.key)}
          >
            {item.label}
          </button>
        ))}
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
            {/* 2026-05-20 Phase C.1 — also surface running analyses
                in the demo session so the same UX works during the
                tour. */}
            <RunningAnalysesBadge />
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
            {/* 2026-05-20 Phase C.1 — surfaces in-flight LA runs so
                the user sees their click is being worked on even
                after navigating away. Hidden when 0 runs are active. */}
            <RunningAnalysesBadge />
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
