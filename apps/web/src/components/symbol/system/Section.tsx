"use client";

/**
 * Section — the one titled-section wrapper for the symbol page (2026-05-27).
 *
 * Standardizes the three competing header styles that existed before
 * (TabSectionDivider's 0.6rem uppercase rule, ad-hoc 0.82rem bold
 * sentence-case panel titles, and ScenarioRow's 0.58rem micro-labels)
 * into ONE canonical section header. Supports an optional plain-English
 * subtitle ("what this answers") and progressive disclosure via
 * `collapsible` + `defaultCollapsed`.
 *
 * Unified analyst workspace (2026-06-23): Section is also the centralization
 * hub for the collaboration loop. Pass `id` to make a section:
 *   • discoverable by the scroll-spy (`data-section-id`/`data-section-label`)
 *     so the chat rail knows what the user is reading;
 *   • highlightable — it pulses when the conversation is about it
 *     (`isHighlighted("section", id)`); and
 *   • a scroll target — `scroll_to {section, id}` brings it into view.
 * Pass `actions` (e.g. <SectionActions/>) to surface inline [Ask]/[Challenge].
 *
 *   <Section title="Scenarios in depth" id="scenarios" actions={<SectionActions …/>}>…</Section>
 */

import React, { useEffect, useRef, useState } from "react";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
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
  /** Stable section id — enables scroll-spy, highlight pulse, and scroll-to. */
  id?: string;
  /** Human label for the chat context (defaults to `title`). */
  label?: string;
  /** Inline header actions (e.g. <SectionActions/>). */
  actions?: React.ReactNode;
};

export function Section({
  title,
  subtitle,
  children,
  collapsible = false,
  defaultCollapsed = false,
  gap = SPACE.md,
  id,
  label,
  actions,
}: SectionProps) {
  const [open, setOpen] = useState<boolean>(!defaultCollapsed);
  const isOpen = collapsible ? open : true;

  // Collaboration loop: pulse when the conversation is about this section, and
  // scroll into view when targeted. Both auto-managed by the command bus.
  const { isHighlighted, lastScrollTo, consumeScrollTo } = usePanelCommand();
  const ref = useRef<HTMLElement>(null);
  const highlighted = id ? isHighlighted("section", id) : false;
  useEffect(() => {
    if (!id) return;
    if (lastScrollTo?.target?.type === "section" && lastScrollTo.target.id === id) {
      consumeScrollTo();
      ref.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [lastScrollTo, id, consumeScrollTo]);

  const titleBlock = (
    <div style={{ display: "flex", flexDirection: "column", gap: 2, flex: 1, textAlign: "left" }}>
      <div style={TYPE.sectionTitle}>{title}</div>
      {subtitle && <div style={TYPE.caption}>{subtitle}</div>}
    </div>
  );

  const headerRow = (
    <div style={{ display: "flex", alignItems: "flex-start", gap: SPACE.md, width: "100%" }}>
      {collapsible ? (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={isOpen}
          style={{
            display: "flex", alignItems: "center", gap: SPACE.md, background: "none",
            border: "none", padding: 0, cursor: "pointer", color: "var(--text)",
            fontFamily: "inherit", flex: 1, textAlign: "left",
          }}
        >
          {titleBlock}
          <span
            aria-hidden="true"
            style={{
              fontSize: "0.8rem", color: "var(--muted)", transition: "transform 0.15s",
              transform: isOpen ? "rotate(180deg)" : "rotate(0deg)", flexShrink: 0,
            }}
          >
            ▾
          </span>
        </button>
      ) : (
        titleBlock
      )}
      {actions && <div style={{ flexShrink: 0 }}>{actions}</div>}
    </div>
  );

  return (
    <section
      ref={ref}
      data-section-id={id || undefined}
      data-section-label={id ? (label ?? title) : undefined}
      style={{
        display: "flex",
        flexDirection: "column",
        gap,
        scrollMarginTop: 96,
        borderRadius: 10,
        // Neutral accent pulse while this section is the conversation subject;
        // the bus auto-clears the highlight after ~4s. Transition fades it.
        boxShadow: highlighted ? "0 0 0 2px var(--accent-border, var(--accent))" : "0 0 0 0 transparent",
        transition: "box-shadow 0.3s ease",
      }}
    >
      {headerRow}
      {isOpen && children}
    </section>
  );
}
