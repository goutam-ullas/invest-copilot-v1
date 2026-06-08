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

  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      gap: 4,
      padding: "4px 16px",
      borderBottom: "1px solid var(--border-soft, var(--border))",
      flexShrink: 0,
      flexWrap: "wrap",
      // Match the left view-tabs bar's height (33.5px) so this RESEARCH strip's
      // bottom border lines up with the left bar's underline. Content stays
      // vertically centered via align-items:center; border-box is the global default.
      minHeight: 33.5,
      boxSizing: "border-box",
    }}>
      <span style={{ fontSize: "0.56rem", fontWeight: 700, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.06em", marginRight: 4 }}>
        Research
      </span>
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
              gap: 3,
              padding: "2px 6px",
              borderRadius: 3,
              fontSize: "0.6rem",
              fontWeight: done ? 400 : 500,
              border: "none",
              background: done ? "transparent" : "transparent",
              color: done ? "var(--muted)" : "var(--accent, #1A8FD4)",
              cursor: done ? "default" : "pointer",
              fontFamily: "inherit",
              opacity: done ? 0.6 : 1,
              transition: "background 0.1s",
            }}
            onMouseEnter={(e) => { if (!done) e.currentTarget.style.background = "var(--accent-bg, rgba(26,143,212,0.08))"; }}
            onMouseLeave={(e) => { e.currentTarget.style.background = "transparent"; }}
            title={done ? `${check.label} completed` : `Run ${check.label} on ${symbol}`}
          >
            <span style={{ fontSize: "0.56rem" }}>{done ? "✓" : "○"}</span>
            {check.label}
          </button>
        );
      })}
    </div>
  );
}
