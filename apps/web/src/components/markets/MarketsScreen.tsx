"use client";

/**
 * MarketsScreen — Macro Research Desk, the "Markets" READ front page (the
 * macro desk surfaced as the Markets rail item). Leads with the house
 * decision-read; the deep indicator panel is demoted below the fold. Deploy is
 * folded in — reached via the house view's "Ready to deploy →" CTA, not its own
 * rail item.
 *
 * One scroll, top to bottom:
 *   1. MacroViewRead         — the house macro view as a decision-read (regime +
 *                              where Dawo differs from consensus + froth/tail +
 *                              lean-into/avoid). Its CTA jumps to #deploy (ACT).
 *   2. RegimeSectorPlaybook  — the base-rate layer: regime-conditional 12m
 *                              sector forward returns, ranked, with favored/avoid
 *                              badges keyed to the house view.
 *   3. SectorScorecard /     — the live sectors scorecard with the selectedSector
 *      SectorDetailPage         drill-down (composite / rotation / valuation).
 *   4. MacroResearchPanel    — the full 11-category macro indicators, collapsed
 *                              below the fold (demoted; pure wrapper).
 *
 * useRedesign()-gated by the caller (AppLayout mounts this only under `rd`).
 * Research-not-advice throughout. Every fetch soft404 → null with a quiet
 * "house view updating" fallback (mirrors DeployScreen's resilience).
 */

import React, { useEffect, useState } from "react";
import { getMacroView, getRegimeOutcomes } from "@/lib/client";
import { trackEvent } from "@/providers/PostHogProvider";
import type { MacroView, RegimeOutcomes } from "@/lib/types";
import type { Screen } from "@/components/layout/AppLayout";
import { MacroViewRead } from "@/components/deploy/MacroViewRead";
import { RegimeSectorPlaybook } from "./RegimeSectorPlaybook";
import { SectorScorecard } from "@/components/sectors/SectorScorecard";
import { SectorDetailPage } from "@/components/sectors/SectorDetailPage";
import { MacroResearchPanel } from "@/components/research/MacroResearchPanel";

const REGION = "us";

type Props = {
  /** railNavigate / navigate — used to jump to #deploy from the house view CTA. */
  onNavigate?: (s: Screen) => void;
  /** Open a symbol research board (sector drill-down → company research). */
  onOpenResearch?: (symbol: string) => void;
};

function ScreenHeader() {
  return (
    <header style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <h1
        className="rd-display"
        style={{ margin: 0, fontSize: "1.55rem", fontWeight: 700, color: "var(--text)", letterSpacing: "-0.01em" }}
      >
        Markets
      </h1>
      <p style={{ margin: 0, fontSize: "0.9rem", color: "var(--muted)", lineHeight: 1.55, maxWidth: 620 }}>
        Dawo&apos;s read of the regime — where it differs from consensus, the historical base rates by
        sector, and the live sector scorecard. The macro view, top-down, with the deep indicators a
        click away.
      </p>
    </header>
  );
}

function SkeletonBlock({ height = 180 }: { height?: number }) {
  return (
    <div
      aria-hidden
      style={{
        height,
        borderRadius: 14,
        background: "var(--card2)",
        border: "1px solid var(--border-soft, var(--border))",
        opacity: 0.6,
      }}
    />
  );
}

