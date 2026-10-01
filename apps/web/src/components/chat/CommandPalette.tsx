"use client";

import React, { useState, useRef, useEffect, useMemo } from "react";
import type { ViewId } from "@/components/views/ViewSelector";

type CommandAction =
  | { type: "prompt"; prompt: string }
  | { type: "view"; view: ViewId }
  | { type: "board"; symbol?: string };

type Command = {
  cmd: string;
  label: string;
  stage: string;
  action: CommandAction;
};

const COMMANDS: Command[] = [
  // Portfolio
  { cmd: "/portfolio", label: "Review portfolio health", stage: "Portfolio", action: { type: "prompt", prompt: "Give me a full portfolio diagnostic: concentration, factor tilts, taxable gains, risk, and what needs a closer look." } },
  { cmd: "/exposure", label: "Explain hidden exposure", stage: "Portfolio", action: { type: "prompt", prompt: "Show me where my portfolio is more exposed than it looks: single names, sectors, factors, currencies, funds, and grants." } },
  { cmd: "/taxcost", label: "Map cost to reduce a holding", stage: "Portfolio", action: { type: "prompt", prompt: "Map what it would cost to reduce my largest concentrated holding: lots, gains, tax timing, wash-sale risk, and trading costs." } },
  { cmd: "/risk", label: "Stress test my portfolio", stage: "Portfolio", action: { type: "prompt", prompt: "Stress test my portfolio against historical crashes, rate shocks, and a drawdown in my largest exposure. Show impact, not instructions." } },

  // Decisions
  { cmd: "/plan", label: "Open Decisions", stage: "Decisions", action: { type: "view", view: "plan" } },
  { cmd: "/policy", label: "Draft target policy", stage: "Decisions", action: { type: "prompt", prompt: "Help me write a target policy for this portfolio. Keep it user-authored: target ranges, reasons, limits, and what I refuse to optimize." } },
  { cmd: "/path", label: "Compare paths to target", stage: "Decisions", action: { type: "prompt", prompt: "Compare paths from my current portfolio to the target I wrote. Show cost, tax timing, exposure left behind, and what each path gives up." } },
  { cmd: "/revisit", label: "Set revisit triggers", stage: "Decisions", action: { type: "prompt", prompt: "Turn my policy into revisit triggers: concentration drift, vest dates, tax-lot dates, thesis breaks, and life changes." } },

  // Holding research
  { cmd: "/holding", label: "Research one of my holdings", stage: "Holding Research", action: { type: "prompt", prompt: "Deep dive on one of my holdings: what the price assumes, the evidence behind the key drivers, and what would break the thesis." } },
  { cmd: "/compare", label: "Compare my top holdings", stage: "Holding Research", action: { type: "prompt", prompt: "Compare my largest holdings head to head: valuation, quality, concentration impact, and what each would make me watch." } },
  { cmd: "/drivers", label: "Show what price assumes", stage: "Holding Research", action: { type: "prompt", prompt: "For a holding I name, show what growth or margin the price assumes and whether the dated evidence supports that driver." } },
  { cmd: "/forensic", label: "Check accounting quality", stage: "Holding Research", action: { type: "prompt", prompt: "Run forensic and quality checks on my holdings. Flag anything that weakens the case for keeping a large position." } },
  { cmd: "/thesis", label: "Find thesis breaks", stage: "Holding Research", action: { type: "prompt", prompt: "For my largest holdings, name the specific facts that would make the thesis wrong and turn them into watch conditions." } },

  // Views
  { cmd: "/positions", label: "Switch to Positions", stage: "Views", action: { type: "view", view: "positions" } },
  { cmd: "/research", label: "Switch to Research", stage: "Views", action: { type: "view", view: "ideas" } },
  { cmd: "/saved", label: "Open decision monitor", stage: "Views", action: { type: "view", view: "saved" } },
];

type Props = {
  filter: string;
  onSelect: (action: CommandAction, cmd: string) => void;
  onClose: () => void;
  activeIndex: number;
  onChangeIndex: (i: number) => void;
};

export function CommandPalette({ filter, onSelect, onClose, activeIndex, onChangeIndex }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const activeRef = useRef<HTMLDivElement>(null);

  // Filter commands
  const filtered = useMemo(() => {
    const q = filter.replace(/^\//, "").toLowerCase();
    if (!q) return COMMANDS;
    return COMMANDS.filter(c =>
      c.cmd.toLowerCase().includes(q) ||
      c.label.toLowerCase().includes(q) ||
      c.stage.toLowerCase().includes(q)
    );
  }, [filter]);

  // Scroll active item into view
  useEffect(() => {
    activeRef.current?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  // Click outside to close
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [onClose]);

  if (filtered.length === 0) {
    return (
      <div ref={ref} style={dropdownStyle}>
        <div style={{ padding: "12px 16px", color: "var(--muted)", fontSize: "0.74rem" }}>
          No commands match "{filter}"
        </div>
      </div>
    );
  }

  // Group by stage
  let lastStage = "";
  let itemIdx = -1;

  return (
    <div ref={ref} style={dropdownStyle}>
      <div style={{ fontSize: "0.6rem", fontWeight: 700, color: "var(--muted)", padding: "6px 12px 2px", letterSpacing: "0.06em" }}>
        COMMANDS · type to filter
      </div>
      <div style={{ maxHeight: 380, overflowY: "auto", padding: "4px 0" }}>
        {filtered.map((c) => {
          itemIdx++;
          const idx = itemIdx;
          const showStage = c.stage !== lastStage;
          lastStage = c.stage;

          return (
            <React.Fragment key={c.cmd}>
              {showStage && (
                <div style={{
                  padding: "6px 12px 2px",
                  fontSize: "0.56rem",
                  fontWeight: 700,
                  color: "var(--muted)",
                  textTransform: "uppercase",
                  letterSpacing: "0.06em",
                }}>
                  {c.stage}
                </div>
              )}
              <div
                ref={idx === activeIndex ? activeRef : undefined}
                onClick={() => onSelect(c.action, c.cmd)}
                onMouseEnter={() => onChangeIndex(idx)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  padding: "5px 12px",
                  cursor: "pointer",
                  background: idx === activeIndex ? "var(--accent-bg, rgba(26,143,212,0.1))" : "transparent",
                  transition: "background 0.05s",
                }}
              >
                <span style={{
                  fontSize: "0.72rem",
                  fontWeight: 600,
                  color: idx === activeIndex ? "var(--accent, #1A8FD4)" : "var(--text)",
                  fontFamily: "monospace",
                  minWidth: 90,
                }}>
                  {c.cmd}
                </span>
                <span style={{
                  fontSize: "0.72rem",
                  color: idx === activeIndex ? "var(--text)" : "var(--muted)",
                }}>
                  {c.label}
                </span>
              </div>
            </React.Fragment>
          );
        })}
      </div>
    </div>
  );
}

export { COMMANDS };
export type { CommandAction };

const dropdownStyle: React.CSSProperties = {
  position: "absolute",
  bottom: "100%",
  left: 0,
  right: 0,
  marginBottom: 4,
  background: "var(--card)",
  border: "1px solid var(--border)",
  borderRadius: 10,
  boxShadow: "var(--elev-3, 0 8px 32px rgba(0,0,0,0.4))",
  zIndex: 99999,
  overflow: "hidden",
};
