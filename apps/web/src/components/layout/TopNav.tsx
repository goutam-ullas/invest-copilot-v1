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
};

const NAV_ITEMS: { key: Screen; label: string }[] = [
  { key: "portfolio", label: "Portfolio" },
  { key: "strategy", label: "Strategy" },
  { key: "research", label: "Research" },
];

export function TopNav({ screen, onNavigate, copilotOpen, onToggleCopilot }: Props) {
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
