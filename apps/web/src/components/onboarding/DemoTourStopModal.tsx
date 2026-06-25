"use client";

/**
 * DemoTourStopModal — Phase D2 (2026-05-15).
 *
 * Renders a single tour stop as a corner-anchored card (NOT a full-
 * screen modal). The deeper-tour copy guides the user through a
 * feature they're ALREADY looking at, so blocking the whole screen
 * with a centered modal would defeat the purpose — they need to see
 * the page behind the card.
 *
 * Anchors bottom-right by default. Backdrop is intentionally subtle
 * (slight dim, no blur) so the underlying UI stays visible and
 * legible.
 *
 * Used by AppLayout's tour state machine; each "stop" comes from
 * `tourScripts.ts::TOUR_SCRIPTS[path][stepIndex]`.
 */

import { useEffect } from "react";
import type { TourStop, TourCta } from "./tourScripts";

type Props = {
  stop: TourStop;
  /** Current stop number, 1-indexed, for "Step N of M" display. */
  stepNumber: number;
  /** Total stops in the current path. */
  totalSteps: number;
  /** Path key (research / chat / analysis), used for the small
   *  context badge at the top of the card. */
  pathLabel: string;
  onCta: (cta: TourCta) => void;
  onClose: () => void;
};

export function DemoTourStopModal({
  stop,
  stepNumber,
  totalSteps,
  pathLabel,
  onCta,
  onClose,
}: Props) {
  // Escape closes (treat as "done" — sets the welcomed/completed flag
  // at the caller's level).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <>
      {/* Subtle backdrop — purely visual dim. 2026-05-15: removed
          pointer-events on the backdrop because the deeper-tour stops
          are explicitly designed to let the user explore the page
          underneath, but the previous full-viewport <div> blocked
          scroll wheel events (the wheel target was the backdrop, which
          has no scrollable overflow, so the page below couldn't scroll).
          Dismissal paths remain: ✕ button in the card header + Escape
          key. */}
      <div
        aria-hidden="true"
        style={{
          position: "fixed",
          inset: 0,
          background: "rgba(8, 10, 16, 0.18)",
          zIndex: 999,
          pointerEvents: "none",
        }}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={stop.title}
        style={{
          position: "fixed",
          // Bottom-right anchor with safe margins. On mobile the
          // narrow viewport pushes the card to take more of the
          // screen width but stays anchored at bottom.
          right: 16,
          bottom: 16,
          maxWidth: 420,
          width: "calc(100vw - 32px)",
          zIndex: 1001,
          background: "var(--card2, #1a1c20)",
          border: "1px solid var(--border, rgba(255,255,255,0.14))",
          borderLeft: "3px solid var(--accent, #1A8FD4)",
          borderRadius: 10,
          padding: 18,
          color: "var(--text)",
          boxShadow: "0 16px 48px rgba(0,0,0,0.6)",
        }}
      >
        {/* Header: path badge + step count + close */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            marginBottom: 8,
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              fontSize: "0.66rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--accent, #1A8FD4)",
              fontWeight: 700,
            }}
          >
            <span>{pathLabel}</span>
            {totalSteps > 1 && (
              <span
                className="rd-num"
                style={{
                  color: "var(--muted)",
                  fontWeight: 400,
                  letterSpacing: "0.04em",
                }}
              >
                · Step {stepNumber} of {totalSteps}
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close tour"
            style={{
              background: "transparent",
              border: "none",
              color: "var(--muted)",
              cursor: "pointer",
              fontSize: "1.1rem",
              lineHeight: 1,
              padding: "2px 6px",
            }}
          >
            ✕
          </button>
        </div>

        {/* Title */}
        <h3
          className="rd-display"
          style={{
            margin: "0 0 6px",
            fontSize: "1.02rem",
            fontWeight: 600,
            letterSpacing: "-0.01em",
          }}
        >
          {stop.title}
        </h3>

        {/* Lead paragraph */}
        {stop.lead && (
          <p
            style={{
              margin: "0 0 10px",
              fontSize: "0.86rem",
              color: "var(--muted)",
              lineHeight: 1.5,
            }}
          >
            {stop.lead}
          </p>
        )}

        {/* Bullets */}
        {stop.bullets && stop.bullets.length > 0 && (
          <ul
            style={{
              listStyle: "none",
              padding: 0,
              margin: "0 0 10px",
              display: "flex",
              flexDirection: "column",
              gap: 6,
            }}
          >
            {stop.bullets.map((b, i) => (
              <li
                key={i}
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 8,
                  fontSize: "0.82rem",
                  color: "var(--text)",
                  lineHeight: 1.5,
                }}
              >
                <span
                  aria-hidden="true"
                  style={{
                    flexShrink: 0,
                    width: 5,
                    height: 5,
                    borderRadius: "50%",
                    background: "var(--accent, #1A8FD4)",
                    marginTop: 8,
                  }}
                />
                <span>{b.text}</span>
              </li>
            ))}
          </ul>
        )}

        {/* Closing paragraph */}
        {stop.closing && (
          <p
            style={{
              margin: "8px 0 14px",
              fontSize: "0.82rem",
              color: "var(--muted)",
              lineHeight: 1.5,
              fontStyle: "italic",
            }}
          >
            {stop.closing}
          </p>
        )}

        {/* CTAs */}
        <div
          style={{
            display: "flex",
            gap: 8,
            justifyContent: "flex-end",
            flexWrap: "wrap",
            marginTop: stop.bullets || stop.closing ? 6 : 12,
          }}
        >
          {stop.ctas.map((cta, i) => {
            const isPrimary = cta.primary;
            return (
              <button
                key={`${cta.label}-${i}`}
                type="button"
                onClick={() => onCta(cta)}
                style={{
                  background: isPrimary ? "var(--accent, #1A8FD4)" : "transparent",
                  color: isPrimary ? "#fff" : "var(--muted)",
                  border: isPrimary
                    ? "1px solid var(--accent, #1A8FD4)"
                    : "1px solid var(--border, rgba(255,255,255,0.12))",
                  borderRadius: 7,
                  padding: "8px 14px",
                  fontSize: "0.84rem",
                  fontWeight: isPrimary ? 600 : 500,
                  cursor: "pointer",
                  fontFamily: "inherit",
                }}
              >
                {cta.label}
              </button>
            );
          })}
        </div>
      </div>
    </>
  );
}
