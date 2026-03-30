"use client";

import { useAuth } from "@/providers/AuthProvider";
import { supabase } from "@/lib/supabase";
import { useState } from "react";
import type { Screen } from "./AppLayout";

type Props = {
  screen: Screen;
  onNavigate: (s: Screen) => void;
  copilotOpen: boolean;
  onToggleCopilot: () => void;
  onImportCsv?: () => void;
  onConnectBroker?: () => void;
  onSetGoal?: () => void;
};

const NAV_ITEMS: { key: Screen; label: string }[] = [
  { key: "portfolio", label: "Portfolio" },
  { key: "strategy", label: "Analysis" },
  { key: "research", label: "Research" },
];

export function TopNav({ screen, onNavigate, copilotOpen, onToggleCopilot, onImportCsv, onConnectBroker, onSetGoal }: Props) {
  const { email, planTier } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const initials = email
    ? email.slice(0, 2).toUpperCase()
    : "?";

  return (
    <header className="topNav">
      <div className="topNavLeft">
        <span className="topNavLogo" onClick={() => onNavigate("portfolio")}>
          Dawo
        </span>
        {planTier && planTier !== "starter" && (
          <span className="topNavBadge">PRO</span>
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
        {/* Import CSV + Connect Broker — always visible */}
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

        <div className="topNavAvatar" onClick={() => setMenuOpen((p) => !p)}>
          {initials}
        </div>

        {menuOpen && (
          <div className="topNavMenu" onMouseLeave={() => setMenuOpen(false)}>
            <div className="topNavMenuEmail">{email}</div>
            <a href="/settings" className="topNavMenuItem">Settings</a>
            <button className="topNavMenuItem" onClick={() => supabase.auth.signOut().then(() => window.location.reload())}>Sign out</button>
          </div>
        )}
      </div>
    </header>
  );
}
