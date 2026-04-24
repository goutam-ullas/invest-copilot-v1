"use client";

/**
 * NextCatalystChip — Phase 7.38 standalone chip.
 *
 * Extracted from the old ViewPanel's bottom section. In the new
 * range-first hero (Phase 7.38) the scenario range is primary and
 * the catalyst lives on its own narrow row rather than buried inside
 * the verdict panel. Compact horizontal layout; clickable when a
 * jump-to-catalysts handler is provided.
 */

import React from "react";

export type NextCatalystChipProps = {
  timeToCatalystDays?: number | null;
  nextCatalystTitle?: string | null;
  onCatalystClick?: () => void;
};

export function NextCatalystChip({
  timeToCatalystDays,
  nextCatalystTitle,
  onCatalystClick,
}: NextCatalystChipProps) {
  const eyebrow = typeof timeToCatalystDays === "number"
    ? `Next in ${timeToCatalystDays} day${timeToCatalystDays === 1 ? "" : "s"}`
    : "Next catalyst";
  const body = nextCatalystTitle ||
    (typeof timeToCatalystDays === "number" ? "Upcoming" : "None scheduled");
  const clickable = Boolean(onCatalystClick && nextCatalystTitle);

  return (
    <button
      type="button"
      onClick={onCatalystClick}
      disabled={!onCatalystClick}
      style={{
        display: "flex",
        alignItems: "center",
        gap: 10,
        padding: "8px 12px",
        width: "100%",
        background: "var(--card2, rgba(255,255,255,0.03))",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 8,
        cursor: onCatalystClick ? "pointer" : "default",
        textAlign: "left",
        fontFamily: "inherit",
        color: "inherit",
      }}
    >
      <span
        style={{
          fontSize: "0.58rem",
          fontWeight: 800,
          color: "var(--muted)",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          flexShrink: 0,
        }}
      >
        {eyebrow}
      </span>
      <span
        style={{
          fontSize: "0.82rem",
          fontWeight: 600,
          color: nextCatalystTitle ? "var(--text)" : "var(--muted)",
          lineHeight: 1.35,
          whiteSpace: "nowrap",
          overflow: "hidden",
          textOverflow: "ellipsis",
          flex: 1,
          minWidth: 0,
        }}
        title={body}
      >
        {body}
      </span>
      {clickable && (
        <span style={{ color: "var(--accent-text, #1A8FD4)", flexShrink: 0, fontSize: "0.85rem" }}>→</span>
      )}
    </button>
  );
}
