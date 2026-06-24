"use client";

/**
 * IdeaStudio — Flow A of the "Editorial Terminal" redesign (Part 4).
 *
 * One steerable idea FIELD, not five stitched tabs. Rendered ONLY under
 * [data-rd="1"] (AppLayout gates it); flag-off keeps today's IdeasView /
 * SavedView / Sectors / macro tabs untouched. Strictly additive + reversible.
 *
 * Composition (top → bottom):
 *   1. Market-pulse header — regime read + sector tiles (tone-colored, click =
 *      a lens on the field) + today's notable moves. The old macro+sectors
 *      content demoted from tabs to a contextual header.
 *   2. Unified search/screen — a ticker opens the brief; an NL phrase reshapes
 *      THIS field in place (no separate competing results block).
 *   3. Control bar — visual two-way inputs (conviction floor, upside↔safety,
 *      channel, catalyst, Saved lens) that re-screen the field live and narrate
 *      the result into chat. "Build me a plan" is the hero action.
 *   4. The field — the ranked OpportunityCard feed, shaped by the controls;
 *      holdings get a quiet "you own this" marker; clicking a second card while
 *      one is selected surfaces a "Compare these" chip.
 *
 * Reuses (recomposed, not rebuilt): OpportunityCard, filterAndSortOpportunities,
 * getChannelConfig, ResearchSearchBar, useWatchlist, the PanelCommandProvider
 * promote bus (focus_artifact / narrate_change), and compareSymbols.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { opportunities, sectorResearch, compareSymbols } from "@/lib/client";
import { useChat } from "@/providers/ChatProvider";
import { useWatchlist } from "@/providers/WatchlistProvider";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { OpportunityCard, type ResearchContext } from "@/components/opportunities/OpportunityCard";
import { filterAndSortOpportunities } from "@/components/opportunities/OpportunityFilters";
import { getChannelConfig } from "@/components/opportunities/ChannelBadge";
import { ResearchSearchBar, type NlScreenResult } from "@/components/screens/ResearchSearchBar";
import { ScreenerResultsTable } from "@/components/chat/ScreenerResultsTable";
import { SCREEN_PRESETS, fmtFilterChip } from "@/lib/screenerFilters";
import type { OpportunityChannel, UnifiedOpportunity } from "@/lib/types";

type Mode = "safety" | "balanced" | "upside";

type Props = {
  onOpenSymbol: (symbol: string, context?: ResearchContext) => void;
  /** Optional: open Ask Dawo (also reveals the copilot). Falls back to chat. */
  onAskDawo?: (prompt: string) => void;
  /** Which legacy segment the user navigated from — seeds the Saved lens. */
  initialView?: "ideas" | "saved" | "sectors" | "ipo";
};

// ── Regime labels (compact; mirrors CycleBanner's vocabulary) ────────────────
const REGIME_LABELS: Record<string, string> = {
  expansion: "Expansion", early_expansion: "Early expansion", mid_expansion: "Mid expansion",
  late_cycle: "Late cycle", late_expansion: "Late expansion", recession: "Recession", recovery: "Recovery",
};
const REGIME_READS: Record<string, string> = {
  expansion: "Markets broadly healthy — being invested matters more than sector picking.",
  early_expansion: "The economy is turning a corner — beaten-down cyclicals tend to bounce first.",
  mid_expansion: "Broad strength across the market.",
  late_cycle: "Still growing but strained — physical-goods names hold up, high-growth tech faces rate pressure.",
  late_expansion: "Still growing but strained — physical-goods names hold up, high-growth tech faces rate pressure.",
  recession: "Contracting — defensive businesses lose less; the most cyclical sectors get hit hardest.",
  recovery: "The worst is over — beaten-down sectors often bounce hardest.",
};

type SectorRow = {
  sector: string;
  composite_score: number | null;
  recommendation: string | null;
};

