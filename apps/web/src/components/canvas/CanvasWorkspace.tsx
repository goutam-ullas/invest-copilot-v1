"use client";

import React, { useEffect, useRef, type ReactNode } from "react";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { CanvasPanel, MinimizedPanel } from "./CanvasPanel";

// Panel width hints for 2-column grid on wide screens
const PANEL_WIDTH: Record<string, "full" | "half"> = {
  stress_test: "full",
  monte_carlo_simulation: "full",
  natural_language_screen: "full",
  compare_symbols: "full",
  get_la_verdict: "full",
  portfolio_summary: "full",
  portfolio_what_if: "full",
  quick_dcf: "full",
  valuation_deep_dive: "full",
  historical_scenario_replay: "full",
  concentration_analysis: "half",
  factor_attribution: "half",
  forensic_check: "half",
  position_sizing: "half",
  estimate_momentum: "half",
  earnings_prediction: "half",
  peer_comparison: "half",
  get_opportunities: "full",
};

type Props = {
  defaultScreen: ReactNode;
  onAskDawo?: (text: string) => void;
  onOpenResearch?: (symbol: string) => void;
};

export function CanvasWorkspace({ defaultScreen, onAskDawo, onOpenResearch }: Props) {
  const { canvasPanels, dispatch } = usePanelCommand();
  const latestPanelRef = useRef<string | null>(null);
  const stackRef = useRef<HTMLDivElement>(null);

  const activePanels = canvasPanels.filter(p => !p.minimized);
  const minimizedPanels = canvasPanels.filter(p => p.minimized);

  // Auto-scroll to newest panel when it appears
  useEffect(() => {
    if (activePanels.length === 0) return;
    const newest = activePanels[0];
    if (newest.id !== latestPanelRef.current) {
      latestPanelRef.current = newest.id;
      requestAnimationFrame(() => {
        stackRef.current?.scrollTo({ top: 0, behavior: "smooth" });
      });
    }
  }, [activePanels]);

  if (canvasPanels.length === 0) {
    return <>{defaultScreen}</>;
  }

  return (
    <div style={{
      display: "flex",
      flexDirection: "column",
      height: "100%",
      overflow: "hidden",
    }}>
      {/* Breadcrumb strip */}
      <div style={{
        display: "flex",
        alignItems: "center",
        gap: 8,
        padding: "6px 16px",
        borderBottom: "1px solid var(--border-soft, var(--border))",
        background: "var(--bg)",
        minHeight: 32,
        flexShrink: 0,
      }}>
        <button
          type="button"
          onClick={() => dispatch({ action: "clear_panels" })}
          style={{
            background: "transparent",
            border: "1px solid var(--border)",
            borderRadius: 5,
            padding: "2px 8px",
            fontSize: "0.68rem",
            fontWeight: 600,
            color: "var(--text-2)",
            cursor: "pointer",
            fontFamily: "inherit",
          }}
        >
          ← Back
        </button>
        <span style={{
          fontSize: "0.64rem",
          fontWeight: 700,
          letterSpacing: "0.06em",
          textTransform: "uppercase",
          color: "var(--muted)",
        }}>
          Canvas · {canvasPanels.length} panel{canvasPanels.length !== 1 ? "s" : ""}
        </span>

        {/* Minimized panel chips */}
        {minimizedPanels.length > 0 && (
          <div style={{ display: "flex", gap: 4, marginLeft: "auto", flexWrap: "wrap" }}>
            {minimizedPanels.map(p => (
              <MinimizedPanel key={p.id} panel={p} />
            ))}
          </div>
        )}
      </div>

      {/* Panel grid — 2 columns on wide screens, 1 column otherwise */}
      <div
        ref={stackRef}
        style={{
          flex: 1,
          overflow: "auto",
          padding: "12px 16px",
        }}
      >
        <div style={{
          display: "grid",
          gridTemplateColumns: typeof window !== "undefined" && window.innerWidth > 1400 && activePanels.length > 1 ? "1fr 1fr" : "1fr",
          gap: 12,
        }}>
        {activePanels.map(panel => (
          <div key={panel.id} style={{
            gridColumn: PANEL_WIDTH[panel.tool] === "full" ? "1 / -1" : undefined,
          }}>
          <CanvasPanel
            panel={panel}
            onAskDawo={onAskDawo}
            onOpenResearch={onOpenResearch}
          />
          </div>
        ))}
        </div>
      </div>
    </div>
  );
}
