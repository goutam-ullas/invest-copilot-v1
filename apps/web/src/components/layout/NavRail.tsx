"use client";

import React from "react";
import type { Screen } from "./AppLayout";

type Props = {
  activePanel: Screen | null;
  onTogglePanel: (s: Screen) => void;
  canvasPanelCount?: number;
};

const NAV_ITEMS: { screen: Screen; label: string; icon: React.ReactNode }[] = [
  {
    screen: "portfolio",
    label: "Portfolio",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <rect x="3" y="3" width="7" height="7" rx="1" />
        <rect x="14" y="3" width="7" height="7" rx="1" />
        <rect x="3" y="14" width="7" height="7" rx="1" />
        <rect x="14" y="14" width="7" height="7" rx="1" />
      </svg>
    ),
  },
  {
    screen: "opportunities",
    label: "Ideas",
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="11" cy="11" r="8" />
        <line x1="21" y1="21" x2="16.65" y2="16.65" />
      </svg>
    ),
  },
];

export function NavRail({ activePanel, onTogglePanel, canvasPanelCount }: Props) {
  return (
    <nav className="navRail">
      <div className="navRailTop">
        {NAV_ITEMS.map((item) => (
          <button
            key={item.screen}
            type="button"
            className={`navRailBtn${activePanel === item.screen ? " navRailBtnActive" : ""}`}
            onClick={() => onTogglePanel(item.screen)}
            title={activePanel === item.screen ? `Close ${item.label}` : item.label}
          >
            {item.icon}
            <span className="navRailLabel">{item.label}</span>
          </button>
        ))}
      </div>

      {(canvasPanelCount ?? 0) > 0 && (
        <div className="navRailBadge">
          {canvasPanelCount}
        </div>
      )}
    </nav>
  );
}
