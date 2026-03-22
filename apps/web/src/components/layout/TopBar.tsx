"use client";

import { useRef, useState, useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/providers/AuthProvider";
import { supabase } from "@/lib/supabase";

type TopBarProps = {
  onToggleSidebar: () => void;
  onToggleViz?: () => void;
  vizOpen?: boolean;
  onToggleChat?: () => void;
  chatOpen?: boolean;
};

export function TopBar({ onToggleSidebar, onToggleViz, vizOpen, onToggleChat, chatOpen }: TopBarProps) {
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

  const router = useRouter();

  const handleSignOut = async () => {
    await supabase.auth.signOut();
    setMenuOpen(false);
  };

  const handleSettings = () => {
    setMenuOpen(false);
    router.push("/settings");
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
        {onToggleViz && (
          <button
            className="topBarVizBtn"
            onClick={onToggleViz}
            aria-label={vizOpen ? "Close dashboard" : "Open dashboard"}
            title={vizOpen ? "Close dashboard" : "Open dashboard"}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="3" width="7" height="7" />
              <rect x="14" y="3" width="7" height="7" />
              <rect x="3" y="14" width="7" height="7" />
              <rect x="14" y="14" width="7" height="7" />
            </svg>
          </button>
        )}
        <span className="topBarLogo">
          <svg className="brandMark brandMarkSm" viewBox="0 0 52 44" fill="none" xmlns="http://www.w3.org/2000/svg">
            <path d="M7 30 A20 20 0 1 1 45 30" stroke="currentColor" strokeWidth="7" strokeLinecap="round"/>
            <line x1="16" y1="39" x2="36" y2="39" stroke="currentColor" strokeWidth="7" strokeLinecap="round"/>
          </svg>
          Dawo
        </span>
        {planTier !== "starter" && (
          <span className="topBarPlanBadge">{planTier}</span>
        )}
      </div>
      <div className="topBarActions" ref={menuRef}>
        {onToggleChat && (
          <button
            className="topBarChatBtn"
            onClick={onToggleChat}
            aria-label={chatOpen ? "Close chat" : "Open chat"}
            title={chatOpen ? "Close chat" : "Chat with Dawo"}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            </svg>
          </button>
        )}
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
            <button className="topBarMenuItem" onClick={handleSettings}>
              Settings
            </button>
            <button className="topBarMenuItem" onClick={handleSignOut}>
              Sign out
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
