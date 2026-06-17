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
  // Strategy
  { cmd: "/portfolio", label: "Review portfolio health", stage: "Portfolio Analysis", action: { type: "prompt", prompt: "Give me a full portfolio diagnostic — concentration, risk, factor tilts, what's working and what's not." } },
  { cmd: "/risk", label: "Full risk report", stage: "Portfolio Analysis", action: { type: "prompt", prompt: "Run a full portfolio risk report — stress tests, Monte Carlo, and historical replay. What's my worst case?" } },
  { cmd: "/exposure", label: "Sector & factor exposure", stage: "Portfolio Analysis", action: { type: "prompt", prompt: "Show me my sector exposure and factor tilts. Where am I concentrated?" } },

  // Ideas
  { cmd: "/screen", label: "Screen for stocks", stage: "Idea Discovery", action: { type: "prompt", prompt: "Screen for quality stocks: " } },
  { cmd: "/ideas", label: "Top opportunities", stage: "Idea Discovery", action: { type: "view", view: "ideas" } },
  { cmd: "/compare", label: "Compare symbols head to head", stage: "Idea Discovery", action: { type: "prompt", prompt: "Compare " } },
  { cmd: "/batch", label: "What-if scenario across several symbols", stage: "Idea Discovery", action: { type: "prompt", prompt: "What happens to these stocks if " } },
  { cmd: "/sectorscenario", label: "What-if scenario across a whole sector", stage: "Idea Discovery", action: { type: "prompt", prompt: "What happens across the " } },
  { cmd: "/flows", label: "Which sectors are seeing fund inflows / rotation", stage: "Idea Discovery", action: { type: "prompt", prompt: "Which sectors are seeing fund inflows and which are seeing outflows right now?" } },

  // Deep Dive
  { cmd: "/board", label: "Open research board for a symbol", stage: "Stock Research", action: { type: "prompt", prompt: "/board " } },
  { cmd: "/dcf", label: "Run a DCF valuation model", stage: "Stock Research", action: { type: "prompt", prompt: "Run a quick DCF on " } },
  { cmd: "/forensic", label: "Check accounting quality", stage: "Stock Research", action: { type: "prompt", prompt: "Run forensic checks on " } },
  { cmd: "/options", label: "Options market & dealer positioning", stage: "Stock Research", action: { type: "prompt", prompt: "What are options saying about " } },
  { cmd: "/verdict", label: "Get analyst verdict on a symbol", stage: "Stock Research", action: { type: "prompt", prompt: "What's your verdict on " } },
  { cmd: "/scenario", label: "What-if scenario on a symbol (e.g. 'if the drug gets approved')", stage: "Stock Research", action: { type: "prompt", prompt: "What happens to " } },
  { cmd: "/sensitivity", label: "Which assumptions move the fair value most (tornado)", stage: "Stock Research", action: { type: "prompt", prompt: "Run a sensitivity analysis on " } },
  { cmd: "/sweep", label: "Fair value across an assumption range (e.g. growth & WACC ±5pp)", stage: "Stock Research", action: { type: "prompt", prompt: "Show the fair value for " } },
  { cmd: "/reverse", label: "What growth is priced into a symbol", stage: "Stock Research", action: { type: "prompt", prompt: "What growth is the market pricing into " } },
  { cmd: "/mymodel", label: "Test your own assumptions vs Dawo's", stage: "Stock Research", action: { type: "prompt", prompt: "Compare my own assumptions for " } },
  { cmd: "/technicals", label: "Technical setup (RSI, MACD, Bollinger, OBV)", stage: "Stock Research", action: { type: "prompt", prompt: "What's the technical setup on " } },
  { cmd: "/agreement", label: "How much do analysts agree on a symbol", stage: "Stock Research", action: { type: "prompt", prompt: "How much do analysts agree on " } },
  { cmd: "/gurus", label: "Which famous investors hold a symbol", stage: "Stock Research", action: { type: "prompt", prompt: "Which famous investors hold " } },
  { cmd: "/supplychain", label: "Map customers & suppliers + concentration risk", stage: "Stock Research", action: { type: "prompt", prompt: "Map the key customers and suppliers, and customer-concentration risk, for " } },

  // Risks
  { cmd: "/stress", label: "Stress test all scenarios", stage: "Risk Assessment", action: { type: "prompt", prompt: "Stress test my portfolio against all scenarios — 2008 crash, 2020 COVID, rate shock, tech crash." } },
  { cmd: "/montecarlo", label: "Monte Carlo simulation", stage: "Risk Assessment", action: { type: "prompt", prompt: "Run a Monte Carlo simulation on my portfolio for the next 12 months." } },
  { cmd: "/replay", label: "Historical scenario replay", stage: "Risk Assessment", action: { type: "prompt", prompt: "How would my portfolio have performed in the 2020 COVID crash?" } },
  { cmd: "/bearcase", label: "Play devil's advocate", stage: "Risk Assessment", action: { type: "prompt", prompt: "Play devil's advocate on my portfolio. What am I missing? What could go wrong?" } },

  // Sizing
  { cmd: "/whatif", label: "What-if portfolio change", stage: "Position Building", action: { type: "prompt", prompt: "What if I " } },
  { cmd: "/size", label: "Position sizing calculator", stage: "Position Building", action: { type: "prompt", prompt: "How should I size a position in " } },

  // Views
  { cmd: "/positions", label: "Switch to Positions view", stage: "Views", action: { type: "view", view: "positions" } },
  { cmd: "/markets", label: "Switch to Markets view", stage: "Views", action: { type: "view", view: "sectors" } },
  { cmd: "/saved", label: "Switch to Saved view", stage: "Views", action: { type: "view", view: "saved" } },

  // IPOs
  { cmd: "/ipos", label: "Upcoming IPO calendar", stage: "IPOs", action: { type: "prompt", prompt: "What IPOs are coming up in the next few weeks? Show the calendar with price ranges, proceeds, and sectors." } },
  { cmd: "/recent-ipos", label: "Recent IPO performance", stage: "IPOs", action: { type: "prompt", prompt: "Which IPOs priced in the last 90 days, and how are they trading versus their offer price?" } },
  { cmd: "/ipo-verdict", label: "IPO analyst verdict on a symbol", stage: "IPOs", action: { type: "prompt", prompt: "What's your IPO verdict on " } },
  { cmd: "/s1", label: "Scan an S-1's risk factors", stage: "IPOs", action: { type: "prompt", prompt: "Scan the S-1 and pull the top risk factors for " } },
  { cmd: "/lockup", label: "IPO lockup expiry risk", stage: "IPOs", action: { type: "prompt", prompt: "When does the lockup expire, and how much does float expand, for " } },
  { cmd: "/ipo-watchlist", label: "Pre-IPO radar / watchlist", stage: "IPOs", action: { type: "prompt", prompt: "Show me the pre-IPO watchlist — which companies are closest to filing or pricing?" } },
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
