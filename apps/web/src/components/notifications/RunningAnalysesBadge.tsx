"use client";

/**
 * RunningAnalysesBadge — Phase C.1 of the deep-research UX rework
 * (2026-05-20).
 *
 * Compact TopNav indicator that shows how many Lead Analyst runs the
 * user has in flight, and clicks to open a dropdown listing each
 * running symbol. Clicking a symbol navigates to its detail page
 * where the stage-by-stage checklist (Phase B) renders.
 *
 * The badge is hidden when no runs are active so it doesn't add chrome
 * during normal use. The dot pulses gently while at least one run is
 * running (not just queued).
 */

import { useEffect, useRef, useState } from "react";
import { useAnalysisRuns } from "@/providers/AnalysisRunsProvider";

export function RunningAnalysesBadge() {
  const { activeRuns } = useAnalysisRuns();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);

  // Close on outside click
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (!ref.current) return;
      if (!ref.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", onClick);
    return () => window.removeEventListener("mousedown", onClick);
  }, [open]);

  if (activeRuns.length === 0) return null;

  const hasRunning = activeRuns.some((r) => r.status === "running");

  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button
        onClick={() => setOpen((v) => !v)}
        title={`${activeRuns.length} analysis${activeRuns.length > 1 ? "es" : ""} running`}
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
          padding: "5px 10px",
          fontSize: "0.74rem",
          fontWeight: 600,
          borderRadius: 999,
          border: "1px solid rgba(26, 143, 212, 0.4)",
          background: "rgba(26, 143, 212, 0.10)",
          color: "var(--accent, #1A8FD4)",
          cursor: "pointer",
          whiteSpace: "nowrap",
        }}
      >
        <span
          aria-hidden
          style={{
            width: 7,
            height: 7,
            borderRadius: "50%",
            background: "var(--accent, #1A8FD4)",
            animation: hasRunning ? "dawoBadgePulse 1.6s ease-in-out infinite" : "none",
          }}
        />
        {activeRuns.length} running
      </button>
      {open && (
        <div
          style={{
            position: "absolute",
            top: "calc(100% + 6px)",
            right: 0,
            zIndex: 60,
            minWidth: 280,
            maxWidth: 360,
            background: "var(--surface, #11141a)",
            border: "1px solid rgba(255, 255, 255, 0.10)",
            borderRadius: 8,
            padding: "8px 0",
            boxShadow: "0 10px 32px rgba(0,0,0,0.32)",
          }}
        >
          <div
            style={{
              padding: "4px 12px 8px",
              fontSize: "0.66rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--muted, rgba(255,255,255,0.55))",
              fontWeight: 700,
              borderBottom: "1px solid rgba(255,255,255,0.06)",
            }}
          >
            Running analyses
          </div>
          {activeRuns.map((r) => {
            const stageLabel = r.current_stage_name || (r.status === "queued" ? "Queued" : "Starting");
            const elapsedSec = r.started_at
              ? Math.max(0, Math.floor((Date.now() - new Date(r.started_at).getTime()) / 1000))
              : null;
            const elapsedLabel =
              elapsedSec == null
                ? ""
                : elapsedSec < 60
                  ? `${elapsedSec}s`
                  : `${Math.floor(elapsedSec / 60)}m ${elapsedSec % 60}s`;
            return (
              <button
                key={r.run_id}
                onClick={() => {
                  setOpen(false);
                  if (typeof window !== "undefined") {
                    window.location.hash = `symbol/${r.symbol}`;
                  }
                }}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                  width: "100%",
                  padding: "8px 12px",
                  background: "transparent",
                  border: "none",
                  textAlign: "left",
                  cursor: "pointer",
                  color: "var(--text)",
                }}
                onMouseEnter={(e) => {
                  (e.currentTarget as HTMLElement).style.background = "rgba(255,255,255,0.05)";
                }}
                onMouseLeave={(e) => {
                  (e.currentTarget as HTMLElement).style.background = "transparent";
                }}
              >
                <div
                  aria-hidden
                  style={{
                    width: 12,
                    height: 12,
                    borderRadius: "50%",
                    border: "2px solid rgba(26, 143, 212, 0.25)",
                    borderTopColor: "var(--accent, #1A8FD4)",
                    animation: "dawoSpin 0.9s linear infinite",
                    flexShrink: 0,
                  }}
                />
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontSize: "0.84rem", fontWeight: 600 }}>{r.symbol}</div>
                  <div
                    style={{
                      fontSize: "0.72rem",
                      color: "var(--muted, rgba(255,255,255,0.6))",
                      overflow: "hidden",
                      textOverflow: "ellipsis",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {stageLabel}
                    {elapsedLabel && ` · ${elapsedLabel}`}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      )}
      <style>{`
        @keyframes dawoBadgePulse {
          0%, 100% { opacity: 1; }
          50% { opacity: 0.4; }
        }
      `}</style>
    </div>
  );
}
