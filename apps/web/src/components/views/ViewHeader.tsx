"use client";

import React from "react";

type Props = {
  title: string;
  subtitle?: string;
  /** Right-aligned controls (e.g. a refresh button). Keep them ≤ the title's line box. */
  actions?: React.ReactNode;
  /** Optional inline tab strip rendered after the title (single aligned divider). */
  tabs?: React.ReactNode;
};

/**
 * ViewHeader — the one sticky title bar for the right working-surface views.
 *
 * Its bottom border is the right panel's divider. The geometry mirrors
 * `.copilotMetricsStrip` (the left panel's line) by box-model parity — same
 * vertical padding, same 0.95rem/700 primary text, same `--border-soft`
 * border, baseline-aligned — so the two dividers land at the same y-offset by
 * construction (resilient to font/zoom), not via a magic pixel.
 *
 * Mounted INSIDE the desktop scroll container so `position: sticky; top: 0`
 * engages. Tabbed views (Portfolio/Positions) fold their title into their own
 * sticky tab bar instead of using this.
 */
export function ViewHeader({ title, subtitle, actions, tabs }: Props) {
  return (
    <div className="viewHeader">
      <span className="viewHeaderTitle">{title}</span>
      {subtitle && <span className="viewHeaderSubtitle">{subtitle}</span>}
      {tabs && <div className="viewHeaderTabs">{tabs}</div>}
      {actions && <div className="viewHeaderActions">{actions}</div>}
    </div>
  );
}
