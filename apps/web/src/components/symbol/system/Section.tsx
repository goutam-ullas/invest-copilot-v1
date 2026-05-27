"use client";

/**
 * Section — the one titled-section wrapper for the symbol page (2026-05-27).
 *
 * Standardizes the three competing header styles that existed before
 * (TabSectionDivider's 0.6rem uppercase rule, ad-hoc 0.82rem bold
 * sentence-case panel titles, and ScenarioRow's 0.58rem micro-labels)
 * into ONE canonical section header. Supports an optional plain-English
 * subtitle ("what this answers") and progressive disclosure via
 * `collapsible` + `defaultCollapsed` — used to push secondary detail
 * (the probability basis, the sources ledger) below the fold.
 *
 *   <Section title="Scenarios in depth">…</Section>
 *   <Section title="How we set the odds" subtitle="Base rate → our adjusted view"
 *            collapsible defaultCollapsed>…</Section>
 */

import React, { useState } from "react";
import { TYPE, SPACE } from "./tokens";

export type SectionProps = {
  title: string;
  /** One-line plain-English description of what the section answers. */
  subtitle?: string;
  children: React.ReactNode;
  /** Render a chevron toggle; body hides when collapsed. */
  collapsible?: boolean;
  /** Start collapsed (only meaningful with `collapsible`). */
  defaultCollapsed?: boolean;
  /** Gap between the header and the body. Default SPACE.md. */
  gap?: number;
};

export function Section({
  title,
  subtitle,
  children,
  collapsible = false,
  defaultCollapsed = false,
  gap = SPACE.md,
}: SectionProps) {
  const [open, setOpen] = useState<boolean>(!defaultCollapsed);
  const isOpen = collapsible ? open : true;

  const header = (
    <div style={{ display: "flex", flexDirection: "column", gap: 2, flex: 1, textAlign: "left" }}>
      <div style={TYPE.sectionTitle}>{title}</div>
      {subtitle && <div style={TYPE.caption}>{subtitle}</div>}
    </div>
  );

  return (
    <section style={{ display: "flex", flexDirection: "column", gap }}>
      {collapsible ? (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={isOpen}
          style={{
            display: "flex",
            alignItems: "center",
            gap: SPACE.md,
            background: "none",
            border: "none",
            padding: 0,
            cursor: "pointer",
            color: "var(--text)",
            fontFamily: "inherit",
            width: "100%",
          }}
        >
          {header}
          <span
            aria-hidden="true"
            style={{
              fontSize: "0.8rem",
              color: "var(--muted)",
              transition: "transform 0.15s",
              transform: isOpen ? "rotate(180deg)" : "rotate(0deg)",
              flexShrink: 0,
            }}
          >
            ▾
          </span>
        </button>
      ) : (
        header
      )}
      {isOpen && children}
    </section>
  );
}
