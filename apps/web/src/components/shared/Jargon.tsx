"use client";

/**
 * <Jargon> — universal inline glossary explainer.
 *
 * Usage:
 *   <Jargon term="pe_fwd" />                  → "Fwd P/E ⓘ"  + hover tooltip
 *   <Jargon term="hhi" label="Concentration" /> → custom inline label
 *   <Jargon term="beneish_m" iconOnly />      → only the ⓘ icon (use after a label rendered separately)
 *
 * Phase A (2026-05-15) — first cut. Hover on desktop, tap on mobile.
 * Pulls definitions from `lib/glossary.ts`. Unknown term keys render
 * nothing (graceful) rather than throwing.
 *
 * This component intentionally lives parallel to the legacy
 * `analysis/RiskGlossary.tsx::InfoTooltip` for now — same idea, but the
 * dictionary lives in `lib/glossary.ts` and the API uses literal-typed
 * `GlossaryTerm` keys (compile-time error on typos). The two will
 * consolidate in a future cleanup.
 */

import { useState, useEffect, useRef } from "react";
import { useIsMobile } from "@/lib/useIsMobile";
import { getGlossaryEntry, type GlossaryTerm } from "@/lib/glossary";

type JargonProps = {
  term: GlossaryTerm;
  /** Inline label override. Defaults to the glossary entry's `short`. */
  label?: string;
  /** Suppress the inline label and render only the (?) icon. Useful
   *  when the surrounding component already prints the label and just
   *  needs a hover-trigger appended (e.g. table-header cells). */
  iconOnly?: boolean;
  /** Inline-block (default) or inline-flex when sitting next to other inline content. */
  inline?: boolean;
};

