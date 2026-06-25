"use client";

import React, { useState, useCallback } from "react";
import { usePanelCommand, type CanvasPanel as CanvasPanelType } from "@/providers/PanelCommandProvider";
import { RiskToolResultCard, hasRichRenderer } from "@/components/chat/RiskToolResultCard";
import { CompareResultCard } from "@/components/chat/CompareResultCard";
import { ScreenerResultsTable } from "@/components/chat/ScreenerResultsTable";
import { PortfolioSummaryResult } from "@/components/chat/PortfolioSummaryResult";
import { ForensicResultCard } from "@/components/chat/ForensicResultCard";
import { GenericToolResult } from "@/components/chat/GenericToolResult";
import { ResearchPlanCard } from "@/components/chat/ResearchPlanCard";
import { SensitivityCard, ReverseDcfCard, SweepCard, BatchWhatIfCard } from "@/components/chat/AnalysisResultCards";
import { WhatIfResultCard } from "@/components/chat/WhatIfResultCard";
import { ModelDiffCard } from "@/components/chat/ModelDiffCard";
import { ValuationPanel } from "./ValuationPanel";
import { OptionsSignalCard } from "./OptionsSignalCard";

const TOOL_ICON: Record<string, string> = {
  stress_test: "⚡",
  monte_carlo_simulation: "📊",
  historical_scenario_replay: "📜",
  compare_symbols: "⚖️",
  natural_language_screen: "🔍",
  portfolio_summary: "📋",
  concentration_analysis: "🎯",
  forensic_check: "🔬",
  factor_attribution: "📐",
  peer_comparison: "👥",
  valuation_deep_dive: "💎",
  get_la_verdict: "📝",
  portfolio_what_if: "🔄",
  position_sizing: "📏",
  get_opportunities: "💡",
  estimate_momentum: "📈",
  earnings_prediction: "🎯",
  filing_evidence: "📑",
};

type Props = {
  panel: CanvasPanelType;
  onAskDawo?: (text: string) => void;
  onOpenResearch?: (symbol: string) => void;
  /** When provided, the header ✕ calls this instead of the grid's remove_panel
   *  — used by the single-focus working surface so ✕ clears the focus. */
  onClose?: () => void;
  /** Hide the minimize (▾) control — the focus surface has no dock to minimize to. */
  hideMinimize?: boolean;
  /** Pin/unpin toggle for the focus surface's pin strip. Shows a 📌 control. */
  onPin?: () => void;
  pinned?: boolean;
};

