"use client";

/**
 * HeroCard — shared chrome for the two-card hero hierarchy.
 *
 * Wraps DawoCallCard + StreetConsensusCard with a consistent title
 * banner so the source of every value below is unambiguous at a
 * glance. The card has a 3px accent stripe on the left edge keyed
 * to perspective: accent blue for Dawo, muted for Street.
 */

import React from "react";

export type HeroCardProps = {
  title: string;
  /** Optional subtitle text rendered next to the title (e.g. "65 analysts"). */
  subtitle?: React.ReactNode;
  /** "dawo" = accent blue stripe; "street" = muted stripe. */
  accent: "dawo" | "street";
  /** Optional footer link rendered bottom-right. */
  footerLink?: { label: string; href: string };
  children: React.ReactNode;
};

export function HeroCard({ title, subtitle, accent, footerLink, children }: HeroCardProps) {
  const stripeColor =
    accent === "dawo" ? "var(--accent, #1A8FD4)" : "rgba(255,255,255,0.16)";
  return (
    <div
      style={{
        position: "relative",
        background: "var(--card, #15171a)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 10,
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
      {/* Title banner */}
      <div
        style={{
          display: "flex",
          alignItems: "baseline",
          justifyContent: "space-between",
          gap: 8,
          padding: "10px 14px 8px 16px",
          borderBottom: "1px solid var(--border, rgba(255,255,255,0.06))",
        }}
      >
        <div style={{ display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap" }}>
          <span
            style={{
              fontSize: "0.66rem",
              fontWeight: 800,
              letterSpacing: "0.12em",
              textTransform: "uppercase",
              color: accent === "dawo" ? "var(--accent, #1A8FD4)" : "var(--muted)",
            }}
          >
            {title}
          </span>
          {subtitle && (
            <span style={{ fontSize: "0.7rem", color: "var(--muted)", fontWeight: 500 }}>
              {subtitle}
            </span>
          )}
        </div>
      </div>
      {/* Body */}
      <div style={{ flex: 1, padding: "12px 14px 12px 16px" }}>{children}</div>
      {/* Footer link */}
      {footerLink && (
        <div
          style={{
            padding: "8px 14px 10px 16px",
            borderTop: "1px solid var(--border, rgba(255,255,255,0.06))",
            display: "flex",
            justifyContent: "flex-end",
          }}
        >
          <a
            href={footerLink.href}
            style={{
              fontSize: "0.72rem",
              fontWeight: 600,
              color: "var(--accent, #1A8FD4)",
              textDecoration: "none",
            }}
          >
            {footerLink.label} ▸
          </a>
        </div>
      )}
    </div>
  );
}
