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
import { Icon, type IconName } from "@/components/ui/Icon";
import { useRedesign } from "@/lib/useRedesign";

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

type NavItem = { label: string; view: ViewId; screen?: Screen; icon: IconName };

// Semantic nav glyphs → the shared Icon map (lucide). Was hand-rolled inline SVG.
const ICON = {
  today: "today",
  portfolio: "portfolio",
  positions: "positions",
  ideas: "ideas",
  themes: "themes",
  trackAlong: "trackAlong",
  ipo: "ipo",
  markets: "markets",
  saved: "saved",
  deploy: "deploy",
} satisfies Record<string, IconName>;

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

// Macro Desk — two first-class, rd-gated primary nav items: "Markets" (the READ
// front page) and "Deploy" (the ACT surface — "I have $X to deploy" → a plan,
// the activation wedge under test). Both flag-off-hidden (rd-gated below) so the
// rail stays byte-identical; Markets routes via screen=#markets, Deploy via
// screen=#deploy (both mirrored to rightView). Deploy is ALSO reachable from
// Markets' "Ready to deploy →" CTA + the chat trigger — but a tested wedge needs
// to be discoverable on its own, so it gets its own rail item.
const MARKETS_NAV: NavItem = { label: VIEW_TITLES.markets, view: "markets", screen: "markets", icon: ICON.markets };
const DEPLOY_NAV: NavItem = { label: VIEW_TITLES.deploy, view: "deploy", screen: "deploy", icon: ICON.deploy };

// Under the redesign, IPOs is promoted out of "More" to sit beside Markets on
// the primary rail. With Sectors now folded into Markets, "More" would hold
// only IPOs — so it's emptied + hidden under `rd`. Flag-off keeps the
// SIMPLE_NAV "More" popover (IPOs + Sectors) byte-identical.
const IPO_NAV: NavItem = { label: VIEW_TITLES.ipo, view: "ipo", icon: ICON.ipo };

// Themes — the comprehension DISCOVERY surface (research-not-advice). Its own
// working-surface view (no `screen`), sitting beside Ideas: browse durable secular
// themes → value chain → non-obvious second-order "picks & shovels", crowded down-rank,
// mechanism + falsifiers, all behind a verification gate. Routes via onChangeView.
const THEMES_NAV: NavItem = { label: VIEW_TITLES.themes, view: "themes", icon: ICON.themes };

// Track-Along — the quant-book verifiability + replication surface (research-not-advice). Its own
// working-surface view (no `screen`), sitting beside Themes: the model's current pod weights, monthly
// rebalance diffs with reasoning, and the retail ETF-proxy kit. Routes via onChangeView.
const TRACKALONG_NAV: NavItem = { label: VIEW_TITLES.trackAlong, view: "trackAlong", icon: ICON.trackAlong };

function RailIcon({ name }: { name: IconName }) {
  return <Icon name={name} size={19} />;
}

