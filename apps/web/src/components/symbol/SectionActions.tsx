"use client";

/**
 * SectionActions — the in-context "engage & challenge the analyst" affordance.
 *
 * A small [Ask] + [Challenge ▾] pair placed in a section header (via the shared
 * `Section` shell's `actions` slot). Clicking sends a context-rich prompt to the
 * chat rail (symbol + this section + optional specifics) AND lights up the
 * section as the conversation subject (highlight + scroll_to on the command
 * bus). This is how the read-only board becomes a working session: the user
 * pushes back on the analyst right where they're reading.
 *
 * Neutral house style — no accent on the chips (they're interactive, not risk).
 */

import React, { useState } from "react";
import { usePanelCommand } from "@/providers/PanelCommandProvider";

export type ChallengeItem = { label: string; prompt: string };

const chip: React.CSSProperties = {
  fontSize: "0.66rem",
  fontWeight: 600,
  color: "var(--text-2, var(--muted))",
  background: "var(--card2, var(--card))",
  border: "1px solid var(--border)",
  borderRadius: 6,
  padding: "2px 8px",
  cursor: "pointer",
  fontFamily: "inherit",
  whiteSpace: "nowrap",
};

export function SectionActions({
  sectionId,
  label,
  symbol,
  datum,
  onAskDawo,
  challenges,
}: {
  sectionId: string;
  /** Human label, e.g. "the base scenario" / "the method weights". */
  label: string;
  symbol: string;
  /** Optional specifics surfaced in the prompt, e.g. "DCF weight 50%". */
  datum?: string;
  onAskDawo?: (prompt: string) => void;
  /** Override the default challenge menu (e.g. add "Why this weight?"). */
  challenges?: ChallengeItem[];
}) {
  const { dispatch } = usePanelCommand();
  const [open, setOpen] = useState(false);

  if (!onAskDawo) return null;

  const fire = (prompt: string) => {
    // Light up the section as the conversation subject (auto-clears ~4s) and
    // bring it into view; then ask. The bus's userScrollingRef guard prevents
    // scroll hijack.
    dispatch({ action: "highlight", targets: [{ type: "section", id: sectionId }] });
    dispatch({ action: "scroll_to", target: { type: "section", id: sectionId } });
    onAskDawo(prompt);
    setOpen(false);
  };

  const askPrompt =
    `About ${symbol}'s ${label}${datum ? ` (${datum})` : ""}: explain this and what it means for the call.`;
  const defaultChallenges: ChallengeItem[] = [
    { label: "Argue the bear", prompt: `Argue the bear case for ${symbol} on ${label} — what's the strongest reason this is wrong?` },
    { label: "What would flip you to NEGATIVE?", prompt: `For ${symbol}, what specific evidence on ${label} would flip your view to NEGATIVE?` },
    { label: "Where could you be wrong?", prompt: `On ${symbol}'s ${label}, where is Dawo most likely wrong — and what's the falsifier?` },
  ];
  const menu = challenges ?? defaultChallenges;

  return (
    <div style={{ position: "relative", display: "inline-flex", gap: 6, alignItems: "center" }}>
      <button type="button" onClick={() => fire(askPrompt)} style={chip} title={`Ask Dawo about ${label}`}>
        Ask
      </button>
      <button type="button" onClick={() => setOpen((o) => !o)} style={chip} title="Push back on the analyst">
        Challenge ▾
      </button>
      {open && (
        <>
          <div onClick={() => setOpen(false)} style={{ position: "fixed", inset: 0, zIndex: 40 }} aria-hidden />
          <div
            role="menu"
            style={{
              position: "absolute", top: "calc(100% + 4px)", right: 0, zIndex: 50,
              minWidth: 230, background: "var(--card)", border: "1px solid var(--border)",
              borderRadius: 8, boxShadow: "0 8px 24px var(--scrim, rgba(0,0,0,0.4))",
              padding: 4, display: "flex", flexDirection: "column",
            }}
          >
            {menu.map((c) => (
              <button
                key={c.label}
                type="button"
                onClick={() => fire(c.prompt)}
                style={{
                  textAlign: "left", fontSize: "0.74rem", color: "var(--text)",
                  background: "transparent", border: "none", borderRadius: 6,
                  padding: "7px 9px", cursor: "pointer", fontFamily: "inherit", whiteSpace: "nowrap",
                }}
                onMouseEnter={(e) => { (e.currentTarget.style.background = "var(--card2, var(--surface))"); }}
                onMouseLeave={(e) => { (e.currentTarget.style.background = "transparent"); }}
              >
                {c.label}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
