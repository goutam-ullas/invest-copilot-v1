"use client";

/**
 * MacroResearchPanel — the Macro tab body inside the Research screen.
 *
 * Fetches the full snapshot from `/engines/macro/snapshot` once on
 * mount. Renders:
 *   - RegimeHeaderStrip
 *   - MacroCategorySection × N (one per category, collapsible on mobile)
 *   - GeopoliticsCard
 *   - SectorImplicationsMatrix
 *
 * Detail drawer + portfolio exposure ship in PR 3.
 *
 * Empty state: when the snapshot returns no indicators (panel
 * warming up), shows a quiet "Macro data warming" placeholder
 * with a manual refresh option.
 */

import React, { useEffect, useMemo, useState } from "react";
import { fetchMacroSnapshot } from "@/lib/client";
import type { MacroSnapshot, MacroIndicator } from "@/lib/types";
import { useIsMobile } from "@/lib/useIsMobile";
import { RegimeHeaderStrip } from "@/components/macro/RegimeHeaderStrip";
import { MacroCategorySection } from "@/components/macro/MacroCategorySection";
import { GeopoliticsCard } from "@/components/macro/GeopoliticsCard";
import { SectorImplicationsMatrix } from "@/components/macro/SectorImplicationsMatrix";
import { IndicatorDetailDrawer } from "@/components/macro/IndicatorDetailDrawer";
import { PortfolioMacroExposure } from "@/components/macro/PortfolioMacroExposure";
import { RegionSelector, type MacroRegion } from "@/components/macro/RegionSelector";
import { NewsEventStrip } from "@/components/macro/NewsEventStrip";
import { EventDetailDrawer } from "@/components/macro/EventDetailDrawer";
import { RegionalRotationMatrix } from "@/components/macro/RegionalRotationMatrix";
import { PolicyStanceCard } from "@/components/macro/PolicyStanceCard";
import type { NewsEvent } from "@/lib/types";
import { Card } from "@/components/ds/Card";
import { useRedesign } from "@/lib/useRedesign";

const CATEGORY_ORDER = [
  "rates",
  "credit",
  "cycle",
  "growth",
  "inflation",
  "labor",
  "consumer",
  "activity",
  "cross_asset",
  "debt",
  "geopolitics",
];

// Default expanded categories on mobile — the 3 the user cares about
// most. Others collapse with count badges. Persisted to localStorage.
const DEFAULT_MOBILE_EXPANDED = new Set(["rates", "credit", "cycle"]);