// Tone for a sector tile from its recommendation (tone owns meaning).
function recTone(rec: string | null): { fg: string; bg: string; border: string; label: string } {
  if (rec === "overweight") return { fg: "var(--tone-good)", bg: "var(--tone-good-bg, var(--bg-inset))", border: "var(--tone-good-border, var(--border))", label: "Favored" };
  if (rec === "underweight") return { fg: "var(--tone-bad)", bg: "var(--tone-bad-bg, var(--bg-inset))", border: "var(--tone-bad-border, var(--border))", label: "Headwinds" };
  return { fg: "var(--muted)", bg: "var(--bg-inset)", border: "var(--border)", label: "Neutral" };
}

const MODE_LABEL: Record<Mode, string> = { safety: "Favor safety", balanced: "Balanced", upside: "Favor upside" };

export function IdeaStudio({ onOpenSymbol, onAskDawo, initialView }: Props) {
  const [opps, setOpps] = useState<UnifiedOpportunity[]>([]);
  const [loading, setLoading] = useState(true);
  const [regime, setRegime] = useState<{ regime: string; recession_prob?: number | null } | null>(null);
  const [sectorRows, setSectorRows] = useState<SectorRow[]>([]);

  // ── Field controls (the "shape" of the idea field) ───────────────────────
  const [convictionFloor, setConvictionFloor] = useState(0);
  const [mode, setMode] = useState<Mode>("balanced");
  const [channel, setChannel] = useState<OpportunityChannel | "all">("all");
  const [sector, setSector] = useState<string | "all">("all");
  const [catalystOnly, setCatalystOnly] = useState(false);
  const [savedLens, setSavedLens] = useState(initialView === "saved");

  // NL screen overlay — reshapes THIS field in place (not a separate block).
  const [screenResult, setScreenResult] = useState<NlScreenResult | null>(null);
  const [screenLoading, setScreenLoading] = useState(false);

  // Compare-as-a-gesture — selected anchors; ≥2 surfaces the "Compare these" chip.
  const [compareSel, setCompareSel] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);

  const { sendMessage } = useChat();
  const { isWatched, toggle: toggleWatch, watched } = useWatchlist();
  const { dispatch: panelDispatch } = usePanelCommand();

  // ── Data load ────────────────────────────────────────────────────────────
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    opportunities(50)
      .then((r: any) => { if (!cancelled) setOpps(r?.opportunities || []); })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoading(false); });
    sectorResearch()
      .then((d: any) => {
        if (cancelled) return;
        if (d?.regime) setRegime(d.regime);
        if (Array.isArray(d?.sectors)) setSectorRows(d.sectors);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  // ── Narration (editor→chat echo), debounced so a slider drag = one line ──
  const narrTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const narrate = useCallback((text: string) => {
    if (narrTimer.current) clearTimeout(narrTimer.current);
    narrTimer.current = setTimeout(() => {
      panelDispatch({ action: "narrate_change", text });
    }, 500);
  }, [panelDispatch]);

  const ask = useCallback((prompt: string) => {
    if (onAskDawo) onAskDawo(prompt);
    else sendMessage(prompt, { screen: "opportunities" });
  }, [onAskDawo, sendMessage]);

  // ── The shaped field ─────────────────────────────────────────────────────
  const sortField = mode === "upside" ? "upside" : mode === "safety" ? "conviction" : "score";

  const shaped = useMemo(() => {
    let list = filterAndSortOpportunities(opps, channel, sortField as any, sector);
    if (convictionFloor > 0) list = list.filter((o) => (o.conviction ?? 0) >= convictionFloor);
    if (catalystOnly) list = list.filter((o) => !!o.why_now);
    if (savedLens) list = list.filter((o) => watched.has((o.symbol || "").toUpperCase()));
    return list;
  }, [opps, channel, sortField, sector, convictionFloor, catalystOnly, savedLens, watched]);

  // Dawo coverage map for the screen view — built from the already-loaded
  // idea feed (no extra fetch). A screen can surface uncovered names; those
  // simply get no verdict dot. Keyed by UPPERCASE ticker.
  const coverage = useMemo(() => {
    const m: Record<string, { view?: string | null; conviction?: number | null }> = {};
    for (const o of opps) {
      const sym = (o.symbol || "").toUpperCase();
      if (sym && o.view) m[sym] = { view: o.view, conviction: o.conviction };
    }
    return m;
  }, [opps]);

  // Channels actually present in the feed → honest control options.
  const channelsPresent = useMemo(() => {
    const s = new Set<string>();
    for (const o of opps) if (o.channel) s.add(o.channel);
    return Array.from(s);
  }, [opps]);

  // Notable moves — names whose live upside diverged most from analysis-time
  // (a proxy for a meaningful price move since Dawo's call); falls back to the
  // biggest absolute upside when no analysis-time anchor is present.
  const notable = useMemo(() => {
    const withDelta = opps
      .map((o) => {
        const live = o.upside_pct, anchor = o.upside_pct_at_analysis;
        const delta = (live != null && anchor != null) ? live - anchor : null;
        return { o, delta };
      })
      .filter((x) => x.delta != null && Math.abs(x.delta!) >= 0.03);
    if (withDelta.length >= 2) {
      return withDelta.sort((a, b) => Math.abs(b.delta!) - Math.abs(a.delta!)).slice(0, 3);
    }
    return opps
      .filter((o) => o.upside_pct != null)
      .sort((a, b) => Math.abs(b.upside_pct ?? 0) - Math.abs(a.upside_pct ?? 0))
      .slice(0, 3)
      .map((o) => ({ o, delta: null as number | null }));
  }, [opps]);

  // ── Gestures ──────────────────────────────────────────────────────────────
  const pickSector = useCallback((s: string) => {
    // Compute next outside the updater — calling narrate() inside a setState
    // updater is impure and double-fires under React StrictMode.
    const next = sector === s ? "all" : s;
    setSector(next);
    narrate(next === "all" ? `Cleared the sector lens — showing all ideas.` : `Filtered the field to ${s}.`);
  }, [sector, narrate]);

  const setConviction = useCallback((v: number) => {
    setConvictionFloor(v);
    if (v > 0) narrate(`Tightened to conviction ≥ ${v}.`);
    else narrate(`Dropped the conviction floor — showing every idea.`);
  }, [narrate]);

  const onScreenResults = useCallback((r: NlScreenResult | null) => {
    setScreenResult(r);
    if (r?.ok && Array.isArray(r.results)) {
      narrate(`Reshaped the field to your screen — ${r.total_matches ?? r.results.length} match${(r.total_matches ?? r.results.length) === 1 ? "" : "es"}.`);
    }
  }, [narrate]);

  const toggleCompare = useCallback((sym: string) => {
    setCompareSel((prev) => prev.includes(sym) ? prev.filter((s) => s !== sym) : [...prev, sym].slice(-3));
  }, []);

  const runCompare = useCallback(async () => {
    if (compareSel.length < 2 || comparing) return;
    setComparing(true);
    try {
      const data = await compareSymbols(compareSel);
      panelDispatch({
        action: "focus_artifact",
        panel: {
          id: `compare-${compareSel.join("-")}`,
          type: "compare_symbols",
          tool: "compare_symbols",
          data,
          title: `Compare · ${compareSel.join(" vs ")}`,
        },
      });
      narrate(`Comparing ${compareSel.join(" vs ")} on the stage →`);
    } catch {
      narrate(`Couldn't load that comparison — try again.`);
    } finally {
      setComparing(false);
    }
  }, [compareSel, comparing, panelDispatch, narrate]);

  const buildPlan = useCallback(() => {
    const bits: string[] = [];
    if (sector !== "all") bits.push(sector);
    if (channel !== "all") bits.push(getChannelConfig(channel).label.toLowerCase());
    if (convictionFloor > 0) bits.push(`conviction ≥ ${convictionFloor}`);
    if (catalystOnly) bits.push("a near-term catalyst");
    if (mode !== "balanced") bits.push(MODE_LABEL[mode].toLowerCase());
    const desc = bits.length ? ` focused on ${bits.join(", ")}` : "";
    const top = shaped.slice(0, 8).map((o) => o.symbol).join(", ");
    ask(
      `Build me a research plan from my idea field${desc}. ` +
      (top ? `Top candidates right now: ${top}. ` : "") +
      `Screen, evaluate each, and propose a conviction-weighted allocation with a phased entry plan.`
    );
  }, [sector, channel, convictionFloor, catalystOnly, mode, shaped, ask]);

  // ── Active-shape summary line ────────────────────────────────────────────
  const summaryBits: string[] = [];
  if (sector !== "all") summaryBits.push(sector);
  if (channel !== "all") summaryBits.push(getChannelConfig(channel).label);
  if (convictionFloor > 0) summaryBits.push(`conviction ≥ ${convictionFloor}`);
  if (catalystOnly) summaryBits.push("near-term catalyst");
  if (savedLens) summaryBits.push("saved only");
  if (mode !== "balanced") summaryBits.push(MODE_LABEL[mode]);

  return (
    <div className="ideaStudio" style={{ padding: "8px 12px 24px" }}>
      {/* ── 1. Market-pulse header ───────────────────────────────────────── */}
      <MarketPulseHeader
        regime={regime}
        sectorRows={sectorRows}
        activeSector={sector}
        onPickSector={pickSector}
        notable={notable}
        onOpenSymbol={onOpenSymbol}
      />

      {/* ── 2. Unified search / screen (reshapes this field in place) ─────── */}
      <div style={{ marginTop: 14, marginBottom: 6 }}>
        <ResearchSearchBar
          onSelectSymbol={(ticker) => onOpenSymbol(ticker)}
          onScreenResults={onScreenResults}
          onScreenLoading={setScreenLoading}
          presets={SCREEN_PRESETS}
          placeholder="Research a ticker, or describe a screen to reshape the field…"
        />
      </div>

      {/* ── 3. Control bar ───────────────────────────────────────────────── */}
      <ControlBar
        convictionFloor={convictionFloor}
        onConviction={setConviction}
        mode={mode}
        onMode={(m) => { setMode(m); narrate(`Sorting by ${MODE_LABEL[m].toLowerCase()}.`); }}
        channel={channel}
        channelsPresent={channelsPresent}
        onChannel={(c) => {
          setChannel(c);
          narrate(c === "all" ? "Showing every channel." : `Channel lens: ${getChannelConfig(c).label}.`);
        }}
        catalystOnly={catalystOnly}
        onCatalyst={(v) => { setCatalystOnly(v); narrate(v ? "Near-term catalyst only." : "Catalyst filter off."); }}
        savedLens={savedLens}
        onSavedLens={(v) => { setSavedLens(v); narrate(v ? "Saved lens on — your starred ideas." : "Saved lens off."); }}
        onBuildPlan={buildPlan}
      />

      {/* Active-shape summary + count */}
      {!screenResult && (
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap",
          fontSize: "0.72rem", color: "var(--muted)", padding: "10px 0 8px" }}>
          <span className="rd-num" style={{ fontWeight: 700, color: "var(--text-2)" }}>{shaped.length}</span>
          <span>idea{shaped.length === 1 ? "" : "s"}</span>
          {summaryBits.length > 0 && <span style={{ opacity: 0.6 }}>·</span>}
          {summaryBits.map((b, i) => (
            <span key={i} style={{ background: "var(--bg-inset)", borderRadius: 6, padding: "2px 8px" }}>{b}</span>
          ))}
        </div>
      )}

      {/* ── NL screen overlay (in place — replaces the field while active) ── */}
      {(screenLoading || screenResult) && (
        <div style={{ margin: "10px 0 14px" }}>
          {screenLoading ? (
            <div style={{ padding: "16px 0", fontSize: "0.82rem", color: "var(--muted)", fontStyle: "italic" }}>
              Reshaping the field…
            </div>
          ) : screenResult && !screenResult.ok ? (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <span style={{ fontSize: "0.82rem", color: "var(--tone-bad)" }}>
                {screenResult.error || "Screen failed. Try rephrasing your criteria."}
              </span>
              <button onClick={() => setScreenResult(null)} className="ideaStudioClear">Back to the field</button>
            </div>
          ) : screenResult ? (
            <>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between",
                gap: 8, marginBottom: 8, flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span className="rd-num" style={{ fontSize: "0.82rem", fontWeight: 700, color: "var(--text)" }}>
                    {(screenResult.total_matches ?? screenResult.results?.length ?? 0)}
                  </span>
                  <span style={{ fontSize: "0.82rem", color: "var(--text-2)" }}>match the screen</span>
                  {(screenResult.filters_applied || []).map((f, i) => (
                    <span key={i} style={{ fontSize: "0.66rem", color: "var(--muted)",
                      background: "var(--bg-inset)", borderRadius: 6, padding: "2px 7px", whiteSpace: "nowrap" }}>
                      {fmtFilterChip(f)}
                    </span>
                  ))}
                </div>
                <button onClick={() => setScreenResult(null)} className="ideaStudioClear">Back to the field</button>
              </div>
              {Array.isArray(screenResult.results) && screenResult.results.length > 0 ? (
                <ScreenerResultsTable
                  results={screenResult.results as any}
                  totalMatches={screenResult.total_matches}
                  query={screenResult.query}
                  coverage={coverage}
                  onOpenResearch={(sym) => onOpenSymbol(sym)}
                />
              ) : (
                <div style={{ fontSize: "0.82rem", color: "var(--muted)", padding: "8px 0" }}>
                  No matches. Try broadening the criteria.
                </div>
              )}
            </>
          ) : null}
        </div>
      )}

      {/* ── 4. The idea field ────────────────────────────────────────────── */}
      {!screenResult && (
        loading ? (
          <div style={{ padding: "20px 0", color: "var(--muted)" }}>Loading your idea field…</div>
        ) : shaped.length === 0 ? (
          <div style={{ padding: "28px 0", color: "var(--muted)", fontSize: "0.84rem", textAlign: "center" }}>
            {savedLens
              ? "No saved ideas match. Star ideas with ★ to build your saved lens."
              : "Nothing survives these controls. Loosen the conviction floor or clear a lens above."}
          </div>
        ) : (
          <div className="researchCardGrid">
            {shaped.map((o) => (
              <div key={o.symbol} style={{ position: "relative" }}>
                {o.held && (
                  <span
                    title="You hold this — surfaced for context, not as advice."
                    style={{
                      position: "absolute", top: -7, left: 12, zIndex: 3, pointerEvents: "none",
                      fontSize: "0.55rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase",
                      padding: "2px 7px", borderRadius: 5,
                      background: "var(--tone-info-bg, var(--bg-inset))",
                      border: "1px solid var(--tone-info-border, var(--border))",
                      color: "var(--tone-info, var(--text-2))",
                    }}
                  >
                    You own this
                  </span>
                )}
                <OpportunityCard
                  opportunity={o}
                  onOpenResearch={onOpenSymbol}
                  isWatched={isWatched(o.symbol)}
                  onToggleWatchlist={(sym, e) => { e.stopPropagation(); toggleWatch(sym); }}
                  onAskDawo={ask}
                  compareSelected={compareSel.includes(o.symbol)}
                  onToggleCompare={(sym, e) => { e.stopPropagation(); toggleCompare(sym); }}
                />
              </div>
            ))}
          </div>
        )
      )}

      {/* ── Compare-these chip (the gesture, surfaced not buried) ─────────── */}
      {compareSel.length >= 1 && (
        <div className="ideaCompareBar">
          <span style={{ fontSize: "0.74rem", color: "var(--text-2)" }}>
            {compareSel.length === 1
              ? <>Pick another card to compare with <strong>{compareSel[0]}</strong></>
              : <>Compare <strong>{compareSel.join(" vs ")}</strong></>}
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            {compareSel.length >= 2 && (
              <button className="ideaCompareGo" disabled={comparing} onClick={runCompare}>
                {comparing ? "Loading…" : "⚖ Compare these →"}
              </button>
            )}
            <button className="ideaStudioClear" onClick={() => setCompareSel([])}>Clear</button>
          </div>
        </div>
      )}
    </div>
  );
}

