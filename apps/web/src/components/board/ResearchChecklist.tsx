"use client";

import React, { useState, useEffect } from "react";

const CHECKS = [
  { id: "verdict", label: "Verdict", prompt: "What's your verdict on " },
  { id: "valuation", label: "Valuation", prompt: "Run a quick DCF on " },
  { id: "forensic", label: "Forensic", prompt: "Run forensic checks on " },
  { id: "stress", label: "Stress Test", prompt: "Stress test " },
  { id: "options", label: "Options", prompt: "What are options saying about " },
  { id: "sizing", label: "Sizing", prompt: "How should I size a position in " },
];

type Props = {
  symbol: string;
  onRunAnalysis: (prompt: string) => void;
};

/**
 * ResearchChecklist — per-symbol completeness strip.
 * Shows which analyses have been done and which are still open.
 * Open items are clickable → triggers the analysis.
 */
export function ResearchChecklist({ symbol, onRunAnalysis }: Props) {
  const [completed, setCompleted] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const { analystResearch } = await import("@/lib/client");
        const r = await analystResearch(symbol) as any;
        if (cancelled) return;
        const done = new Set<string>();
        if (r) {
          const res = r?.research || r;
          if (res?.analyst_view || res?.view) done.add("verdict");
          if (res?.target_base || res?.scenarios) done.add("valuation");
          if (res?.forensic_flags !== undefined || res?.piotroski_f !== undefined) done.add("forensic");
          // Stress/options/sizing can't be detected from analyst_research — they're session tools
        }
        setCompleted(done);
      } catch {}
      if (!cancelled) setLoading(false);
    })();
    return () => { cancelled = true; };
  }, [symbol]);

  // Also track session tools
  useEffect(() => {
    const handler = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      if (detail?.symbol?.toUpperCase() === symbol.toUpperCase() && detail?.tool) {
        const toolMap: Record<string, string> = {
          get_la_verdict: "verdict",
          valuation_deep_dive: "valuation",
          quick_dcf: "valuation",
          forensic_check: "forensic",
          stress_test: "stress",
          options_deep_dive: "options",
          position_sizing: "sizing",
          portfolio_what_if: "sizing",
        };
        const checkId = toolMap[detail.tool];
        if (checkId) setCompleted(prev => new Set(prev).add(checkId));
      }
    };
    window.addEventListener("dawo-tool-complete", handler);
    return () => window.removeEventListener("dawo-tool-complete", handler);
  }, [symbol]);

  if (loading) return null;

  // Demoted to a coverage-STATUS strip (not a tab bar). It used to read as a
  // second set of tabs above the real section rail — same shape, different
  // labels — so users couldn't tell which was the nav. Now it's a quiet
  // "Analysis covered:" line: a leading status label, ✓/○ chips that read as
  // state (done = muted, open = a faint dotted run-it affordance), and no
  // tab-style bottom border or accent fills competing with the rail's underline.
  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      gap: 8,
      padding: "5px 16px 3px",
      flexShrink: 0,
      flexWrap: "wrap",
      boxSizing: "border-box",
    }}>
      <span style={{ fontSize: "0.58rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.07em", marginRight: 2, opacity: 0.85 }}>
        Analysis covered
      </span>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        {CHECKS.map(check => {
          const done = completed.has(check.id);
          return (
            <button
              key={check.id}
              type="button"
              onClick={done ? undefined : () => onRunAnalysis(check.prompt + symbol)}
              disabled={done}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
                padding: 0,
                border: "none",
                background: "transparent",
                fontSize: "0.62rem",
                fontWeight: 400,
                color: "var(--muted)",
                cursor: done ? "default" : "pointer",
                fontFamily: "inherit",
                // Open items read as a faint "you can run this" affordance via a
                // dotted underline — never an accent-filled tab.
                textDecoration: done ? "none" : "underline dotted",
                textUnderlineOffset: 3,
                textDecorationColor: "var(--border-strong, var(--border))",
                opacity: done ? 0.7 : 0.92,
              }}
              onMouseEnter={(e) => { if (!done) e.currentTarget.style.color = "var(--text-2, var(--text))"; }}
              onMouseLeave={(e) => { e.currentTarget.style.color = "var(--muted)"; }}
              title={done ? `${check.label} — covered` : `Run ${check.label} on ${symbol}`}
            >
              <span style={{ fontSize: "0.62rem", color: done ? "var(--tone-good, #4ade80)" : "var(--muted)" }}>{done ? "✓" : "○"}</span>
              {check.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}