export function MacroResearchPanel() {
  const isMobile = useIsMobile();
  const rd = useRedesign();
  const [snapshot, setSnapshot] = useState<MacroSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [drawerIndicator, setDrawerIndicator] = useState<string | null>(null);
  const [eventDrawer, setEventDrawer] = useState<NewsEvent | null>(null);

  const [region, setRegion] = useState<MacroRegion>(() => {
    if (typeof window === "undefined") return "US";
    try {
      const raw = localStorage.getItem("dawo_macro_region");
      if (raw === "US" || raw === "EU" || raw === "GB" || raw === "JP" || raw === "CN") return raw;
    } catch {}
    return "US";
  });

  const handleRegionChange = (next: MacroRegion) => {
    setRegion(next);
    try {
      localStorage.setItem("dawo_macro_region", next);
    } catch {}
  };

  // Track expanded categories. Mobile starts with the 3 priorities; desktop
  // shows all. Persists per-user via localStorage.
  const [expanded, setExpanded] = useState<Set<string>>(() => {
    if (typeof window === "undefined") return new Set(CATEGORY_ORDER);
    try {
      const raw = localStorage.getItem("dawo_macro_expanded");
      if (raw) {
        const arr = JSON.parse(raw);
        if (Array.isArray(arr)) return new Set(arr);
      }
    } catch {}
    return new Set(CATEGORY_ORDER);
  });

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetchMacroSnapshot(region)
      .then((s) => {
        if (cancelled) return;
        setSnapshot(s);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(String(e?.message || e));
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [region]);

  // On the first transition from desktop → mobile (or initial mount on
  // mobile), collapse to the default-3 unless the user has overridden.
  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      const raw = localStorage.getItem("dawo_macro_expanded");
      if (raw) return; // user already has a preference; honour it
    } catch {}
    if (isMobile) {
      setExpanded(new Set(DEFAULT_MOBILE_EXPANDED));
    } else {
      setExpanded(new Set(CATEGORY_ORDER));
    }
  }, [isMobile]);

  const toggle = (category: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(category)) next.delete(category);
      else next.add(category);
      try {
        localStorage.setItem("dawo_macro_expanded", JSON.stringify(Array.from(next)));
      } catch {}
      return next;
    });
  };

  // Group indicators by category in CATEGORY_ORDER.
  const byCategory = useMemo(() => {
    const map: Record<string, MacroIndicator[]> = {};
    if (!snapshot?.indicators) return map;
    for (const ind of snapshot.indicators) {
      const cat = ind.category || "other";
      if (!map[cat]) map[cat] = [];
      map[cat].push(ind);
    }
    return map;
  }, [snapshot]);

  if (loading) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <RegionSelector value={region} onChange={handleRegionChange} />
        <div style={{ padding: "32px 0", textAlign: "center", color: "var(--muted)" }}>
          Loading macro data…
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <RegionSelector value={region} onChange={handleRegionChange} />
        <div
          style={{
            padding: "16px 20px",
            background: "rgba(248,113,113,0.08)",
            border: "1px solid rgba(248,113,113,0.30)",
            borderRadius: 10,
            color: "var(--tone-bad)",
            fontSize: "0.8rem",
          }}
        >
          Macro data unavailable: {error}
        </div>
      </div>
    );
  }

  const hasData = snapshot && snapshot.indicators.length > 0;

  if (!hasData) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        <RegionSelector value={region} onChange={handleRegionChange} />
        <Card
          gap={0}
          padding="24px 20px"
          style={{
            border: "1px dashed var(--border, rgba(255,255,255,0.10))",
            borderLeft: "1px dashed var(--border, rgba(255,255,255,0.10))",
            textAlign: "center",
            color: "var(--muted)",
            fontSize: "0.86rem",
          }}
        >
          Macro data is warming up for this region. The daily refresh runs at 06:00 UTC.
        </Card>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <RegionSelector value={region} onChange={handleRegionChange} />

      {/* Macro Desk Track B entry — a contextual deep-link into the dedicated
          Macro View → Deploy surface. rd-gated so flag-off is byte-identical. */}
      {rd && (
        <button
          type="button"
          onClick={() => { window.location.hash = "#deploy"; }}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 12,
            width: "100%",
            textAlign: "left",
            padding: "13px 15px",
            background: "var(--accent-bg, var(--card2))",
            border: "1px solid var(--accent-border, var(--border-strong, var(--border)))",
            borderRadius: 12,
            cursor: "pointer",
            fontFamily: "inherit",
            color: "var(--text)",
          }}
        >
          <span
            aria-hidden
            style={{
              flexShrink: 0,
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              width: 34,
              height: 34,
              borderRadius: 9,
              background: "var(--accent)",
              color: "#fff",
              fontSize: "1.1rem",
            }}
          >
            ↗
          </span>
          <span style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
            <span style={{ fontSize: "0.9rem", fontWeight: 700, color: "var(--text)" }}>
              Freed up capital? See where to lean →
            </span>
            <span style={{ fontSize: "0.76rem", color: "var(--muted)", lineHeight: 1.45 }}>
              Start from the house view, build a deployment plan, and author your allocation call.
            </span>
          </span>
        </button>
      )}

      {/* Sectors (regime-specific reads + macro elasticity) and the portfolio's
          macro exposure are pulled to the top so they sit with the sector
          scorecard above — instead of being buried at the bottom of the panel. */}
      <SectorImplicationsMatrix
        implications={snapshot.sector_implications}
        isMobile={isMobile}
      />
      <PortfolioMacroExposure />

      <RegimeHeaderStrip
        regime={snapshot.regime}
        indicators={snapshot.indicators}
        asof={{
          panel_date: snapshot.asof.panel_date,
          regime_date: snapshot.asof.regime_date,
        }}
        region={region}
      />
      <NewsEventStrip region={region} onSelect={setEventDrawer} />
      {region !== "US" && (
        <div
          style={{
            padding: "8px 12px",
            background: "rgba(26,143,212,0.06)",
            border: "1px solid rgba(26,143,212,0.20)",
            borderRadius: 8,
            fontSize: "0.74rem",
            color: "var(--muted)",
            lineHeight: 1.5,
          }}
        >
          Non-US coverage relies on FRED's monthly international series, so
          regional panels are sparser than the US. The regime classifier and
          recession probability remain US-anchored — most cycles correlate
          globally, but treat the cycle pill as a US proxy.
        </div>
      )}

      <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
        {CATEGORY_ORDER.filter((c) => byCategory[c]?.length).map((cat) => (
          <MacroCategorySection
            key={cat}
            category={cat}
            indicators={byCategory[cat]}
            expanded={expanded.has(cat)}
            onToggle={toggle}
            onTileClick={(ind) => setDrawerIndicator(ind)}
            isMobile={isMobile}
          />
        ))}
      </div>

      <GeopoliticsCard geo={snapshot.geopolitics} />

      <div
        style={{
          display: "grid",
          gridTemplateColumns: isMobile ? "1fr" : "1fr 1fr",
          gap: 16,
        }}
      >
        <PolicyStanceCard />
        <RegionalRotationMatrix />
      </div>

      {drawerIndicator && (
        <IndicatorDetailDrawer
          indicator={drawerIndicator}
          onClose={() => setDrawerIndicator(null)}
        />
      )}

      {eventDrawer && (
        <EventDetailDrawer event={eventDrawer} onClose={() => setEventDrawer(null)} />
      )}
    </div>
  );
}
