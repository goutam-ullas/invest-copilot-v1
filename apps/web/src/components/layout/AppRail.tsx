"use client";

/**
 * AppRail — the logged-in left vertical nav rail (2026-06-16).
 *
 * The single home for all navigation + chrome, replacing the top header AND
 * the chat panel's view-tab row + new-chat/history strip:
 *   • TOP    — brand mark, chat controls (New chat / History), then the full
 *              primary nav (Today / Portfolio / Positions / Ideas / IPOs / Markets).
 *   • BOTTOM — Saved + Workspaces (the "library" pair), running analyses,
 *              notifications, a "+" actions popover (Goal/Import/Connect), and
 *              the account avatar. In a demo session this is Tour / Sign-up / Exit.
 *
 * The rail lives inside `.appLayoutBody` (overflow:hidden), so every menu it
 * opens uses `position: fixed` (`.navRailPopover`, and `railMenu` on the three
 * shared widgets) to escape the clip and open from the bottom-left.
 *
 * Active state tracks `rightView` (the desktop working surface) uniformly —
 * the screen-backed items (Today/Portfolio/Ideas) set rightView too via
 * railNavigate. Desktop-only; hidden ≤768px (mobile keeps TopNav + bottom tabs).
 */

import { useAuth } from "@/providers/AuthProvider";
import { supabase } from "@/lib/supabase";
import React, { useEffect, useRef, useState } from "react";
import type { Screen } from "./AppLayout";
import type { ViewId } from "@/components/views/ViewSelector";
import { VIEW_TITLES } from "@/components/views/viewTitles";
import { RunningAnalysesBadge } from "@/components/notifications/RunningAnalysesBadge";
import { NotificationBell } from "@/components/notifications/NotificationBell";
import { WorkspaceSwitcher } from "./WorkspaceSwitcher";

type Props = {
  screen: Screen;
  rightView?: ViewId;
  onNavigate: (s: Screen) => void;      // railNavigate — sets screen + mirrors to rightView
  onChangeView: (v: ViewId) => void;    // view-only items (no screen equivalent)
  onNewChat?: () => void;
  onToggleSessions?: () => void;
  sessionsOpen?: boolean;
  onGoHome?: () => void;   // the Dawo logo = go to the conversation (focus it)
  onImportCsv?: () => void;
  onConnectBroker?: () => void;
  onSetGoal?: () => void;
  onOpenDemoTour?: () => void;
};

type NavItem = { label: string; view: ViewId; screen?: Screen; icon: React.ReactNode };

