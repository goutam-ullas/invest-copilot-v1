"use client";

/**
 * HeroCard — shared chrome for the two-card hero hierarchy.
 *
 * Title banner (top) with the source label on the left + optional
 * action link on the right (e.g. "View thesis ▸"). 3px left accent
 * stripe keys the perspective: blue for Dawo, muted for Street,
 * info/cyan for "You" (the Idea Lab user's own active view).
 *
 * Action link inline with the title saves a full footer row of
 * vertical chrome.
 */

import React from "react";
import { TYPE, RADIUS, SURFACE } from "../system/tokens";

export type HeroCardProps = {
  title: string;
  /** Optional subtitle text rendered next to the title (e.g. "65 analysts"). */
  subtitle?: React.ReactNode;
  /** "dawo" = accent blue stripe; "street" = muted stripe; "you" = info/cyan
   *  stripe (the Idea Lab user's own active view — opt-in; existing callers pass
   *  "dawo"/"street" and are unaffected). */
  accent: "dawo" | "street" | "you";
  /** Action link rendered inline with the title (top-right). */
  headerLink?: { label: string; href: string };
  children: React.ReactNode;
};

export function HeroCard({ title, subtitle, accent, headerLink, children }: HeroCardProps) {
  const stripeColor =
    accent === "dawo"
      ? "var(--accent-text, #1A8FD4)"
      : accent === "you"
      ? "var(--tone-info, #22d3ee)"
      : "var(--border-strong)";
  // Title text keys to the same hue as the stripe so the header reads as a set:
  // accent-blue for Dawo, info/cyan for You, muted for Street.
  const titleColor =
    accent === "dawo"
      ? "var(--accent-text, #1A8FD4)"
      : accent === "you"
      ? "var(--tone-info, #22d3ee)"
      : "var(--muted)";
  return (
    <div
      style={{
        position: "relative",
        background: SURFACE.card,
        border: `1px solid ${SURFACE.border}`,
        borderRadius: RADIUS.card,
        overflow: "hidden",
        display: "flex",
        flexDirection: "column",
      }}
    >
      {/* Left accent stripe */}
      <span
        aria-hidden
        style={{
          position: "absolute",
          left: 0,
          top: 0,
          bottom: 0,
          width: 3,
          background: stripeColor,
        }}
      />
      {/* Title banner with optional inline action link */}
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          justifyContent: "space-between",
          gap: 8,
          padding: "8px 12px 6px 14px",
          borderBottom: "1px solid var(--border, rgba(255,255,255,0.06))",
        }}
      >
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap", minWidth: 0 }}>
          <span
            style={{
              ...TYPE.microLabel,
              letterSpacing: "0.12em",
              color: titleColor,
              whiteSpace: "nowrap",
            }}
          >
            {title}
          </span>
          {subtitle && (
            <span style={{ ...TYPE.caption, fontWeight: 500 }}>
              {subtitle}
            </span>
          )}
        </div>
        {headerLink && (
          <a
            href={headerLink.href}
            style={{
              ...TYPE.caption,
              fontWeight: 600,
              color: "var(--accent-text, #1A8FD4)",
              textDecoration: "none",
              whiteSpace: "nowrap",
              flexShrink: 0,
            }}
          >
            {headerLink.label} ▸
          </a>
        )}
      </div>
      {/* Body */}
      <div style={{ flex: 1, padding: "10px 12px 12px 14px" }}>{children}</div>
    </div>
  );
}
