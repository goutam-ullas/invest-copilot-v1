"use client";

/**
 * FramingNote — Phase 7.36
 *
 * Single-paragraph framing that sits above every research card hero.
 * The product-design intent is to build trust by setting expectations
 * BEFORE the user reads the directional call: Dawo publishes
 * scenario-anchored research with explicit assumptions, not
 * predictions. Markets are noisy; our targets are conditional on
 * specific inputs the user can disagree with.
 *
 * Behaviour:
 *  - Always rendered. Collapsed by default — the one-line pill is
 *    enough framing for repeat users; the full paragraph is one click
 *    away when needed.
 *  - Per-symbol-page session memory via sessionStorage: if the user
 *    explicitly expands it, the expanded state persists across symbol
 *    swaps within the session.
 *  - Click anywhere to toggle. No close button — never goes away.
 *
 * Pairs with ViewConditions (Phase 7.36) which surfaces the symbol-
 * specific "what would change this view" pane right next to the call.
 */

import React, { useEffect, useState } from "react";

// 2026-05-15 — bumped the storage-key version to v2 because we flipped
// the default. Old v1 stored "collapsed" state where absent meant
// "expanded by default"; v2 stores "expanded" state where absent means
// "collapsed by default". A bare rename forces a clean slate so users
// who previously toggled don't end up with the wrong state.
const STORAGE_KEY = "dawo_framing_note_expanded_v2";

export function FramingNote() {
  // Default collapsed on first session load. If the user explicitly
  // expanded it earlier in this session, sessionStorage holds "1" and
  // we restore the expanded state in the effect below.
  const [expanded, setExpanded] = useState<boolean>(false);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    try {
      const v = sessionStorage.getItem(STORAGE_KEY);
      if (v === "1") setExpanded(true);
    } catch {
      // Private browsing / disabled storage — leave default.
    }
    setHydrated(true);
  }, []);

  const toggle = () => {
    const next = !expanded;
    setExpanded(next);
    try {
      sessionStorage.setItem(STORAGE_KEY, next ? "1" : "0");
    } catch {}
  };

  // Skip first render to avoid hydration mismatch with the
  // sessionStorage-derived state.
  if (!hydrated) return null;

  return (
    <button
      type="button"
      onClick={toggle}
      aria-expanded={expanded}
      aria-label={expanded ? "Collapse research framing note" : "Expand research framing note"}
      style={{
        display: "flex",
        alignItems: expanded ? "flex-start" : "center",
        gap: 10,
        padding: expanded ? "10px 12px" : "6px 12px",
        background: "var(--card2, rgba(255,255,255,0.025))",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 8,
        cursor: "pointer",
        textAlign: "left",
        width: "100%",
        color: "var(--muted)",
        fontSize: "0.74rem",
        lineHeight: 1.55,
        fontFamily: "inherit",
        transition: "padding 0.15s ease",
      }}
    >
      <span
        aria-hidden="true"
        style={{
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          fontSize: "0.6rem",
          fontWeight: 800,
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          padding: "2px 7px",
          borderRadius: 4,
          background: "rgba(78, 161, 211, 0.12)",
          color: "var(--accent-text, #4ea1d3)",
          flexShrink: 0,
          marginTop: expanded ? 1 : 0,
        }}
      >
        Research, not predictions
      </span>
      {expanded ? (
        <span style={{ flex: 1, color: "var(--text)" }}>
          Dawo publishes <strong>scenario-anchored research</strong>, not market predictions. Targets
          and views are derived from explicit assumptions you can disagree with — surfaced alongside
          every call. Markets are noisy; the analytical view holds while specific conditions hold.
          The decision is yours.
          <span style={{ marginLeft: 6, color: "var(--muted)", fontSize: "0.7rem" }}>(click to collapse)</span>
        </span>
      ) : (
        <span style={{ color: "var(--muted)", fontSize: "0.7rem" }}>
          Scenario-anchored research with explicit assumptions — not predictions. Click to expand.
        </span>
      )}
    </button>
  );
}
