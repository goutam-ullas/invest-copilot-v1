"use client";

import type { OpportunityChannel, UnifiedOpportunity } from "@/lib/types";

type SortField = "score" | "upside" | "conviction" | "fit";

type Props = {
  opportunities: UnifiedOpportunity[];
  activeChannel: OpportunityChannel | "all";
  onChannelChange: (channel: OpportunityChannel | "all") => void;
  sortField: SortField;
  onSortChange: (field: SortField) => void;
  activeSector: string | "all";
  onSectorChange: (sector: string | "all") => void;
  deepOnly: boolean;
  onDeepOnlyChange: (v: boolean) => void;
};

const CHANNEL_OPTIONS: Array<{ value: OpportunityChannel | "all"; label: string }> = [
  { value: "all", label: "All" },
  { value: "high_conviction", label: "High Conviction" },
  // Path C (2026-05-18) — channel label reframed to a portfolio-state
  // observation rather than a personalized "fit" recommendation.
  { value: "portfolio_fit", label: "Sector Gap" },
  { value: "contrarian", label: "Contrarian" },
  { value: "momentum", label: "Momentum" },
];

const SORT_OPTIONS: Array<{ value: SortField; label: string }> = [
  { value: "score", label: "Score" },
  { value: "upside", label: "Upside %" },
  { value: "conviction", label: "Conviction" },
  { value: "fit", label: "Sector Gap" },
];

const pillStyle = (active: boolean): React.CSSProperties => ({
  fontSize: "0.7rem",
  fontWeight: active ? 700 : 500,
  color: active ? "#fff" : "var(--muted)",
  background: active ? "rgba(26,143,212,0.2)" : "transparent",
  border: active ? "1px solid rgba(26,143,212,0.35)" : "1px solid var(--border)",
  borderRadius: 14,
  padding: "4px 10px",
  cursor: "pointer",
  whiteSpace: "nowrap" as const,
  transition: "all 0.15s",
});

const selectStyle: React.CSSProperties = {
  fontSize: "0.72rem",
  color: "var(--text)",
  background: "var(--card, #12121e)",
  border: "1px solid var(--border)",
  borderRadius: 8,
  padding: "4px 8px",
  cursor: "pointer",
  outline: "none",
};

export function OpportunityFilters({
  opportunities,
  activeChannel,
  onChannelChange,
  sortField,
  onSortChange,
  activeSector,
  onSectorChange,
  deepOnly,
  onDeepOnlyChange,
}: Props) {
  // Derive unique sectors from opportunities
  const sectors = Array.from(
    new Set(opportunities.map((o) => o.sector).filter(Boolean) as string[])
  ).sort();

  return (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, marginBottom: 14 }}>
      {/* Channel filter pills — wrap on narrow viewports so the 5 pills
          don't clip off the right edge at 375px (desktop keeps them on
          one line since they fit). */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
        {CHANNEL_OPTIONS.map((opt) => (
          <button
            key={opt.value}
            onClick={() => onChannelChange(opt.value)}
            style={pillStyle(activeChannel === opt.value)}
          >
            {opt.label}
          </button>
        ))}
      </div>

      {/* Separator */}
      <div style={{ width: 1, height: 20, background: "var(--border)", margin: "0 4px" }} />

      {/* Sort */}
      <select
        value={sortField}
        onChange={(e) => onSortChange(e.target.value as SortField)}
        style={selectStyle}
      >
        {SORT_OPTIONS.map((opt) => (
          <option key={opt.value} value={opt.value}>Sort: {opt.label}</option>
        ))}
      </select>

      {/* Sector */}
      {sectors.length > 1 && (
        <select
          value={activeSector}
          onChange={(e) => onSectorChange(e.target.value)}
          style={selectStyle}
        >
          <option value="all">All sectors</option>
          {sectors.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
      )}

      {/* Deep only toggle */}
      <button
        onClick={() => onDeepOnlyChange(!deepOnly)}
        style={pillStyle(deepOnly)}
      >
        Deep only
      </button>
    </div>
  );
}

/**
 * Non-exclusive lens predicate — mirrors `matchesLens` in OpportunitiesGrid.
 * A name can satisfy multiple lenses (e.g. +98% upside AND fills a sector
 * gap), so chips become views over the deck rather than exclusive buckets.
 */
function matchesLens(o: UnifiedOpportunity, lens: string): boolean {
  if (lens === "all") return true;
  if (lens === "highest_upside") {
    return typeof o.upside_pct === "number" && o.upside_pct > 0;
  }
  if (lens === "contrarian") return o.channel === "contrarian";
  if (lens === "portfolio_fit") {
    return (o.portfolio_tags || []).some((t) => /gap|underweight/i.test(t));
  }
  if (lens === "goal_alignment") {
    return o.channel === "goal_alignment" || !!o.goal_alignment?.aligned;
  }
  return o.channel === lens;
}

/** Apply filters and sorting to an opportunities array. */
export function filterAndSortOpportunities(
  opps: UnifiedOpportunity[],
  channel: OpportunityChannel | "all",
  sortField: SortField,
  sector: string | "all",
  deepOnly: boolean,
): UnifiedOpportunity[] {
  let filtered = [...opps];

  if (channel !== "all") {
    filtered = filtered.filter((o) => matchesLens(o, channel));
  }
  if (sector !== "all") {
    filtered = filtered.filter((o) => o.sector === sector);
  }
  if (deepOnly) {
    filtered = filtered.filter((o) => o.data_depth === "deep");
  }

  filtered.sort((a, b) => {
    switch (sortField) {
      case "upside":
        return ((b.upside_pct ?? 0) - (a.upside_pct ?? 0));
      case "conviction":
        return ((b.conviction ?? 0) - (a.conviction ?? 0));
      case "fit":
        return ((b.portfolio_fit_score ?? 0) - (a.portfolio_fit_score ?? 0));
      case "score":
      default:
        // Deep-first, then by score
        const depthOrder: Record<string, number> = { deep: 0, enriched: 1, quant: 2 };
        const da = depthOrder[a.data_depth || "quant"] ?? 2;
        const db = depthOrder[b.data_depth || "quant"] ?? 2;
        if (da !== db) return da - db;
        return (b.opportunity_score ?? 0) - (a.opportunity_score ?? 0);
    }
  });

  return filtered;
}
