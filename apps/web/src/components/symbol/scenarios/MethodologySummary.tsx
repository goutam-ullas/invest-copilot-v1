"use client";

/**
 * MethodologySummary — 2026-05-15.
 *
 * One-line compact version of MethodologyFrame, used at the top of
 * the Thesis tab to set context BEFORE the user reads the scenario
 * walkthrough: "We frame [SYMBOL] as [business_model] · valuation is
 * a [approach] blend."
 *
 * The full breakdown (drivers, method weights, modeling rationale,
 * method limits) lives on the Valuation & Quality tab so the Thesis
 * tab stays narrative-led. This summary acts as a hand-off — short
 * enough to read in one glance, links the reader to the deep view.
 */

import React from "react";
import type { ModelingFrame } from "@/lib/symbolTypes";
import { prettifyEnum } from "../shared/labelFormat";
import { TYPE, RADIUS, SPACE, SURFACE } from "../system/tokens";

export type MethodologySummaryProps = {
  frame?: ModelingFrame | null;
  approachDescription?: string | null;
};

export function MethodologySummary({
  frame,
  approachDescription,
}: MethodologySummaryProps) {
  if (!frame && !approachDescription) return null;
  const frameLabel = frame?.business_model ? prettifyEnum(frame.business_model) : null;

  // Build the summary sentence in parts so each is optional.
  const parts: React.ReactNode[] = [];
  if (frameLabel) {
    parts.push(
      <span key="frame">
        <span style={TYPE.microLabel}>Frame: </span>
        <strong style={{ color: "var(--text)" }}>{frameLabel}</strong>
      </span>,
    );
  }
  if (approachDescription) {
    parts.push(
      <span key="approach" style={{ color: "var(--muted)" }}>
        {approachDescription}
      </span>,
    );
  }
  if (parts.length === 0) return null;

  return (
    <div
      style={{
        display: "flex",
        flexWrap: "wrap",
        alignItems: "center",
        gap: SPACE.md,
        padding: "8px 12px",
        background: SURFACE.card2,
        border: `1px solid ${SURFACE.border}`,
        borderRadius: RADIUS.inner,
        ...TYPE.body,
      }}
    >
      {parts.map((p, i) => (
        <React.Fragment key={i}>
          {i > 0 && <span style={{ color: "var(--muted)", opacity: 0.5 }}>·</span>}
          {p}
        </React.Fragment>
      ))}
      <span style={{ flex: 1 }} />
      <a
        href="#valuation"
        style={{ ...TYPE.caption, color: "var(--accent-text, #1A8FD4)", textDecoration: "none" }}
      >
        Full methodology →
      </a>
    </div>
  );
}