const ICON = {
  today: (<><rect x="3" y="4" width="18" height="18" rx="2" /><line x1="16" y1="2" x2="16" y2="6" /><line x1="8" y1="2" x2="8" y2="6" /><line x1="3" y1="10" x2="21" y2="10" /></>),
  portfolio: (<><rect x="2" y="7" width="20" height="14" rx="2" /><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16" /></>),
  positions: (<><line x1="8" y1="6" x2="21" y2="6" /><line x1="8" y1="12" x2="21" y2="12" /><line x1="8" y1="18" x2="21" y2="18" /><line x1="3" y1="6" x2="3.01" y2="6" /><line x1="3" y1="12" x2="3.01" y2="12" /><line x1="3" y1="18" x2="3.01" y2="18" /></>),
  ideas: (<><polyline points="23 6 13.5 15.5 8.5 10.5 1 18" /><polyline points="17 6 23 6 23 12" /></>),
  ipo: (<path d="M12 2.5l2.6 6.3 6.9.6-5.2 4.5 1.6 6.7L12 17.7 6.1 21.1l1.6-6.7L2.5 9.9l6.9-.6z" />),
  markets: (<><line x1="6" y1="20" x2="6" y2="14" /><line x1="12" y1="20" x2="12" y2="4" /><line x1="18" y1="20" x2="18" y2="10" /></>),
  saved: (<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z" />),
};

// Labels from the canonical VIEW_TITLES map (rail owns the icons + screen wiring).
const NAV_ITEMS: NavItem[] = [
  { label: VIEW_TITLES.updates, view: "updates", screen: "updates", icon: ICON.today },
  { label: VIEW_TITLES.portfolio, view: "portfolio", screen: "portfolio", icon: ICON.portfolio },
  { label: VIEW_TITLES.positions, view: "positions", icon: ICON.positions },
  { label: VIEW_TITLES.ideas, view: "ideas", screen: "opportunities", icon: ICON.ideas },
  { label: VIEW_TITLES.ipo, view: "ipo", icon: ICON.ipo },
  { label: VIEW_TITLES.sectors, view: "sectors", icon: ICON.markets },
];

// IA simplification (2026-06-18): the tech-professional persona thinks
// bottom-up (specific names), not IPO-speculation or top-down macro. Under
// NEXT_PUBLIC_SIMPLE_NAV (default on; `=0` reverts to the full 6-tab rail), the
// primary rail keeps Today/Portfolio/Positions/Ideas and demotes IPOs + Markets
// into a "More" popover. All views still route — only the rail rendering changes.
const SIMPLE_NAV = process.env.NEXT_PUBLIC_SIMPLE_NAV !== "0";
const SECONDARY_VIEWS: ViewId[] = ["ipo", "sectors"];
const PRIMARY_NAV = NAV_ITEMS.filter((n) => !SECONDARY_VIEWS.includes(n.view));
const MORE_NAV = NAV_ITEMS.filter((n) => SECONDARY_VIEWS.includes(n.view));

function RailIcon({ children }: { children: React.ReactNode }) {
  return (
    <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      {children}
    </svg>
  );
}

export function AppRail({ screen, rightView, onNavigate, onChangeView, onNewChat, onToggleSessions, sessionsOpen, onGoHome, onImportCsv, onConnectBroker, onSetGoal, onOpenDemoTour }: Props) {
  const { email, planTier, isDemoSession, endDemoSession } = useAuth();
  const [menu, setMenu] = useState<null | "actions" | "account" | "more">(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const initials = email ? email.slice(0, 2).toUpperCase() : "?";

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

  const selectNav = (item: NavItem) => {
    if (item.screen) onNavigate(item.screen);
    else onChangeView(item.view);
  };

  return (
    <nav className="navRail" ref={rootRef} aria-label="Primary">
      <div className="navRailTop">
        {/* Brand mark = the conversation home (Dawo). Clicking it goes to / focuses Dawo. */}
        <button type="button" className="navRailLogo" onClick={onGoHome || (() => onNavigate("portfolio"))} title="Dawo" aria-label="Go to Dawo">
          <span className="navRailWordmark">Dawo</span>
        </button>

        {/* Conversation controls — New + History (no "chat"; this surface IS Dawo) */}
        {(onNewChat || onToggleSessions) && (
          <div className="navRailGroup">
            {onNewChat && (
              <button type="button" className="navRailBtn" onClick={onNewChat} title="New conversation" aria-label="New conversation">
                <RailIcon><line x1="12" y1="5" x2="12" y2="19" /><line x1="5" y1="12" x2="19" y2="12" /></RailIcon>
                <span className="navRailLabel">New</span>
              </button>
            )}
            {onToggleSessions && (
              <button type="button" className={`navRailBtn${sessionsOpen ? " navRailBtnActive" : ""}`} onClick={onToggleSessions} title={sessionsOpen ? "Back to Dawo" : "Conversation history"} aria-label="Conversation history">
                <RailIcon><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" /><line x1="9" y1="10" x2="15" y2="10" /></RailIcon>
                <span className="navRailLabel">History</span>
              </button>
            )}
          </div>
        )}

        <div className="navRailDivider" />

        {/* Primary navigation (SIMPLE_NAV trims IPOs + Markets → "More" below) */}
        {(SIMPLE_NAV ? PRIMARY_NAV : NAV_ITEMS).map((item) => {
          const active = rightView === item.view;
          return (
            <button
              key={item.view}
              type="button"
              className={`navRailBtn${active ? " navRailBtnActive" : ""}`}
              onClick={() => selectNav(item)}
              title={item.label}
              aria-current={active ? "page" : undefined}
            >
              <RailIcon>{item.icon}</RailIcon>
              <span className="navRailLabel">{item.label}</span>
            </button>
          );
        })}
      </div>

      <div className="navRailBottom">
        {isDemoSession ? (
          <>
            {onOpenDemoTour && (
              <button type="button" className="navRailBtn" onClick={onOpenDemoTour} title="What can I do in this demo?" aria-label="Demo tour">
                <RailIcon><circle cx="12" cy="12" r="10" /><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" /><line x1="12" y1="17" x2="12.01" y2="17" /></RailIcon>
                <span className="navRailLabel">Tour</span>
              </button>
            )}
            <RunningAnalysesBadge railMenu />
            <a href="/signup" className="navRailBtn" title="Create a free account" aria-label="Sign up free" style={{ color: "var(--accent)", textDecoration: "none" }}>
              <RailIcon><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><line x1="19" y1="8" x2="19" y2="14" /><line x1="22" y1="11" x2="16" y2="11" /></RailIcon>
              <span className="navRailLabel">Sign up</span>
            </a>
            <button type="button" className="navRailBtn" onClick={handleExitDemo} title="Exit demo" aria-label="Exit demo">
              <RailIcon><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><polyline points="16 17 21 12 16 7" /><line x1="21" y1="12" x2="9" y2="12" /></RailIcon>
              <span className="navRailLabel">Exit</span>
            </button>
          </>
        ) : (
          <>
            {/* Saved + Workspaces — the "library" pair */}
            <button
              type="button"
              className={`navRailBtn${rightView === "saved" ? " navRailBtnActive" : ""}`}
              onClick={() => onChangeView("saved")}
              title={VIEW_TITLES.saved}
              aria-current={rightView === "saved" ? "page" : undefined}
            >
              <RailIcon>{ICON.saved}</RailIcon>
              <span className="navRailLabel">{VIEW_TITLES.saved}</span>
            </button>

            {/* More — the demoted secondary views (IPOs / Markets) under
                SIMPLE_NAV. Popover opens bottom-left like the other rail menus. */}
            {SIMPLE_NAV && (
              <>
                <button
                  type="button"
                  className={`navRailBtn${(menu === "more" || (rightView && SECONDARY_VIEWS.includes(rightView))) ? " navRailBtnActive" : ""}`}
                  onClick={() => setMenu((m) => (m === "more" ? null : "more"))}
                  title="More"
                  aria-label="More"
                  aria-expanded={menu === "more"}
                >
                  <RailIcon><circle cx="5" cy="12" r="1.6" /><circle cx="12" cy="12" r="1.6" /><circle cx="19" cy="12" r="1.6" /></RailIcon>
                  <span className="navRailLabel">More</span>
                </button>
                {menu === "more" && (
                  <div className="navRailPopover" role="menu">
                    {MORE_NAV.map((item) => (
                      <button
                        key={item.view}
                        type="button"
                        className="navRailPopoverItem"
                        role="menuitem"
                        onClick={() => { setMenu(null); selectNav(item); }}
                      >
                        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">{item.icon}</svg>
                        {item.label}
                      </button>
                    ))}
                  </div>
                )}
              </>
            )}

            <WorkspaceSwitcher railMenu hideWhenEmpty={SIMPLE_NAV} />

            <div className="navRailDivider" />

            <RunningAnalysesBadge railMenu />
            <NotificationBell railMenu />

            {(onSetGoal || onImportCsv || onConnectBroker) && (
              <button
                type="button"
                className={`navRailBtn${menu === "actions" ? " navRailBtnActive" : ""}`}
                onClick={() => setMenu((m) => (m === "actions" ? null : "actions"))}
                title="Quick actions"
                aria-label="Quick actions"
                aria-expanded={menu === "actions"}
              >
                <RailIcon><line x1="12" y1="5" x2="12" y2="19" /><line x1="5" y1="12" x2="19" y2="12" /></RailIcon>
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