// ── Market-pulse header ────────────────────────────────────────────────────

function MarketPulseHeader({
  regime, sectorRows, activeSector, onPickSector, notable, onOpenSymbol,
}: {
  regime: { regime: string; recession_prob?: number | null } | null;
  sectorRows: SectorRow[];
  activeSector: string | "all";
  onPickSector: (s: string) => void;
  notable: { o: UnifiedOpportunity; delta: number | null }[];
  onOpenSymbol: (symbol: string) => void;
}) {
  // Pick the most opinionated sectors: strongest by |composite_score|, with a
  // tilt toward non-neutral recommendations. Up to 3 tiles.
  const tiles = useMemo(() => {
    return [...sectorRows]
      .filter((s) => s.sector)
      .sort((a, b) => Math.abs(b.composite_score ?? 0) - Math.abs(a.composite_score ?? 0))
      .slice(0, 3);
  }, [sectorRows]);

  const regimeKey = regime?.regime || "";
  const regimeLabel = REGIME_LABELS[regimeKey] || (regimeKey ? regimeKey : null);
  const regimeRead = REGIME_READS[regimeKey] || "";

  if (!regimeLabel && tiles.length === 0 && notable.length === 0) return null;

  return (
    <div className="ideaPulse">
      {/* Regime read */}
      {regimeLabel && (
        <div className="ideaPulseRegime" title={regimeRead}>
          <span className="ideaPulseDot" aria-hidden />
          <span style={{ fontWeight: 700, color: "var(--text)" }}>{regimeLabel}</span>
          {regimeRead && <span className="ideaPulseRead">{regimeRead}</span>}
        </div>
      )}

      {/* Sector tiles — a lens on the field (tone owns meaning) */}
      {tiles.length > 0 && (
        <div className="ideaPulseSectors">
          {tiles.map((s) => {
            const t = recTone(s.recommendation);
            const active = activeSector === s.sector;
            return (
              <button
                key={s.sector}
                onClick={() => onPickSector(s.sector)}
                title={`${s.sector} — ${t.label}. Click to ${active ? "clear" : "filter"} the field.`}
                className={`ideaSectorTile${active ? " ideaSectorTileActive" : ""}`}
                style={{ background: t.bg, borderColor: active ? t.fg : t.border }}
              >
                <span style={{ width: 6, height: 6, borderRadius: "50%", background: t.fg, flexShrink: 0 }} aria-hidden />
                <span style={{ fontWeight: 600, color: "var(--text)" }}>{s.sector}</span>
                <span style={{ fontSize: "0.6rem", fontWeight: 700, color: t.fg, textTransform: "uppercase", letterSpacing: "0.04em" }}>
                  {t.label}
                </span>
              </button>
            );
          })}
        </div>
      )}

      {/* Today's notable moves */}
      {notable.length > 0 && (
        <div className="ideaPulseMoves">
          <span className="ideaPulseMovesLabel">Notable</span>
          {notable.map(({ o, delta }) => {
            const v = delta != null ? delta : (o.upside_pct ?? 0);
            const up = v >= 0;
            const tone = up ? "var(--tone-good)" : "var(--tone-bad)";
            return (
              <button
                key={o.symbol}
                onClick={() => onOpenSymbol(o.symbol)}
                className="ideaPulseMove"
                title={delta != null ? `Upside moved ${up ? "+" : ""}${(v * 100).toFixed(0)} pts since Dawo's call` : `Dawo upside ${(v * 100).toFixed(0)}%`}
              >
                <span className="rd-num" style={{ fontWeight: 700, color: "var(--text)" }}>{o.symbol}</span>
                <span className="rd-num" style={{ color: tone, fontWeight: 700, fontSize: "0.72rem" }}>
                  {up ? "▲" : "▼"} {Math.abs(v * 100).toFixed(0)}{delta != null ? "" : "%"}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ── Control bar ─────────────────────────────────────────────────────────────

function ControlBar({
  convictionFloor, onConviction, mode, onMode, channel, channelsPresent, onChannel,
  catalystOnly, onCatalyst, savedLens, onSavedLens, onBuildPlan,
}: {
  convictionFloor: number;
  onConviction: (v: number) => void;
  mode: Mode;
  onMode: (m: Mode) => void;
  channel: OpportunityChannel | "all";
  channelsPresent: string[];
  onChannel: (c: OpportunityChannel | "all") => void;
  catalystOnly: boolean;
  onCatalyst: (v: boolean) => void;
  savedLens: boolean;
  onSavedLens: (v: boolean) => void;
  onBuildPlan: () => void;
}) {
  return (
    <div className="ideaControls">
      {/* Conviction floor */}
      <div className="ideaCtl">
        <label className="ideaCtlLabel">
          Conviction floor
          <span className="rd-num ideaCtlVal">{convictionFloor === 0 ? "any" : `≥ ${convictionFloor}`}</span>
        </label>
        <input
          type="range" min={0} max={90} step={5} value={convictionFloor}
          onChange={(e) => onConviction(Number(e.target.value))}
          className="ideaSlider"
          aria-label="Conviction floor"
        />
      </div>

      {/* Upside ↔ Safety */}
      <div className="ideaCtl">
        <label className="ideaCtlLabel">Lean</label>
        <div className="ideaSeg" role="group" aria-label="Upside vs safety">
          {(["safety", "balanced", "upside"] as Mode[]).map((m) => (
            <button
              key={m}
              onClick={() => onMode(m)}
              className={`ideaSegBtn${mode === m ? " ideaSegBtnOn" : ""}`}
            >
              {m === "safety" ? "Safety" : m === "balanced" ? "Balanced" : "Upside"}
            </button>
          ))}
        </div>
      </div>

      {/* Channel */}
      {channelsPresent.length > 0 && (
        <div className="ideaCtl">
          <label className="ideaCtlLabel">Channel</label>
          <div className="ideaChips">
            <button className={`ideaChip${channel === "all" ? " ideaChipOn" : ""}`} onClick={() => onChannel("all")}>
              All
            </button>
            {channelsPresent.map((c) => {
              const cfg = getChannelConfig(c);
              const on = channel === c;
              return (
                <button key={c} className={`ideaChip${on ? " ideaChipOn" : ""}`} onClick={() => onChannel(c as OpportunityChannel)}>
                  <span style={{ width: 5, height: 5, borderRadius: "50%", background: cfg.color, flexShrink: 0 }} aria-hidden />
                  {cfg.label}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Catalyst */}
      <div className="ideaCtl">
        <label className="ideaCtlLabel">Catalyst</label>
        <div className="ideaSeg" role="group" aria-label="Catalyst filter">
          <button className={`ideaSegBtn${!catalystOnly ? " ideaSegBtnOn" : ""}`} onClick={() => onCatalyst(false)}>Any</button>
          <button className={`ideaSegBtn${catalystOnly ? " ideaSegBtnOn" : ""}`} onClick={() => onCatalyst(true)}>Near-term</button>
        </div>
      </div>

      {/* Saved lens */}
      <button
        className={`ideaSavedToggle${savedLens ? " ideaSavedToggleOn" : ""}`}
        onClick={() => onSavedLens(!savedLens)}
        title="Show only ideas you've starred"
      >
        {savedLens ? "★" : "☆"} Saved
      </button>

      {/* Build me a plan — hero */}
      <button className="ideaBuildPlan" onClick={onBuildPlan} title="Hand the current field to Dawo's research planner">
        ✦ Build me a plan
      </button>
    </div>
  );
}
