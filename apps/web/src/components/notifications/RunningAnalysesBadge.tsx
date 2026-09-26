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

export function RunningAnalysesBadge({ railMenu = false }: { railMenu?: boolean } = {}) {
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

  // Client-side staleness: hide runs with no update in 15+ min (likely crashed)
  const STALE_MS = 15 * 60 * 1000;
  const STUCK_MS = 10 * 60 * 1000;
  const now = Date.now();
  const liveRuns = activeRuns.filter((r) => {
    const ts = r.updated_at || r.started_at;
    if (!ts) return true;
    return now - new Date(ts).getTime() < STALE_MS;
  });

  if (liveRuns.length === 0) return null;

  const hasRunning = liveRuns.some((r) => r.status === "running");

  return (
    <div ref={ref} style={{ position: railMenu ? "static" : "relative" }}>
      {railMenu ? (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className={`navRailBtn${open ? " navRailBtnActive" : ""}`}
          title={`${liveRuns.length} analysis${liveRuns.length > 1 ? "es" : ""} running`}
          aria-label={`${liveRuns.length} analyses running`}
          data-tooltip={`${liveRuns.length} analysis${liveRuns.length > 1 ? "es" : ""} running`}
          style={{ color: "var(--accent)" }}
        >
          <span
            aria-hidden
            style={{
              width: 8,
              height: 8,
              borderRadius: "50%",
              background: "var(--accent, #1A8FD4)",
              animation: hasRunning ? "dawoBadgePulse 1.6s ease-in-out infinite" : "none",
            }}
          />
          <span className="navRailLabel">{liveRuns.length} run{liveRuns.length > 1 ? "s" : ""}</span>
        </button>
      ) : (
      <button
        onClick={() => setOpen((v) => !v)}
        title={`${liveRuns.length} analysis${liveRuns.length > 1 ? "es" : ""} running`}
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
        {liveRuns.length} running
      </button>
      )}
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
            border: "1px solid var(--border)",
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
              borderBottom: "1px solid var(--border)",
            }}
          >
            Running analyses
          </div>
          {liveRuns.map((r) => {
            const elapsedSec = r.started_at
              ? Math.max(0, Math.floor((now - new Date(r.started_at).getTime()) / 1000))
              : null;
            const isStuck = elapsedSec != null && elapsedSec >= STUCK_MS / 1000;
            const stageLabel = isStuck
              ? "May be stuck"
              : r.current_stage_name || (r.status === "queued" ? "Queued" : "Starting");
            const elapsedLabel =
              elapsedSec == null
                ? ""
                : elapsedSec < 60
                  ? `${elapsedSec}s`
                  : `${Math.floor(elapsedSec / 60)}m`;
            return (
              <button
                key={r.run_id}
                onClick={() => {
                  setOpen(false);
                  if (typeof window !== "undefined") {
                    const target = `#symbol/${r.symbol}`;
                    if (window.location.hash === target) {
                      // Already on this symbol — force re-navigation by
                      // briefly clearing hash then restoring it so the
                      // hashchange listener re-processes the symbol.
                      window.location.hash = "";
                      requestAnimationFrame(() => {
                        window.location.hash = `symbol/${r.symbol}`;
                      });
                    } else {
                      window.location.hash = `symbol/${r.symbol}`;
                    }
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
                  (e.currentTarget as HTMLElement).style.background = "var(--bg-inset)";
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
                    border: isStuck
                      ? "2px solid var(--tone-warn, #e6a700)"
                      : "2px solid rgba(26, 143, 212, 0.25)",
                    borderTopColor: isStuck
                      ? "var(--tone-warn, #e6a700)"
                      : "var(--accent, #1A8FD4)",
                    animation: isStuck ? "none" : "dawoSpin 0.9s linear infinite",
                    flexShrink: 0,
                  }}
                />
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontSize: "0.84rem", fontWeight: 600 }}>{r.symbol}</div>
                  <div
                    style={{
                      fontSize: "0.72rem",
                      color: isStuck
                        ? "var(--tone-warn, #e6a700)"
                        : "var(--muted, rgba(255,255,255,0.6))",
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