export function CanvasPanel({ panel, onAskDawo, onOpenResearch, onClose, hideMinimize, onPin, pinned }: Props) {
  const { dispatch } = usePanelCommand();
  const [askInput, setAskInput] = useState("");

  const handleAsk = useCallback(() => {
    if (!askInput.trim() || !onAskDawo) return;
    const context = panel.symbol
      ? `[Re: ${panel.title} for ${panel.symbol}] `
      : `[Re: ${panel.title}] `;
    onAskDawo(context + askInput.trim());
    setAskInput("");
  }, [askInput, onAskDawo, panel.title, panel.symbol]);

  const icon = TOOL_ICON[panel.tool] || "📊";

  return (
    <div style={{
      background: "var(--card)",
      border: "1px solid var(--border)",
      borderRadius: 10,
      overflow: "hidden",
      display: "flex",
      flexDirection: "column",
    }}>
      {/* Header */}
      <div style={{
        display: "flex",
        alignItems: "center",
        gap: 8,
        padding: "8px 12px",
        borderBottom: "1px solid var(--border-soft, var(--border))",
        background: "var(--card2, var(--card))",
        minHeight: 36,
      }}>
        <span style={{ fontSize: "0.82rem" }}>{icon}</span>
        <span className="rd-display" style={{
          flex: 1,
          fontSize: "0.78rem",
          fontWeight: 600,
          color: "var(--text)",
          whiteSpace: "nowrap",
          overflow: "hidden",
          textOverflow: "ellipsis",
        }}>
          {panel.title}
          {panel.symbol && (
            <span style={{ color: "var(--muted)", fontWeight: 400, marginLeft: 6 }}>
              · {panel.symbol}
            </span>
          )}
        </span>
        {onPin && (
          <button
            type="button"
            onClick={onPin}
            title={pinned ? "Unpin from strip" : "Pin to strip"}
            style={{ ...headerBtnStyle, color: pinned ? "var(--accent)" : "var(--muted)", fontWeight: 600, fontSize: "0.66rem" }}
          >
            {pinned ? "📌 Pinned" : "📌 Pin"}
          </button>
        )}
        {!hideMinimize && (
          <button
            type="button"
            onClick={() => dispatch({ action: "minimize_panel", id: panel.id })}
            title="Minimize"
            style={headerBtnStyle}
          >
            ▾
          </button>
        )}
        <button
          type="button"
          onClick={() => (onClose ? onClose() : dispatch({ action: "remove_panel", id: panel.id }))}
          title="Close"
          style={headerBtnStyle}
        >
          ✕
        </button>
      </div>

      {/* Body — route to the existing result component */}
      <div style={{ padding: "12px 16px", overflow: "auto" }}>
        <PanelBody panel={panel} onOpenResearch={onOpenResearch} onAskDawo={onAskDawo} />
      </div>

      {/* Footer — Ask Dawo about this panel */}
      {onAskDawo && (
        <div style={{
          display: "flex",
          gap: 6,
          padding: "6px 12px 8px",
          borderTop: "1px solid var(--border-soft, var(--border))",
        }}>
          <input
            type="text"
            value={askInput}
            onChange={(e) => setAskInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") handleAsk(); }}
            placeholder="Ask Dawo about this..."
            style={{
              flex: 1,
              background: "var(--input-bg, var(--bg))",
              border: "1px solid var(--border)",
              borderRadius: 6,
              padding: "4px 8px",
              fontSize: "0.74rem",
              color: "var(--text)",
              fontFamily: "inherit",
              outline: "none",
            }}
          />
          <button
            type="button"
            onClick={handleAsk}
            disabled={!askInput.trim()}
            style={{
              padding: "4px 10px",
              borderRadius: 6,
              fontSize: "0.72rem",
              fontWeight: 600,
              border: "1px solid var(--border)",
              background: "var(--card2, var(--card))",
              color: "var(--text-2, var(--text))",
              cursor: askInput.trim() ? "pointer" : "default",
              opacity: askInput.trim() ? 1 : 0.4,
              fontFamily: "inherit",
            }}
          >
            Ask
          </button>
        </div>
      )}
    </div>
  );
}

function PanelBody({ panel, onOpenResearch, onAskDawo }: {
  panel: CanvasPanelType;
  onOpenResearch?: (symbol: string) => void;
  onAskDawo?: (text: string) => void;
}) {
  const data = panel.data;
  if (!data) return <div style={{ color: "var(--muted)", fontSize: "0.8rem" }}>No data</div>;

  // Valuation tools get interactive sliders + sensitivity heatmap. When the
  // panel was opened from a copilot what-if, `panel.whatif` pre-applies the
  // mapped overrides (provenance shown).
  if (panel.tool === "get_la_verdict" || panel.tool === "valuation_deep_dive" || panel.tool === "quick_dcf") {
    return <ValuationPanel data={data} symbol={panel.symbol} whatif={panel.whatif} onAskDawo={onAskDawo} onOpenResearch={onOpenResearch} />;
  }

  // Options deep dive gets its own rich card
  if (panel.tool === "options_deep_dive") {
    return <OptionsSignalCard data={data} symbol={panel.symbol} />;
  }

  if (hasRichRenderer(panel.tool)) {
    return (
      <RiskToolResultCard
        tool={panel.tool}
        result={data}
        onOpenResearch={onOpenResearch}
        onAskDawo={onAskDawo ? (q: string) => onAskDawo(q) : undefined}
      />
    );
  }

  if (panel.tool === "compare_symbols") {
    return <CompareResultCard data={data} onOpenResearch={onOpenResearch} />;
  }

  if (panel.tool === "natural_language_screen" && Array.isArray(data.results)) {
    return (
      <ScreenerResultsTable
        results={data.results}
        totalMatches={data.total_matches}
        query={data.query}
        onOpenResearch={onOpenResearch}
      />
    );
  }

  if (panel.tool === "portfolio_summary") {
    return <PortfolioSummaryResult data={data} />;
  }

  if (panel.tool === "forensic_check") {
    return <ForensicResultCard data={data} onOpenResearch={onOpenResearch} />;
  }

  if (panel.tool === "run_research_plan") {
    return <ResearchPlanCard result={data} />;
  }

  if (panel.tool === "sensitivity_analysis") {
    return <SensitivityCard result={data} />;
  }

  if (panel.tool === "reverse_dcf") {
    return <ReverseDcfCard result={data} />;
  }

  if (panel.tool === "whatif_valuation") {
    return <WhatIfResultCard result={data} />;
  }

  if (panel.tool === "assumption_sweep") {
    return <SweepCard result={data} />;
  }

  if (panel.tool === "compare_my_assumptions") {
    return <ModelDiffCard result={data} />;
  }

  if (panel.tool === "batch_whatif" || panel.tool === "sector_whatif") {
    return <BatchWhatIfCard result={data} />;
  }

  return <GenericToolResult result={data} />;
}

export function MinimizedPanel({ panel }: { panel: CanvasPanelType }) {
  const { dispatch } = usePanelCommand();
  const icon = TOOL_ICON[panel.tool] || "📊";

  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 0 }}>
      <button
        type="button"
        onClick={() => dispatch({ action: "focus_panel", id: panel.id })}
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 4,
          padding: "3px 10px 3px 8px",
          borderRadius: "6px 0 0 6px",
          fontSize: "0.68rem",
          fontWeight: 500,
          border: "1px solid var(--border)",
          borderRight: "none",
          background: "var(--card2, var(--card))",
          color: "var(--text-2)",
          cursor: "pointer",
          fontFamily: "inherit",
          transition: "background 0.15s",
        }}
        onMouseEnter={(e) => { (e.currentTarget as HTMLButtonElement).style.background = "var(--accent-bg)"; }}
        onMouseLeave={(e) => { (e.currentTarget as HTMLButtonElement).style.background = "var(--card2, var(--card))"; }}
      >
        <span>{icon}</span>
        <span>{panel.title}</span>
        {panel.symbol && <span style={{ color: "var(--muted)", marginLeft: 2 }}>· {panel.symbol}</span>}
      </button>
      <button
        type="button"
        onClick={() => dispatch({ action: "remove_panel", id: panel.id })}
        title="Close"
        style={{
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          width: 22,
          padding: "3px 0",
          borderRadius: "0 6px 6px 0",
          fontSize: "0.6rem",
          border: "1px solid var(--border)",
          borderLeft: "none",
          background: "var(--card2, var(--card))",
          color: "var(--muted)",
          cursor: "pointer",
          fontFamily: "inherit",
          transition: "color 0.15s",
        }}
        onMouseEnter={(e) => { (e.currentTarget as HTMLButtonElement).style.color = "var(--tone-bad, #f87171)"; }}
        onMouseLeave={(e) => { (e.currentTarget as HTMLButtonElement).style.color = "var(--muted)"; }}
      >
        ✕
      </button>
    </span>
  );
}

const headerBtnStyle: React.CSSProperties = {
  background: "transparent",
  border: "none",
  color: "var(--muted)",
  cursor: "pointer",
  fontSize: "0.72rem",
  padding: "2px 4px",
  borderRadius: 4,
  lineHeight: 1,
  fontFamily: "inherit",
};
