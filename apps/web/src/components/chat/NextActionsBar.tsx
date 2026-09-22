"use client";

import React from "react";

type Props = {
  actions: string[];
  stage?: string | null;
  onActionClick: (text: string) => void;
};

const NEXT_STAGE_LABEL: Record<string, string> = {
  strategy: "Research",
  idea_generation: "Deep Dive",
  deep_dive: "Risks",
  risks: "Contrarian",
  contrarian: "Sizing",
  sizing: "Finalize",
  finalize: "Strategy",
};

export function NextActionsBar({ actions, stage, onActionClick }: Props) {
  if (!actions || actions.length === 0) return null;

  const nextLabel = stage ? NEXT_STAGE_LABEL[stage] : null;

  return (
    <div style={{
      display: "flex",
      flexWrap: "wrap",
      alignItems: "center",
      gap: 6,
      padding: "6px 0 2px 28px",
    }}>
      {nextLabel && (
        <span style={{
          fontSize: "0.58rem",
          fontWeight: 700,
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          color: "var(--muted)",
          marginRight: 2,
        }}>
          Next: {nextLabel} →
        </span>
      )}
      {actions.map((text, i) => (
        <button
          key={i}
          type="button"
          onClick={() => onActionClick(text)}
          style={{
            padding: "3px 10px",
            borderRadius: 16,
            fontSize: "0.72rem",
            fontWeight: 500,
            border: "1px solid var(--border, rgba(255,255,255,0.12))",
            background: "var(--bg-inset, var(--card))",
            color: "var(--text-2, var(--text))",
            cursor: "pointer",
            fontFamily: "inherit",
            lineHeight: 1.4,
            transition: "border-color 0.15s",
          }}
          onMouseEnter={(e) => {
            (e.target as HTMLButtonElement).style.borderColor =
              "var(--border-strong, rgba(255,255,255,0.25))";
          }}
          onMouseLeave={(e) => {
            (e.target as HTMLButtonElement).style.borderColor =
              "var(--border, rgba(255,255,255,0.12))";
          }}
        >
          {text}
        </button>
      ))}
    </div>
  );
}
