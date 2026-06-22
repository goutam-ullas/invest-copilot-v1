"use client";

import { useAuth } from "@/providers/AuthProvider";
import { supabase } from "@/lib/supabase";
import { useState, useEffect, useRef } from "react";
import type { Screen } from "./AppLayout";
import { RunningAnalysesBadge } from "@/components/notifications/RunningAnalysesBadge";
import { NotificationBell } from "@/components/notifications/NotificationBell";
import { WorkspaceSwitcher } from "./WorkspaceSwitcher";

import type { ViewId } from "@/components/views/ViewSelector";
import { VIEW_TITLES } from "@/components/views/viewTitles";

type Props = {
  screen: Screen;
  onNavigate: (s: Screen) => void;
  copilotOpen: boolean;
  onToggleCopilot: () => void;
  onImportCsv?: () => void;
  onConnectBroker?: () => void;
  onSetGoal?: () => void;
  onOpenDemoTour?: () => void;
  // Mobile chat-home (NEXT_PUBLIC_MOBILE_CHAT_HOME): a hamburger that opens the
  // full menu, + a home action so the wordmark returns to the conversation.
  onMobileMenu?: () => void;
  onMobileHome?: () => void;
  // Metrics (merged from MetricsStrip)
  metrics?: { totalValue: number; dayChange: number; dayChangePct: number; wtdChange?: number | null; wtdChangePct?: number | null; marketContext?: { is_market_open?: boolean; period_type?: string; period_label?: string } | null; positionCount: number } | null;
  // View selector (merged from ViewSelector)
  rightView?: ViewId;
  onChangeView?: (v: ViewId) => void;
  boardSymbol?: string | null;
  onCloseBoard?: () => void;
};