export function AppRail({ screen, rightView, onNavigate, onChangeView, onNewChat, onToggleSessions, sessionsOpen, onGoHome, onImportCsv, onConnectBroker, onSetGoal, onOpenDemoTour }: Props) {
  const rd = useRedesign();
  const { email, planTier, isDemoSession, endDemoSession } = useAuth();
  const [menu, setMenu] = useState<null | "actions" | "account" | "more">(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const initials = email ? email.slice(0, 2).toUpperCase() : "?";
  // Rail order (rd): Today · Portfolio · Positions · Deploy · Ideas · IPOs ·
  // Markets — grouped by job: daily check-in -> your holdings -> the Deploy
  // activation wedge -> the down-ranked Ideas feed -> niche IPOs -> Markets (the
  // macro desk READ) demoted to last. "More" disappears (it would be empty now
  // that Sectors folds into Markets). Flag-off keeps the SIMPLE_NAV behavior
  // (PRIMARY + "More" holding IPOs + Sectors) byte-identical.
  const rdCore = PRIMARY_NAV.filter((n) => n.view !== "ideas"); // Today, Portfolio, Positions
  const rdIdeas = PRIMARY_NAV.filter((n) => n.view === "ideas"); // [Ideas]
  const railItems: NavItem[] = SIMPLE_NAV
    ? (rd ? [...rdCore, DEPLOY_NAV, ...rdIdeas, THEMES_NAV, TRACKALONG_NAV, IPO_NAV, MARKETS_NAV] : [...PRIMARY_NAV, THEMES_NAV, TRACKALONG_NAV])
    : (rd ? [...NAV_ITEMS.filter((n) => n.view !== "sectors"), THEMES_NAV, TRACKALONG_NAV, DEPLOY_NAV, MARKETS_NAV] : [...NAV_ITEMS, THEMES_NAV, TRACKALONG_NAV]);
  const moreItems: NavItem[] = SIMPLE_NAV && !rd ? MORE_NAV : [];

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
          <span className="navRailWordmark rd-display">Dawo</span>
        </button>

        {/* Conversation controls — New + History (no "chat"; this surface IS Dawo) */}
        {(onNewChat || onToggleSessions) && (
          <div className="navRailGroup">
            {onNewChat && (
              <button type="button" className="navRailBtn" onClick={onNewChat} title="New conversation" aria-label="New conversation">
                <RailIcon name="newChatPlus" />
                <span className="navRailLabel rd-display">New</span>
              </button>
            )}
            {onToggleSessions && (
              <button type="button" className={`navRailBtn${sessionsOpen ? " navRailBtnActive" : ""}`} onClick={onToggleSessions} title={sessionsOpen ? "Back to Dawo" : "Conversation history"} aria-label="Conversation history">
                <RailIcon name="sessions" />
                <span className="navRailLabel rd-display">History</span>
              </button>
            )}
          </div>
        )}

        <div className="navRailDivider" />

        {/* Primary navigation (SIMPLE_NAV trims IPOs + Sectors → "More" below).
            Markets (the Macro Desk READ front page) is appended rd-gated —
            flag-off omits it (byte-identical). Deploy is folded into Markets'
            CTA, so it has no rail item; the `#deploy` route still works. */}
        {railItems.map((item) => {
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
              <RailIcon name={item.icon} />
              <span className="navRailLabel rd-display">{item.label}</span>
            </button>
          );
        })}
      </div>

      <div className="navRailBottom">
        {isDemoSession ? (
          <>
            {onOpenDemoTour && (
              <button type="button" className="navRailBtn" onClick={onOpenDemoTour} title="What can I do in this demo?" aria-label="Demo tour">
                <RailIcon name="tour" />
                <span className="navRailLabel rd-display">Tour</span>
              </button>
            )}
            <RunningAnalysesBadge railMenu />
            <a href="/signup" className="navRailBtn" title="Create a free account" aria-label="Sign up free" style={{ color: "var(--accent)", textDecoration: "none" }}>
              <RailIcon name="signup" />
              <span className="navRailLabel rd-display">Sign up</span>
            </a>
            <button type="button" className="navRailBtn" onClick={handleExitDemo} title="Exit demo" aria-label="Exit demo">
              <RailIcon name="signout" />
              <span className="navRailLabel rd-display">Exit</span>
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
              <RailIcon name={ICON.saved} />
              <span className="navRailLabel rd-display">{VIEW_TITLES.saved}</span>
            </button>

            {/* More — flag-off only now: under the redesign, IPOs + Markets are
                primary and Sectors folds into Markets, so `moreItems` is empty
                and the popover is hidden. Flag-off keeps the SIMPLE_NAV popover
                (IPOs + Sectors). */}
            {moreItems.length > 0 && (
              <>
                <button
                  type="button"
                  className={`navRailBtn${(menu === "more" || (rightView && SECONDARY_VIEWS.includes(rightView))) ? " navRailBtnActive" : ""}`}
                  onClick={() => setMenu((m) => (m === "more" ? null : "more"))}
                  title="More"
                  aria-label="More"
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