export function Jargon({ term, label, iconOnly = false, inline = true }: JargonProps) {
  const [open, setOpen] = useState(false);
  const isMobile = useIsMobile();
  const wrapRef = useRef<HTMLSpanElement>(null);
  // 2026-05-15: delayed-close ref. The tooltip sits 6px below the icon
  // with a transparent gap. Without a delay, moving the mouse from
  // icon → tooltip crosses that gap and triggers onMouseLeave, closing
  // the tooltip before the user can click "Learn more →". The bridge
  // span below + this 180ms close-delay (cancelled on re-enter) lets
  // the user actually reach the tooltip and click links inside it.
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const entry = getGlossaryEntry(term);

  // Tap-outside dismissal on mobile (hover doesn't work).
  useEffect(() => {
    if (!isMobile || !open) return;
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, [isMobile, open]);

  // Clear any pending close-timer on unmount so we don't setState on
  // an unmounted component.
  useEffect(() => {
    return () => {
      if (closeTimer.current) clearTimeout(closeTimer.current);
    };
  }, []);

  if (!entry) return null;
  const display = iconOnly ? null : (label ?? entry.short);

  const cancelClose = () => {
    if (closeTimer.current) {
      clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  };
  const handleEnter = () => {
    if (isMobile) return;
    cancelClose();
    setOpen(true);
  };
  const handleLeave = () => {
    if (isMobile) return;
    cancelClose();
    closeTimer.current = setTimeout(() => setOpen(false), 180);
  };
  const handleClick = () => setOpen((v) => !v);

  return (
    <span
      ref={wrapRef}
      style={{
        display: inline ? "inline-block" : "inline-flex",
        position: "relative",
        verticalAlign: "middle",
      }}
      onMouseEnter={handleEnter}
      onMouseLeave={handleLeave}
    >
      {display && <span style={{ marginRight: 4 }}>{display}</span>}
      <button
        type="button"
        onClick={handleClick}
        aria-label={`What is ${entry.label}?`}
        aria-describedby={open ? `jargon-${term}` : undefined}
        style={{
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          width: 18,
          height: 18,
          fontSize: "0.68rem",
          fontWeight: 600,
          background: "rgba(255,255,255,0.06)",
          border: "1px solid rgba(255,255,255,0.15)",
          color: "var(--muted)",
          borderRadius: "50%",
          cursor: "help",
          padding: 0,
          verticalAlign: "middle",
          outlineOffset: 2,
        }}
        onFocus={(e) => { e.currentTarget.style.outline = "2px solid var(--accent, #1A8FD4)"; }}
        onBlur={(e) => { e.currentTarget.style.outline = "none"; }}
      >
        ?
      </button>
      {open && (
        <>
          {/* Invisible bridge between icon and tooltip — fills the 6px
              gap so the mouse can travel from the (?) to the tooltip
              body without leaving the wrapper. Without this, moving
              the cursor downward fires onMouseLeave on the wrapper
              before the cursor reaches the tooltip. */}
          <span
            aria-hidden="true"
            style={{
              position: "absolute",
              top: "100%",
              left: 0,
              width: "100%",
              height: 8,
              // background is transparent — purely an event-capture surface
              background: "transparent",
              pointerEvents: "auto",
            }}
          />
        <span
          id={`jargon-${term}`}
          role="tooltip"
          style={{
            position: "absolute",
            top: "calc(100% + 6px)",
            // Center on mobile (left: 0 can run off the right edge);
            // left-anchor on desktop where hover position is the trigger.
            left: isMobile ? "50%" : 0,
            transform: isMobile ? "translateX(-50%)" : undefined,
            zIndex: 100,
            // Mobile uses a narrower width since viewport is narrower;
            // a 280px tooltip on a 375px screen leaves no room for the
            // tap-target margin.
            width: isMobile ? 260 : 280,
            maxWidth: "calc(100vw - 32px)",
            padding: "10px 12px",
            background: "var(--card2, #1a1c20)",
            border: "1px solid rgba(255,255,255,0.14)",
            borderRadius: 6,
            boxShadow: "0 8px 24px rgba(0,0,0,0.5)",
            fontSize: "0.78rem",
            fontWeight: 400,
            lineHeight: 1.5,
            color: "var(--text)",
            textTransform: "none",
            letterSpacing: "normal",
            // Prevent text color inheriting from parent stat-tile styles
            // (e.g. some tiles set color to green/red tone).
            textAlign: "left",
          }}
        >
          <div style={{ fontWeight: 600, marginBottom: 4, color: "var(--text)" }}>
            {entry.label}
          </div>
          <div style={{ color: "var(--muted)" }}>{entry.definition}</div>
          {entry.why_it_matters && (
            <div
              style={{
                marginTop: 6,
                paddingTop: 6,
                borderTop: "1px solid rgba(255,255,255,0.08)",
                fontSize: "0.74rem",
                color: "rgba(255,255,255,0.65)",
              }}
            >
              {entry.why_it_matters}
            </div>
          )}
          {entry.range && !entry.why_it_matters && (
            <div
              style={{
                marginTop: 6,
                paddingTop: 6,
                borderTop: "1px solid rgba(255,255,255,0.08)",
                fontSize: "0.74rem",
                fontStyle: "italic",
                color: "rgba(255,255,255,0.55)",
              }}
            >
              {entry.range}
            </div>
          )}
          {/* Phase E4 (2026-05-15) — deep-link to the full glossary
              entry. Opens a new tab so the user doesn't lose context
              of the page they're on. */}
          <div
            style={{
              marginTop: 8,
              paddingTop: 6,
              borderTop: "1px solid rgba(255,255,255,0.08)",
              fontSize: "0.72rem",
            }}
          >
            <a
              href={`/glossary#term-${term}`}
              target="_blank"
              rel="noopener noreferrer"
              style={{
                color: "var(--accent, #1A8FD4)",
                textDecoration: "none",
              }}
              onClick={(e) => e.stopPropagation()}
            >
              Learn more →
            </a>
          </div>
        </span>
        </>
      )}
    </span>
  );
}
