"use client";

/**
 * AppRail — the logged-in left vertical nav rail (2026-06-16).
 *
 * The single home for all navigation + chrome, replacing the top header AND
 * the chat panel's view-tab row + new-chat/history strip:
 *   • TOP    — brand mark, chat controls (New chat / History), then the full
 *              primary nav (Portfolio / Decisions / Research / Watch).
 *   • BOTTOM — Workspaces, running analyses, notifications, a "+" actions
 *              popover (Goal/Import/Connect), and the account avatar. In a
 *              demo session this is Sign-up / Exit.
 *
 * The rail lives inside `.appLayoutBody` (overflow:hidden), so every menu it
 * opens uses `position: fixed` (`.navRailPopover`, and `railMenu` on the three
 * shared widgets) to escape the clip and open from the bottom-left.
 *
 * Active state tracks `rightView` (the desktop working surface) uniformly.
 * Desktop-only; hidden ≤768px (mobile keeps TopNav + bottom tabs).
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
import { Icon, type IconName } from "@/components/ui/Icon";
import { useRedesign } from "@/lib/useRedesign";
import { captureDemoHandoff } from "@/lib/demoHandoff";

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
};

type NavItem = { label: string; view: ViewId; screen?: Screen; icon: IconName };

// Semantic nav glyphs → the shared Icon map (lucide). Was hand-rolled inline SVG.
const ICON = {
  today: "today",
  portfolio: "portfolio",
  positions: "positions",
  ideas: "ideas",
  themes: "themes",
  plan: "plan",
  ipo: "ipo",
  watch: "watch",
  saved: "saved",
  deploy: "deploy",
} satisfies Record<string, IconName>;

// Labels from the canonical VIEW_TITLES map (rail owns the icons + screen wiring).
// Ordered as the sentence this product tells: what you own, what decision is
// active, what research informs it, and what Dawo is watching next. The daily
// updates route still exists for notifications and deep links, but it is not a
// primary tab.
const NAV_ITEMS: NavItem[] = [
  { label: VIEW_TITLES.portfolio, view: "portfolio", screen: "portfolio", icon: ICON.portfolio },
  // Transition is the research surface: frontiers, what each has lived
  // through, and the path to one you choose.
  { label: VIEW_TITLES.plan, view: "plan", screen: "strategy", icon: ICON.plan },
  // Ideas carries themes inside it rather than beside it — "what themes are
  // running" and "what names are interesting" are one question asked twice.
  { label: VIEW_TITLES.ideas, view: "ideas", screen: "opportunities", icon: ICON.ideas },
  // Watch is the user's saved decisions, triggers and reads — not a library
  // drawer. It belongs in the product spine because "what to watch next" is
  // part of the promise.
  { label: VIEW_TITLES.saved, view: "saved", screen: "opportunities", icon: ICON.watch },
];

function RailIcon({ name }: { name: IconName }) {
  return <Icon name={name} size={19} />;
}

export function AppRail({ screen, rightView, onNavigate, onChangeView, onNewChat, onToggleSessions, sessionsOpen, onGoHome, onImportCsv, onConnectBroker, onSetGoal }: Props) {
  const rd = useRedesign();
  const { email, planTier, isDemoSession, endDemoSession } = useAuth();
  const [menu, setMenu] = useState<null | "actions" | "account" | "more">(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const initials = email ? email.slice(0, 2).toUpperCase() : "?";
  // Rail order: Portfolio · Decisions · Research · Watch. Sectors, Themes,
  // IPOs and Macro are segments inside Research rather than rail items of
  // their own.
  const railItems: NavItem[] = [...NAV_ITEMS];
  const moreItems: NavItem[] = [];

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
  };

  const selectNav = (item: NavItem) => {
    if (item.screen) onNavigate(item.screen);
    if (!item.screen || item.view === "saved") onChangeView(item.view);
  };

  return (
    <nav className="navRail" ref={rootRef} aria-label="Primary">
      <div className="navRailTop">
        {/* Dawo wordmark = conversation home. Keep this textual: the retired
            elephant mark is no longer part of the product identity. */}
        <button type="button" className="navRailLogo" onClick={onGoHome || (() => onNavigate("portfolio"))} title="Dawo" aria-label="Go to Dawo">
          <span className="navRailWordmark rd-display">Dawo</span>
        </button>

        <div className="navRailDivider" />

        {/* Primary navigation (SIMPLE_NAV trims IPOs + Sectors → "More" below).
            Markets (the Macro Desk READ front page) is appended rd-gated —
            flag-off omits it (byte-identical). Deploy is folded into Markets'
            CTA, so it has no rail item; the `#deploy` route still works. */}
        {railItems.map((item) => {
          const active = item.view === "portfolio"
            ? rightView === "portfolio" || rightView === "positions"
            : item.view === "ideas"
              ? rightView === "ideas" || rightView === "ipo"
              : rightView === item.view;
          return (
            <button
              key={item.view}
              type="button"
              className={`navRailBtn${active ? " navRailBtnActive" : ""}`}
              onClick={() => selectNav(item)}
              title={item.label}
              aria-label={item.label}
              data-tooltip={item.label}
              aria-current={active ? "page" : undefined}
            >
              <RailIcon name={item.icon} />
              <span className="navRailLabel rd-display">{item.label}</span>
            </button>
          );
        })}

        {/* Workspace controls live after the product spine so the rail reads
            Portfolio / Decisions / Research / Watch first, not chat-first. */}
        {(onNewChat || onToggleSessions) && (
          <>
            <div className="navRailDivider" />
            <div className="navRailGroup navRailWorkspaceGroup" aria-label="Conversation controls">
              {onNewChat && (
                <button type="button" className="navRailBtn" onClick={onNewChat} title="New conversation" aria-label="New conversation" data-tooltip="New conversation">
                  <RailIcon name="newChatPlus" />
                  <span className="navRailLabel rd-display">New</span>
                </button>
              )}
              {onToggleSessions && (
                <button type="button" className={`navRailBtn${sessionsOpen ? " navRailBtnActive" : ""}`} onClick={onToggleSessions} title={sessionsOpen ? "Back to Dawo" : "Conversation history"} aria-label="Conversation history" data-tooltip={sessionsOpen ? "Back to Dawo" : "Conversation history"}>
                  <RailIcon name="sessions" />
                  <span className="navRailLabel rd-display">History</span>
                </button>
              )}
            </div>
          </>
        )}
      </div>

      <div className="navRailBottom">
        {isDemoSession ? (
          <>
            <RunningAnalysesBadge railMenu />
            <a href="/signup?from=demo&next=%2F%23portfolio" onClick={() => captureDemoHandoff("app_rail")} className="navRailBtn" title="Create a free account" aria-label="Sign up free" data-tooltip="Sign up free" style={{ color: "var(--accent)", textDecoration: "none" }}>
              <RailIcon name="signup" />
              <span className="navRailLabel rd-display">Sign up</span>
            </a>
            <button type="button" className="navRailBtn" onClick={handleExitDemo} title="Exit demo" aria-label="Exit demo" data-tooltip="Exit demo">
              <RailIcon name="signout" />
              <span className="navRailLabel rd-display">Exit demo</span>
            </button>
          </>
        ) : (
          <>
            {/* More — flag-off only now: under the redesign, IPOs + Markets are
                primary and Sectors folds into Markets, so `moreItems` is empty
                and the popover is hidden. Flag-off keeps the SIMPLE_NAV popover
                (IPOs + Sectors). */}
            {moreItems.length > 0 && (
              <>
                <button
                  type="button"
                  className={`navRailBtn${menu === "more" ? " navRailBtnActive" : ""}`}
                  onClick={() => setMenu((m) => (m === "more" ? null : "more"))}
                  title="More"
                  aria-label="More"
                  data-tooltip="More"
                  aria-expanded={menu === "more"}
                >
                  <RailIcon name="more" />
                  <span className="navRailLabel rd-display">More</span>
                </button>
                {menu === "more" && (
                  <div className="navRailPopover" role="menu">
                    {moreItems.map((item) => (
                      <button
                        key={item.view}
                        type="button"
                        className="navRailPopoverItem"
                        role="menuitem"
                        onClick={() => { setMenu(null); selectNav(item); }}
                      >
                        <Icon name={item.icon} size={15} strokeWidth={2} />
                        {item.label}
                      </button>
                    ))}
                  </div>
                )}
              </>
            )}

            <WorkspaceSwitcher railMenu hideWhenEmpty />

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
                data-tooltip="Quick actions"
                aria-expanded={menu === "actions"}
              >
                <RailIcon name="newChatPlus" />
                <span className="navRailLabel rd-display">Add</span>
              </button>
            )}
            {menu === "actions" && (
              <div className="navRailPopover" role="menu">
                {onSetGoal && (
                  <button type="button" className="navRailPopoverItem" role="menuitem" onClick={() => { setMenu(null); onSetGoal(); }}>
                    <Icon name="goal" size={15} strokeWidth={2} />
                    Set a goal
                  </button>
                )}
                {onImportCsv && (
                  <button type="button" className="navRailPopoverItem" role="menuitem" onClick={() => { setMenu(null); onImportCsv(); }}>
                    <Icon name="import" size={15} strokeWidth={2} />
                    Import CSV
                  </button>
                )}
                {onConnectBroker && (
                  <button type="button" className="navRailPopoverItem" role="menuitem" onClick={() => { setMenu(null); onConnectBroker(); }}>
                    <Icon name="connect" size={15} strokeWidth={2} />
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
                  <Icon name="settings" size={15} strokeWidth={2} />
                  Settings
                </a>
                <button type="button" className="navRailPopoverItem" role="menuitem" onClick={() => supabase.auth.signOut().then(() => window.location.reload())}>
                  <Icon name="signout" size={15} strokeWidth={2} />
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
