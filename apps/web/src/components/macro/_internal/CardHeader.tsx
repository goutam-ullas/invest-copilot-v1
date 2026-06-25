"use client";

/**
 * CardHeader — shared section title row for every Macro tab card.
 *
 * Renders a single uniform header: uppercase title (~0.74rem,
 * letter-spaced) on the left, optional Jargon (?) icon, optional
 * right slot (e.g. "as of <date>" timestamp).
 *
 * Replaces 7 different ad-hoc header treatments across the macro
 * components.
 */

import React from "react";
import { Jargon } from "@/components/shared/Jargon";
import type { GlossaryTerm } from "@/lib/glossary";
import { FONT } from "../_tokens";

type Props = {
  title: string;
  jargonTerm?: GlossaryTerm;
  /** Optional right-aligned slot for timestamps, badges, etc. */
  right?: React.ReactNode;
};

export function CardHeader({ title, jargonTerm, right }: Props) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 8,
      }}
    >
      <div
        className="rd-sechead"
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          fontSize: FONT.sm,
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          fontWeight: 700,
          color: "var(--text)",
          flex: 1,
          minWidth: 0,
        }}
      >
        <span
          style={{
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
            minWidth: 0,
          }}
        >
          {title}
        </span>
        {jargonTerm && <Jargon term={jargonTerm} iconOnly />}
      </div>
      {right && (
        <div
          style={{
            fontSize: "0.7rem",
            color: "var(--muted)",
            fontWeight: 500,
            flexShrink: 0,
            whiteSpace: "nowrap",
          }}
        >
          {right}
        </div>
      )}
    </div>
  );
}
