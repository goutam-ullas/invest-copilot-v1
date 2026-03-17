"use client";

import { useRef, useState, useEffect } from "react";
import { useAuth } from "@/providers/AuthProvider";
import { supabase } from "@/lib/supabase";

type TopBarProps = {
  onToggleSidebar: () => void;
};

export function TopBar({ onToggleSidebar }: TopBarProps) {
  const { email, planTier } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  // Close menu on outside click
  useEffect(() => {
    if (!menuOpen) return;
    const handler = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [menuOpen]);

  const handleSignOut = async () => {
    await supabase.auth.signOut();
    setMenuOpen(false);
  };

  const initials = email
    ? email.slice(0, 2).toUpperCase()
    : "?";

  return (
    <header className="topBar">
      <div className="row" style={{ gap: 12 }}>
        <button
          className="topBarBtn"
          onClick={onToggleSidebar}
          aria-label="Toggle conversations"
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <line x1="3" y1="6" x2="21" y2="6" />
            <line x1="3" y1="12" x2="21" y2="12" />
            <line x1="3" y1="18" x2="21" y2="18" />
          </svg>
        </button>
        <span className="topBarLogo">Onyx</span>
        {planTier !== "starter" && (
          <span className="topBarPlanBadge">{planTier}</span>
        )}
      </div>
      <div className="topBarActions" ref={menuRef}>
        <button
          className="topBarAvatar"
          onClick={() => setMenuOpen((p) => !p)}
          aria-label="Account menu"
        >
          {initials}
        </button>
        {menuOpen && (
          <div className="topBarMenu">
            <div className="topBarMenuEmail">{email}</div>
            <div className="topBarMenuDivider" />
            <button className="topBarMenuItem" onClick={handleSignOut}>
              Sign out
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