export function MarketsScreen({ onNavigate, onOpenResearch }: Props) {
  const [view, setView] = useState<MacroView | null>(null);
  const [viewLoading, setViewLoading] = useState(true);
  const [viewError, setViewError] = useState(false);

  const [outcomes, setOutcomes] = useState<RegimeOutcomes | null>(null);

  // The sector scorecard drill-down (mirrors AppLayout's selectedSector pattern).
  const [selectedSector, setSelectedSector] = useState<string | null>(null);

  // Load the house macro view (soft404 → null → graceful "updating" state).
  useEffect(() => {
    let alive = true;
    (async () => {
      setViewLoading(true);
      setViewError(false);
      try {
        const v = await getMacroView(REGION);
        if (!alive) return;
        setView(v);
      } catch {
        if (!alive) return;
        setViewError(true);
      } finally {
        if (alive) setViewLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  // Once we have the regime, load the regime-conditional sector outcomes. The
  // route won't be deployed in preview yet, so this soft404s → null gracefully
  // (the playbook simply renders nothing).
  useEffect(() => {
    const regime = view?.regime;
    if (!regime) {
      setOutcomes(null);
      return;
    }
    let alive = true;
    (async () => {
      try {
        const o = await getRegimeOutcomes(regime, "sector", REGION);
        if (!alive) return;
        setOutcomes(o);
      } catch {
        if (!alive) return;
        setOutcomes(null);
      }
    })();
    return () => {
      alive = false;
    };
  }, [view?.regime]);

  useEffect(() => {
    trackEvent("markets_surface_opened", { has_macro_view: !!view });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const goDeploy = () => {
    trackEvent("markets_deploy_cta_clicked", {});
    onNavigate?.("deploy");
  };

  const openResearch = (sym: string) => {
    onOpenResearch?.(sym);
  };

  return (
    <div style={{ padding: "20px 22px 64px", maxWidth: 820, width: "100%", minWidth: 0, boxSizing: "border-box", margin: "0 auto", display: "flex", flexDirection: "column", gap: 22 }}>
      <ScreenHeader />

      {/* 1 — The house macro view as a decision-read. Its CTA jumps to #deploy
            ("Ready to deploy →" — the ACT surface, folded in). */}
      {viewLoading ? (
        <SkeletonBlock height={300} />
      ) : view ? (
        <MacroViewRead view={view} onJumpToBuilder={goDeploy} />
      ) : (
        // No macro view yet — graceful "house view updating" state.
        <section
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 8,
            padding: "20px 22px",
            background: "var(--card)",
            border: "1px solid var(--border)",
            borderRadius: 14,
          }}
        >
          <div className="rd-sechead" style={{ fontSize: "0.66rem", fontWeight: 700, letterSpacing: "0.07em", textTransform: "uppercase", color: "var(--muted)" }}>
            The regime, and where to lean
          </div>
          <div style={{ fontSize: "0.95rem", color: "var(--text)", fontWeight: 600 }}>
            {viewError ? "Couldn't load the house view just now." : "The house macro view is updating."}
          </div>
          <div style={{ fontSize: "0.84rem", color: "var(--muted)", lineHeight: 1.55 }}>
            The sector scorecard and macro indicators below are still available while the house view
            refreshes.
          </div>
        </section>
      )}

      {/* 2 — Regime sector playbook (the base-rate layer). Renders nothing when
            outcomes soft404 → null or the regime is absent (graceful). */}
      <RegimeSectorPlaybook
        data={outcomes}
        regime={view?.regime ?? null}
        leanInto={view?.favored_exposures?.lean_into}
        avoid={view?.favored_exposures?.avoid}
      />

      {/* 3 — Sectors scorecard with the selectedSector drill-down. */}
      <section style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {selectedSector ? (
          <SectorDetailPage
            sector={selectedSector}
            onBack={() => setSelectedSector(null)}
            onOpenResearch={openResearch}
          />
        ) : (
          <>
            <div className="rd-sechead" style={{ fontSize: "0.66rem", fontWeight: 700, letterSpacing: "0.07em", textTransform: "uppercase", color: "var(--muted)" }}>
              Sector scorecard
            </div>
            <SectorScorecard onSelectSector={(s) => setSelectedSector(s)} />
          </>
        )}
      </section>

      {/* 4 — Full macro indicators, demoted below the fold (collapsed by
            default). Pure wrapper around MacroResearchPanel (no edits). */}
      <details style={{ borderRadius: 14, border: "1px solid var(--border)", background: "var(--card)", overflow: "hidden" }}>
        <summary
          style={{
            cursor: "pointer",
            listStyle: "none",
            padding: "14px 18px",
            fontSize: "0.82rem",
            fontWeight: 700,
            color: "var(--text)",
            display: "flex",
            alignItems: "center",
            gap: 8,
          }}
        >
          <span style={{ color: "var(--muted)", fontSize: "0.72rem" }}>▸</span>
          Full macro indicators
          <span style={{ marginLeft: "auto", fontSize: "0.72rem", fontWeight: 500, color: "var(--muted)" }}>
            11 categories · the deep panel
          </span>
        </summary>
        <div style={{ borderTop: "1px solid var(--border-soft, var(--border))", padding: "8px 4px 4px" }}>
          <MacroResearchPanel />
        </div>
      </details>

      {/* Standing research-not-advice footer */}
      <div style={{ fontSize: "0.7rem", color: "var(--muted)", lineHeight: 1.5, paddingTop: 4 }}>
        This is Dawo&apos;s read of the macro regime and historical base rates — research and a
        record-keeping tool, not investment advice. Dawo never executes trades.
      </div>
    </div>
  );
}