const NAV_ITEMS: { key: Screen; label: string }[] = [
  // 2026-06-14 — "Today" restored as the first nav entry: the de-gamified
  // daily surface (morning brief + "what changed in your world" insights
  // feed). Was hidden 2026-05-20 pending the streak/movers-framing rework.
  { key: "updates", label: "Today" },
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

export function TopNav({ screen, onNavigate, copilotOpen, onToggleCopilot, onImportCsv, onConnectBroker, onSetGoal, onOpenDemoTour, metrics, rightView, onChangeView, boardSymbol, onCloseBoard, onMobileMenu, onMobileHome }: Props) {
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

  // Logo: on mobile chat-home, the wordmark returns to the conversation;
  // on desktop (or flag-off) it keeps its existing Portfolio behavior.
  const handleLogoClick = () => {
    if (isDemoSession) return handleExitDemo();
    if (onMobileHome && typeof window !== "undefined" && window.matchMedia("(max-width: 768px)").matches) {
      return onMobileHome();
    }
    onNavigate("portfolio");
  };

  return (
    <header className="topNav">
      <div className="topNavLeft">
        {onMobileMenu && (
          <button
            type="button"
            className="topNavMobileMenu"
            onClick={onMobileMenu}
            aria-label="Open menu"
            title="Menu"
          >
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/>
            </svg>
          </button>
        )}
        <span className="topNavLogo" onClick={handleLogoClick} title={isDemoSession ? "Exit demo" : "Dawo"}>
          Dawo
        </span>
        {planTier && planTier !== "starter" && !isDemoSession && (
          <span className="topNavBadge">PRO</span>
        )}
        {isDemoSession && (
          <span className="topNavDemoBadge">DEMO</span>
        )}
      </div>

      {/* Inline metrics — class-ified (was inline-styled) so a media query
          can hide them on mobile. The layout styles MUST live in CSS, not
          inline, or the inline display:flex would beat the media-query
          display:none. Redundant with .persistentHeader below the nav on
          mobile, where this block otherwise overflowed the header and pushed
          the Exit-demo button off-screen. */}
      {metrics && metrics.totalValue > 0 && (() => {
        const mctx = metrics.marketContext;
        const showWtd = mctx?.period_type === "week" && metrics.wtdChangePct != null;
        return (
          <div className="topNavMetrics">
            <span style={{ color: "var(--text)", fontWeight: 600 }}>${metrics.totalValue.toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
            {showWtd && (
              <span style={{ color: (metrics.wtdChangePct ?? 0) >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontWeight: 500 }}>
                {(metrics.wtdChangePct ?? 0) >= 0 ? "+" : ""}{(metrics.wtdChangePct ?? 0).toFixed(1)}% {(mctx?.period_label || "This week").toLowerCase()}
              </span>
            )}
            {!showWtd && (
              <span style={{ color: metrics.dayChange >= 0 ? "var(--tone-good)" : "var(--tone-bad)", fontWeight: 500 }}>
                {metrics.dayChange >= 0 ? "+" : ""}{metrics.dayChange.toLocaleString(undefined, { maximumFractionDigits: 0 })} ({metrics.dayChangePct >= 0 ? "+" : ""}{metrics.dayChangePct.toFixed(1)}%){mctx?.is_market_open === false ? " at close" : ""}
              </span>
            )}
            <span style={{ color: "var(--muted)" }}>{metrics.positionCount} pos</span>
          </div>
        );
      })()}

      <div style={{ flex: 1 }} />

      {/* RunningAnalysesBadge renders once, inside .topNavRight below — it was
          previously duplicated here AND there, wasting scarce header width. */}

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
            {/* Easy conversion path out of the demo — the primary action. */}
            <a
              href="/signup"
              className="topNavExitDemoBtn"
              style={{ background: "var(--accent)", color: "#fff", borderColor: "var(--accent)", textDecoration: "none", fontWeight: 600 }}
              title="Create a free account"
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><line x1="19" y1="8" x2="19" y2="14"/><line x1="22" y1="11" x2="16" y2="11"/>
              </svg>
              Sign up free
            </a>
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
            <NotificationBell />
            {/* Mobile bar is cramped: only surface workspaces to users who have
                created one (matches the desktop rail's hideWhenEmpty gating). */}
            <WorkspaceSwitcher hideWhenEmpty />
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

        {/* Chat toggle button removed — chat is always-visible on right side,
            collapsible via the chatPaneCollapsed chevron button. */}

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

// Inline view selector for the TopBar — labels from the canonical VIEW_TITLES map.
const VIEW_OPTIONS: { id: ViewId; label: string }[] =
  (["portfolio", "positions", "ideas", "ipo", "sectors", "saved"] as const)
    .map((id) => ({ id, label: VIEW_TITLES[id] }));

function ViewSelectorInline({ activeView, onChangeView, boardSymbol, onCloseBoard }: {
  activeView: ViewId;
  onChangeView: (v: ViewId) => void;
  boardSymbol?: string | null;
  onCloseBoard?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  const viewLabel = activeView === "board" && boardSymbol ? boardSymbol : VIEW_OPTIONS.find(v => v.id === activeView)?.label || activeView;

  return (
    <div ref={ref} style={{ position: "relative", marginRight: 8 }}>
      <button
        type="button"
        onClick={() => setOpen(p => !p)}
        style={{
          display: "flex", alignItems: "center", gap: 3,
          padding: "2px 8px", background: "transparent",
          border: "1px solid var(--border-soft, var(--border))",
          borderRadius: 4, fontSize: "0.68rem", fontWeight: 600,
          color: "var(--text-2)", cursor: "pointer", fontFamily: "inherit",
        }}
      >
        {viewLabel} <span style={{ fontSize: "0.56rem", color: "var(--muted)" }}>▾</span>
      </button>
      {open && (
        <div style={{
          position: "absolute", top: "100%", right: 0, marginTop: 4,
          background: "var(--card)", border: "1px solid var(--border)",
          borderRadius: 8, boxShadow: "var(--elev-3, 0 8px 24px rgba(0,0,0,0.3))",
          zIndex: 99999, minWidth: 150, padding: "4px 0",
        }}>
          {VIEW_OPTIONS.map(v => (
            <button key={v.id} type="button"
              onClick={() => { onChangeView(v.id); setOpen(false); }}
              style={{
                display: "block", width: "100%", padding: "6px 14px",
                background: activeView === v.id ? "var(--accent-bg)" : "transparent",
                border: "none", fontSize: "0.74rem",
                fontWeight: activeView === v.id ? 600 : 400,
                color: activeView === v.id ? "var(--accent)" : "var(--text)",
                cursor: "pointer", fontFamily: "inherit", textAlign: "left",
              }}
            >{v.label}</button>
          ))}
          {boardSymbol && (
            <div style={{ display: "flex", alignItems: "center", borderTop: "1px solid var(--border)" }}>
              <button type="button"
                onClick={() => { onChangeView("board"); setOpen(false); }}
                style={{
                  flex: 1, padding: "6px 14px", background: activeView === "board" ? "var(--accent-bg)" : "transparent",
                  border: "none", fontSize: "0.74rem", fontWeight: 600,
                  color: activeView === "board" ? "var(--accent)" : "var(--text)",
                  cursor: "pointer", fontFamily: "inherit", textAlign: "left",
                }}
              >Board: {boardSymbol}</button>
              <button type="button"
                onClick={() => { onCloseBoard?.(); setOpen(false); }}
                style={{ background: "transparent", border: "none", color: "var(--muted)", cursor: "pointer", padding: "4px 8px", fontSize: "0.68rem" }}
                title="Close board"
              >✕</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
