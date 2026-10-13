"use client";

import { CoverageTable } from "@/components/portfolio/CoverageTable";
import { useEffect, useState, useMemo, useRef, useCallback, type ReactNode } from "react";
import {
  portfolioMetrics, portfolioEnrichedHoldings, portfolioPositions,
  portfolioRiskAnalytics,
  portfolioXray, portfolioImportCsv, portfolioPerformance,
  clearApiCache, getTaxUnrealized,
  fetchGoals, brokerConnections, fetchMorningBrief,
  getExaminedConvictions, getOpenQuestions,
  addWealthReviewItem, getWealthReviewWorkspace,
} from "@/lib/client";
import type { EnrichedHolding, MorningBrief } from "@/lib/types";
import { useRedesign } from "@/lib/useRedesign";
import { ConvictionCapture } from "@/components/symbol/hero/ConvictionCapture";
import { supabase } from "@/lib/supabase";
import { WhatMovedYou } from "@/components/portfolio/WhatMovedYou";
import { RevisitTriggerCenter } from "@/components/portfolio/RevisitTriggerCenter";
import { SectionNav } from "@/components/nav/SectionNav";
import { VIEW_TITLES } from "@/components/views/viewTitles";
import { PerformanceChart } from "@/components/portfolio/PerformanceChart";
import { SectorDonut, AssetClassDonut, GeographyDonut, FactorRadar } from "@/components/portfolio/AllocationCharts";
import { Disclaimer } from "@/components/shared/Disclaimer";
import { LoadingState } from "@/components/shared/LoadingState";
import { ScrollHint } from "@/components/shared/ScrollHint";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import AccountCreateModal from "@/components/portfolio/AccountCreateModal";
import AccountCards, { type AccountSummary } from "@/components/portfolio/AccountCards";
import { useAuth } from "@/providers/AuthProvider";
import { useChat } from "@/providers/ChatProvider";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { trackEvent } from "@/providers/PostHogProvider";
import type { ResearchContext } from "@/lib/researchContext";
import { WelcomeCard } from "@/components/onboarding/WelcomeCard";
import { ManualConcentrationCheck } from "@/components/activation/ManualConcentrationCheck";
import { AnalysisTerminal } from "@/components/screens/AnalysisTerminal";
import { PerformanceSection } from "@/components/portfolio/PerformanceSection";
import { buildWorkspaceOrganization, type WorkspaceDecisionCandidate } from "@/lib/workspaceOrganizer";
import {
  applyDecisionPreferences,
  resolveVisibleDecisionCandidate,
  useWorkspacePreferences,
} from "@/lib/useWorkspacePreferences";
import { clearDemoHandoff, readDemoHandoff, type DemoHandoff } from "@/lib/demoHandoff";
import { rememberDecisionWorkspace } from "@/lib/decisionWorkspace";
import { fmtCurrencyCompact } from "@/lib/format";

type Props = {
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  onOpenHoldingDetail?: (symbol: string, holdingData?: any) => void;
  onUploadCSV?: () => void;
  // 2026-05-17 — passed through from AppLayout so the new-user
  // WelcomeCard can open the client-owned review workspace directly.
  onOpenReview?: () => void;
  onConnectBroker?: () => void;
  // 2026-05-19 — Portfolio is now the unified diagnostic surface. The
  // ActionsPanel data feed that AnalysisTerminal used to populate
  // (positions / totalValue / attentionItems / missingSectors) now
  // flows through Portfolio. We thread the callback to the embedded
  // <AnalysisTerminal embedded /> so the contract stays the same.
  onAnalysisDataReady?: (data: { positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }) => void;
  onOpenTaxCostMap?: (symbol?: string, currentWeight?: number) => void;
};

type SortKey = "weight" | "pnl" | "dayChange" | "value" | "symbol" | "qty";
type SortDir = "asc" | "desc";
// 2026-05-19 — Portfolio + Analysis merged; the jump-bar covers the
// full diagnostic flow. "exposure" / "risk" resolve to
// divs rendered by <AnalysisTerminal embedded /> (by id, not ref) so
// we don't need refs for them here.
type SectionId =
  | "priorities"
  | "overview"
  | "exposure"
  | "risk"
  | "holdings";
type HoldingsView = "all" | "day";

// 2026-05-17 — detect the auto-loaded sample portfolio by content. The
// `sampleActive` localStorage flag is per-browser, so a user logging in
// on a 2nd device sees the same server-side rows but no flag → wrongly
// counted as a real portfolio. Symbol-set match is cross-device-safe.
const SAMPLE_PORTFOLIO_SYMBOLS = ["AAPL", "MSFT", "GOOGL", "NVDA", "AMZN", "TSLA", "JPM"];
function isSampleHoldings(holdings: { symbol: string }[]): boolean {
  if (!holdings || holdings.length !== SAMPLE_PORTFOLIO_SYMBOLS.length) return false;
  const symSet = new Set(holdings.map((h) => (h?.symbol || "").toUpperCase()));
  return SAMPLE_PORTFOLIO_SYMBOLS.every((s) => symSet.has(s));
}

function portfolioPositionItems(value: any): any[] {
  return Array.isArray(value?.items) ? value.items : Array.isArray(value?.positions) ? value.positions : [];
}

function holdingsFromPositions(items: any[]): EnrichedHolding[] {
  const total = items.reduce((sum, p) => sum + Number(p?.mkt_value || 0), 0);
  return items
    .filter((p) => p?.symbol)
    .map((p) => ({
      symbol: String(p.symbol).toUpperCase(),
      qty: p.qty ?? null,
      avg_cost: p.avg_cost ?? null,
      mkt_price: p.mkt_price ?? p.price ?? null,
      price: p.price ?? p.mkt_price ?? null,
      mkt_value: p.mkt_value ?? null,
      current_weight: p.current_weight ?? (total > 0 && p.mkt_value != null ? (Number(p.mkt_value) / total) * 100 : null),
      day_change_pct: p.day_change_pct ?? null,
      covered: false,
    }));
}

function mergePositionOverlay(enriched: EnrichedHolding[], posItems: any[]): EnrichedHolding[] {
  if (!posItems.length) return enriched;
  const posMap = new Map<string, any>();
  for (const p of posItems) {
    if (p.symbol) posMap.set(String(p.symbol).toUpperCase(), p);
  }
  return enriched.map((h) => {
    const pos = posMap.get(h.symbol?.toUpperCase());
    if (!pos) return h;
    return {
      ...h,
      day_change_pct: pos.day_change_pct ?? h.day_change_pct ?? null,
      price: pos.price ?? pos.mkt_price ?? h.price ?? h.mkt_price ?? null,
      avg_cost: h.avg_cost ?? pos.avg_cost ?? null,
      mkt_value: h.mkt_value ?? pos.mkt_value ?? null,
      mkt_price: h.mkt_price ?? pos.mkt_price ?? pos.price ?? null,
    };
  });
}

function pct(v: number | null | undefined, digits = 1): string {
  const n = Number(v);
  return Number.isFinite(n) ? `${n.toFixed(digits)}%` : "—";
}

function holdingWeightPct(h: EnrichedHolding | undefined, totalValue: number): number {
  if (!h) return 0;
  const direct = Number(h.current_weight);
  if (Number.isFinite(direct) && direct > 0) return direct;
  const value = Number(h.mkt_value);
  return totalValue > 0 && Number.isFinite(value) ? (value / totalValue) * 100 : 0;
}

function PortfolioDailyBriefPreview({
  isDemo,
  holdingsCount,
  onAsk,
}: {
  isDemo: boolean;
  holdingsCount: number;
  onAsk: (prompt: string) => void;
}) {
  const [brief, setBrief] = useState<MorningBrief | null>(null);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let alive = true;
    let fetchedUtcDay = "";
    const utcDay = () => new Date().toISOString().slice(0, 10);
    const load = () => {
      fetchedUtcDay = utcDay();
      fetchMorningBrief()
        .then((next) => {
          if (alive) setBrief(next);
        })
        .catch(() => {
          if (alive) setBrief(null);
        })
        .finally(() => {
          if (alive) setLoaded(true);
        });
    };
    const refreshIfNeeded = () => {
      if (document.visibilityState === "visible" && fetchedUtcDay !== utcDay()) load();
    };
    load();
    const interval = window.setInterval(refreshIfNeeded, 60_000);
    window.addEventListener("focus", refreshIfNeeded);
    window.addEventListener("dawo:data-refresh", load);
    document.addEventListener("visibilitychange", refreshIfNeeded);
    return () => {
      alive = false;
      window.clearInterval(interval);
      window.removeEventListener("focus", refreshIfNeeded);
      window.removeEventListener("dawo:data-refresh", load);
      document.removeEventListener("visibilitychange", refreshIfNeeded);
    };
  }, []);

  if (!loaded) return null;

  const hasPortfolioBrief = Boolean(brief?.ok && !brief.empty && !brief.skipped && !brief.market_only);
  const fallbackHeadline = holdingsCount > 0
    ? isDemo
      ? "The sample portfolio update is ready to inspect."
      : "Your portfolio update is preparing from the latest holdings."
    : "Your portfolio update appears after you add holdings.";
  const recap = hasPortfolioBrief ? brief?.portfolio_recap : null;
  const mover = Array.isArray(recap?.top_movers) ? recap.top_movers[0] : null;
  const thesis = hasPortfolioBrief ? brief?.thesis_dashboard : null;
  const atRisk = Array.isArray(thesis)
    ? thesis.filter((t) => t.status === "threatened" || t.status === "watch").length
    : 0;
  const headline = hasPortfolioBrief
    ? (brief?.narrative?.headline || "").trim()
      || (atRisk
        ? `${atRisk} ${atRisk === 1 ? "holding needs" : "holdings need"} a closer look.`
        : "Nothing major needs your attention right now.")
    : fallbackHeadline;
  const dayChangePct = typeof recap?.day_change_pct === "number" ? recap.day_change_pct : null;
  const pulse = hasPortfolioBrief ? (brief?.pulse || "steady") : "steady";
  const pulseLabel = pulse === "attention" ? "Needs review" : pulse === "strong" ? "Constructive" : "Steady";
  const factsAsOf = brief?.facts_as_of || recap?.market_context?.last_trading_date || null;
  const factsLabel = factsAsOf
    ? new Date(`${factsAsOf}T00:00:00Z`).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" })
    : null;
  const cadenceTitle = [
    brief?.generated_at ? `Facts generated ${brief.generated_at}` : null,
    brief?.narrative?.generated_at ? `Perspective generated ${brief.narrative.generated_at}` : null,
  ].filter(Boolean).join(" · ");
  const openBrief = () => {
    try {
      trackEvent("portfolio_daily_brief_opened", {
        mode: isDemo ? "demo" : "real",
        pulse,
        at_risk: atRisk,
        has_mover: Boolean(mover?.symbol),
      });
    } catch { /* ignore analytics failures */ }
    window.location.hash = "updates";
  };
  const askBrief = () => {
    try {
      trackEvent("portfolio_daily_brief_ask", {
        mode: isDemo ? "demo" : "real",
        pulse,
        at_risk: atRisk,
      });
    } catch { /* ignore analytics failures */ }
    onAsk("Summarize my portfolio update. What changed, what matters, and what should I inspect first?");
  };

  return (
    <section className="portfolioDailyBriefPreview" aria-label="Portfolio update preview">
      <div className="portfolioDailyBriefMain">
        <div className="portfolioDailyBriefKicker">
          <span className={`portfolioDailyBriefDot portfolioDailyBriefDot-${pulse}`} />
          <span>Portfolio update</span>
          {isDemo && <em>sample portfolio</em>}
        </div>
        <div className="portfolioDailyBriefHeadline rd-display">{headline}</div>
        <div className="portfolioDailyBriefMeta">
          {!hasPortfolioBrief && holdingsCount > 0 && (
            <span>{holdingsCount} holdings</span>
          )}
          {dayChangePct != null && (
            <span className="rd-num">{dayChangePct >= 0 ? "+" : ""}{dayChangePct.toFixed(1)}% portfolio</span>
          )}
          {mover?.symbol && (
            <span>
              <b className="rd-display">{mover.symbol}</b>
              {typeof mover.change_pct === "number" && (
                <> <span className="rd-num">{mover.change_pct >= 0 ? "+" : ""}{mover.change_pct.toFixed(1)}%</span></>
              )}
            </span>
          )}
          <span>{atRisk ? `${atRisk} to review` : pulseLabel}</span>
          {hasPortfolioBrief && (
            <span className="portfolioDailyBriefCadence" title={cadenceTitle || undefined}>
              {factsLabel ? `Facts through ${factsLabel}` : "Facts update daily"} · Weekly perspective
            </span>
          )}
        </div>
      </div>
      <div className="portfolioDailyBriefActions">
        <button type="button" className="portfolioDailyBriefPrimary" onClick={openBrief}>
          Open brief
        </button>
        <button type="button" className="portfolioDailyBriefSecondary" onClick={askBrief}>
          Ask Dawo
        </button>
      </div>
    </section>
  );
}

// Plain words for what each section shows. "Overview" said nothing about a
// block that is mostly the performance chart; "Exposure" is a term this
// customer has heard without necessarily knowing, and "Breakdown" is the same
// idea in a word nobody has to be taught.
const SECTIONS: { id: SectionId; label: string }[] = [
  { id: "priorities", label: "Priorities" },
  { id: "overview", label: "Activity" },
  { id: "holdings", label: "Holdings" },
  { id: "exposure", label: "Risk" },
];

export function PortfolioScreen({ onOpenResearch, onOpenHoldingDetail, onUploadCSV, onOpenReview, onConnectBroker, onAnalysisDataReady, onOpenTaxCostMap, holdingsOnly }: Props & { holdingsOnly?: boolean }) {
  const { planTier, isDemoSession, displayCurrency, locale } = useAuth();
  const { sendMessage: _chatSend, toggleChatDrawer } = useChat();
  const { isHighlighted: panelHighlighted } = usePanelCommand();
  const {
    preferences,
    selectDecisionCandidate,
    pinDecisionCandidate,
    unpinDecisionCandidate,
    hideDecisionCandidate,
    showAllDecisionCandidates,
  } = useWorkspacePreferences();
  const askDawo = useCallback((prompt: string) => {
    toggleChatDrawer();
    _chatSend(prompt, { screen: "portfolio" });
  }, [_chatSend, toggleChatDrawer]);
  const [metrics, setMetrics] = useState<any>(null);
  const [holdings, setHoldings] = useState<EnrichedHolding[]>([]);
  const [risk, setRisk] = useState<any>(null);
  const [xray, setXray] = useState<any>(null);
  const [perfData, setPerfData] = useState<any>(null);
  // 2026-05-19 — Window-shared perfData. PerformanceChart fires
  // onPerfDataLoaded after each fetch (initial + window change). We
  // prefer this over `perfData` (which only fetches at window="year")
  // so the metric tiles in PerformanceSection reflect whatever window
  // the user picked. Falls back to `perfData` on first paint before
  // the chart's first load resolves.
  const [livePerfData, setLivePerfData] = useState<any>(null);
  const [performanceWindow, setPerformanceWindow] = useState("ytd");
  const [loading, setLoading] = useState(true);
  const [metricsReady, setMetricsReady] = useState(false);
  const [sortKey, setSortKey] = useState<SortKey>("weight");
  const [expandedRow, setExpandedRow] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [searchQuery, setSearchQuery] = useState("");
  const [activeSection, setActiveSection] = useState<SectionId>("priorities");
  const [holdingsView, setHoldingsView] = useState<HoldingsView>("all");

  // Add position form + CSV import + account filter
  const [showAddForm, setShowAddForm] = useState(false);
  const [showCsvImport, setShowCsvImport] = useState(false);
  const [showManualCheck, setShowManualCheck] = useState(false);
  const [demoHandoff, setDemoHandoff] = useState<DemoHandoff | null>(null);
  const [loadingSample, setLoadingSample] = useState(false);
  const [sampleError, setSampleError] = useState<string | null>(null);
  // 2026-05-17 — user-scope the sample-portfolio flags so a user who
  // deletes their account and creates a new one on the same browser
  // doesn't inherit the stale "auto-load already done" flag.
  const [userId, setUserId] = useState<string | null>(null);
  // 2026-05-17 — track whether the current holdings came from the auto-loaded
  // sample so we can render a "Sample portfolio — replace with yours" banner
  // above the holdings view until the user imports real data.
  //
  // CRITICAL: initialize to `false` on BOTH server and client. Reading
  // localStorage in the useState initializer caused an SSR/client
  // hydration mismatch (server rendered false, client rendered true if
  // the flag was set) → Next.js threw → error boundary surfaced
  // "Something went wrong". Sync from localStorage in a useEffect
  // instead — runs only after hydration.
  const [sampleActive, setSampleActive] = useState<boolean>(false);
  const hasPortfolioForDecisionWorkspace = holdings.length > 0;
  const hasRealPortfolio = !sampleActive && !isSampleHoldings(holdings) && hasPortfolioForDecisionWorkspace;
  const showDecisionWorkspace = !holdingsOnly && (isDemoSession || hasPortfolioForDecisionWorkspace);
  const [accounts, setAccounts] = useState<string[]>([]);
  const [accountTypeMap, setAccountTypeMap] = useState<Record<string, string>>({});
  const [accountNameMap, setAccountNameMap] = useState<Record<string, string>>({});
  const [selectedAccount, _setSelectedAccount] = useState<string | null>(null);
  const setSelectedAccount = useCallback((acct: string | null) => {
    _setSelectedAccount(acct);
    // Share with Dawo chat so advisor has account context
    if (typeof window !== "undefined") {
      if (acct) localStorage.setItem("dawo_selected_account", acct);
      else localStorage.removeItem("dawo_selected_account");
    }
  }, []);
  const [showAccountCreate, setShowAccountCreate] = useState(false);
  const [accountSummaries, setAccountSummaries] = useState<AccountSummary[]>([]);
  const isPro = planTier === "pro" || planTier === "investor" || planTier === "advisor";
  const [addSymbol, setAddSymbol] = useState("");
  const [addQty, setAddQty] = useState("");
  const [addCost, setAddCost] = useState("");
  // Inline edit/delete state
  const [editingSymbol, setEditingSymbol] = useState<string | null>(null);
  const [editQty, setEditQty] = useState("");
  const [editCost, setEditCost] = useState("");
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [dataWarming, setDataWarming] = useState(false);
  const [addingSaving, setAddingSaving] = useState(false);
  // Bulk edit state
  const [bulkEditMode, setBulkEditMode] = useState(false);
  const [bulkEdits, setBulkEdits] = useState<Record<string, { qty: string; avgCost: string }>>({});
  const [bulkSaving, setBulkSaving] = useState(false);
  // Toast notification
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const [taxSplitBySymbol, setTaxSplitBySymbol] = useState<Record<string, { st: number; lt: number; count: number }>>({});
  const [reviewAgendaCandidateIds, setReviewAgendaCandidateIds] = useState<Set<string>>(() => new Set());
  const [reviewWorkspaceAvailable, setReviewWorkspaceAvailable] = useState<boolean | null>(null);
  const [reviewAgendaSavingId, setReviewAgendaSavingId] = useState<string | null>(null);
  const [examinedDecisionCandidateId, setExaminedDecisionCandidateId] = useState<string | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    let alive = true;
    if (!showDecisionWorkspace) {
      setReviewWorkspaceAvailable(null);
      setReviewAgendaCandidateIds(new Set());
      return () => { alive = false; };
    }
    getWealthReviewWorkspace()
      .then((next) => {
        if (!alive) return;
        setReviewWorkspaceAvailable(Boolean(next.relationship && next.active_review));
        setReviewAgendaCandidateIds(new Set(
          next.items
            .filter((item) => item.item_type === "priority" && Boolean(item.source_ref))
            .map((item) => String(item.source_ref)),
        ));
      })
      .catch(() => {
        if (alive) setReviewWorkspaceAvailable(false);
      });
    return () => { alive = false; };
  }, [showDecisionWorkspace]);

  useEffect(() => {
    if (!isDemoSession) setDemoHandoff(readDemoHandoff());
  }, [isDemoSession]);

  const dismissDemoHandoff = useCallback(() => {
    clearDemoHandoff();
    setDemoHandoff(null);
  }, []);

  const demoHandoffNotice = !holdingsOnly && !isDemoSession && demoHandoff ? (
    <section className="portfolioDemoHandoff" aria-label="Continue from demo">
      <div>
        <strong>Now make the decision yours.</strong>
        <span>
          {demoHandoff.decision?.symbol
            ? `You were examining ${demoHandoff.decision.symbol}${demoHandoff.decision.targetWeight != null ? ` at a ${(demoHandoff.decision.targetWeight * 100).toFixed(0)}% target` : ""}. Add your holdings to rebuild that question with your exposure, tax lots, and research.`
            : "The demo showed the workflow. Add your holdings to rebuild the exposure, research, tax cost, and watch conditions with your data."}
        </span>
      </div>
      <div className="portfolioDemoHandoffActions">
        <button type="button" onClick={() => setShowCsvImport(true)}>Import holdings</button>
        <button type="button" className="portfolioDemoHandoffDismiss" onClick={dismissDemoHandoff} aria-label="Dismiss demo handoff">Dismiss</button>
      </div>
    </section>
  ) : null;

  // ── Conviction surface (ACC / wedge — Batch 1) ──────────────────────────
  // Flag-gated (redesign): when off, none of the conviction UI mounts and the
  // page renders byte-identical to before. The per-holding lens REPORTS status
  // (your view / open question / no view yet) — it is a calm STATUS surface,
  // never an action queue or a nag. The user authors the conviction; Dawo
  // supplies evidence + keeps the record. Research, not advice.
  const rd = useRedesign();
  // symbol → lens status. "authored" wins, then "revisit" (firing), then
  // "open" (a surfaced open question), else "none" (calm, not a nag).
  type ConvictionStatus = "authored" | "revisit" | "open" | "none";
  const [convictionBySymbol, setConvictionBySymbol] = useState<Record<string, { status: ConvictionStatus; action?: string }>>({});
  // Which row's inline "Record your view" capture form is open (row-expand).
  const [captureOpenSymbol, setCaptureOpenSymbol] = useState<string | null>(null);
  // The set of held symbols drives the per-symbol examined-conviction fetch.
  // Memoized to a stable comma-key so the effect only re-runs when the actual
  // symbol set changes (not on every metric/price re-render).
  const heldSymbolsKey = useMemo(
    () => Array.from(new Set(holdings.map((h) => (h.symbol || "").toUpperCase()).filter(Boolean))).sort().join(","),
    [holdings],
  );

  // Section refs for scroll-to and the active-section tracker. The embedded
  // AnalysisTerminal owns the Exposure and Risk divs, which we resolve within
  // this PortfolioScreen instance after they mount.
  const prioritiesRef = useRef<HTMLElement>(null);
  const overviewRef = useRef<HTMLElement>(null);
  const holdingsRef = useRef<HTMLElement>(null);
  const coverageRef = useRef<HTMLElement | null>(null);   // the holdings coverage table on the tab
  const stickyHeaderRef = useRef<HTMLDivElement>(null);
  // Root of THIS PortfolioScreen instance. PortfolioScreen is mounted in
  // multiple AppLayout containers (desktop + a display:none mobile zone), so
  // section lookups must be scoped here — a global document.getElementById can
  // resolve to a hidden instance's #exposure/#risk and the scroll
  // would silently no-op.
  const rootRef = useRef<HTMLDivElement>(null);
  // Mobile: the section tabs share one row with the title and scroll
  // horizontally, so keep the scroll-spy active tab in view.
  const sectionTabsRef = useRef<HTMLDivElement>(null);
  const scrollToSection = (id: SectionId) => {
    // Overview/Holdings have local refs; Exposure/Risk are
    // rendered by the embedded <AnalysisTerminal> and resolve by id only once
    // it has finished its own data load. The previous hand-rolled
    // findScrollParent + scrollTo assumed a specific scroll container, which the
    // left-rail relayout changed — so those three tabs silently no-op'd. Use
    // native scrollIntoView (the browser finds the real scrollable ancestor
    // itself) and offset the landing via CSS scroll-margin-top. Retry briefly so
    // a click during the embedded sections' load still lands once they mount.
    const ownedRefs: Partial<Record<SectionId, React.RefObject<HTMLElement | null>>> = {
      priorities: prioritiesRef,
      overview: overviewRef,
      holdings: holdingsOnly ? holdingsRef : coverageRef,   // the visible one: the coverage table on the tab, the editing table in Positions
    };
    let attempts = 0;
    const go = () => {
      // Scope the id lookup to THIS instance's root (not global) so we never
      // target a hidden duplicate. Retry briefly while the embedded
      // <AnalysisTerminal> sections mount.
      const el: HTMLElement | null =
        ownedRefs[id]?.current ??
        (rootRef.current?.querySelector<HTMLElement>(`#${id}`) ?? null);
      if (!el) {
        if (attempts++ < 20) requestAnimationFrame(go);
        return;
      }
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    go();
  };

  // Resolve userId from supabase session — used to namespace the
  // sample-portfolio + welcome-card localStorage flags so a user who
  // deleted their account and signed up fresh on the same browser
  // gets a clean onboarding (rather than inheriting the previous
  // user's "auto-load already done" flag).
  useEffect(() => {
    let cancelled = false;
    supabase.auth.getSession().then(({ data }) => {
      const uid = data?.session?.user?.id;
      if (!cancelled && uid) setUserId(uid);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  // Active-section tracking. Portfolio owns Overview/Holdings; the embedded
  // AnalysisTerminal contributes Exposure/Risk via scoped id lookups.
  useEffect(() => {
    const q = (sel: string) => rootRef.current?.querySelector<HTMLElement>(sel) ?? null;
    const sectionEls = (): { id: SectionId; el: HTMLElement | null }[] => [
      { id: "priorities", el: prioritiesRef.current },
      { id: "overview", el: overviewRef.current },
      { id: "holdings", el: coverageRef.current ?? holdingsRef.current },
      { id: "exposure", el: q("#exposure") },
      { id: "risk", el: q("#risk") },
    ];
    const getScrollParents = (el: HTMLElement | null): HTMLElement[] => {
      const parents: HTMLElement[] = [];
      let p = el?.parentElement ?? null;
      while (p) {
        const style = getComputedStyle(p);
        if (/(auto|scroll|overlay)/.test(style.overflowY)) parents.push(p);
        p = p.parentElement;
      }
      return parents;
    };
    let raf = 0;
    const updateActiveSection = () => {
      raf = 0;
      const stickyBottom = stickyHeaderRef.current?.getBoundingClientRect().bottom ?? 0;
      const offset = Math.max(88, stickyBottom + 10);
      const entries = sectionEls();
      let active: SectionId = showDecisionWorkspace ? "priorities" : "overview";
      for (let i = entries.length - 1; i >= 0; i--) {
        const el = entries[i].el;
        if (el && el.offsetParent !== null && el.getBoundingClientRect().height > 0) {
          if (el.getBoundingClientRect().top <= offset) {
            active = entries[i].id;
            break;
          }
        }
      }
      setActiveSection(active === "risk" ? "exposure" : active);
    };
    const scheduleActiveSectionUpdate = () => {
      if (raf || typeof window === "undefined") return;
      raf = window.requestAnimationFrame(updateActiveSection);
    };
    const scrollParents = getScrollParents(rootRef.current);
    scrollParents.forEach((el) => el.addEventListener("scroll", scheduleActiveSectionUpdate, { passive: true }));
    window.addEventListener("scroll", scheduleActiveSectionUpdate, { passive: true, capture: true });
    window.addEventListener("resize", scheduleActiveSectionUpdate, { passive: true });
    const observer = rootRef.current ? new MutationObserver(scheduleActiveSectionUpdate) : null;
    observer?.observe(rootRef.current!, { childList: true, subtree: true });
    scheduleActiveSectionUpdate();
    return () => {
      if (raf) window.cancelAnimationFrame(raf);
      observer?.disconnect();
      scrollParents.forEach((el) => el.removeEventListener("scroll", scheduleActiveSectionUpdate));
      window.removeEventListener("scroll", scheduleActiveSectionUpdate, { capture: true } as EventListenerOptions);
      window.removeEventListener("resize", scheduleActiveSectionUpdate);
    };
  }, [loading, showDecisionWorkspace]);

  // Keep the scroll-spy active tab centered in the horizontally-scrollable
  // mobile tab strip so the user always sees which section they're in.
  useEffect(() => {
    const nav = sectionTabsRef.current;
    if (!nav) return;
    // `.sectionNavItemActive` since the jump bar became the shared SectionNav.
    // The old selector was `.portfolioSectionTabActive`, which stopped matching
    // anything the moment the markup changed — leaving the strip silently
    // failing to centre the active section on mobile, with nothing to notice.
    const active = nav.querySelector<HTMLElement>(".sectionNavItemActive");
    if (!active) return;
    // The scroll container is now the ScrollHint wrapper (the nav's parent),
    // not the nav itself — scroll THAT so the active pill stays centered.
    const scroller = (nav.parentElement as HTMLElement | null) ?? nav;
    const target = active.offsetLeft - scroller.clientWidth / 2 + active.clientWidth / 2;
    scroller.scrollTo({ left: Math.max(0, target), behavior: "smooth" });
  }, [activeSection]);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setDataWarming(false);
    const acct = selectedAccount || undefined;
    (async () => {
      try {
        // Fetch accounts list (non-blocking, only on first load)
        if (!selectedAccount) {
          import("@/lib/client").then(({ portfolioAccounts }) =>
            portfolioAccounts().then(r => {
              const raw = r?.accounts || [];
              if (!cancelled) {
                setAccounts(raw.map((a: any) => typeof a === "string" ? a : a.account_id).filter(Boolean));
                const typeMap: Record<string, string> = {};
                const nameMap: Record<string, string> = {};
                for (const a of raw) {
                  if (a && typeof a === "object" && a.account_id) {
                    typeMap[a.account_id] = a.account_type || "taxable";
                    if (a.client_name) nameMap[a.account_id] = a.client_name;
                  }
                }
                setAccountTypeMap(typeMap);
                setAccountNameMap(nameMap);
                // Store full account summaries for AccountCards
                const summaries: AccountSummary[] = raw
                  .filter((a: any) => a && typeof a === "object" && a.account_id)
                  .map((a: any) => ({
                    account_id: a.account_id,
                    client_name: a.client_name,
                    account_type: a.account_type || "taxable",
                    tax_classification: a.tax_classification,
                  }));
                setAccountSummaries(summaries);
              }
            }).catch(() => {})
          );
        }

        const applyTaxLots = (result: Awaited<ReturnType<typeof getTaxUnrealized>>) => {
          if (cancelled || !result?.positions) return;
          const bySymbol: Record<string, { st: number; lt: number; count: number }> = {};
          for (const lot of result.positions) {
            const sym = lot.symbol;
            if (!bySymbol[sym]) bySymbol[sym] = { st: 0, lt: 0, count: 0 };
            bySymbol[sym].count += 1;
            if (lot.term === "short") bySymbol[sym].st += lot.total_gain;
            else bySymbol[sym].lt += lot.total_gain;
          }
          setTaxSplitBySymbol(bySymbol);
        };

        // Demo sessions are entitled server-side even though they do not carry
        // a visible paid subscription. Load their seeded lots as core portfolio
        // data so the first priority never flashes a false missing-data warning.
        const taxLotsPromise = (isPro || isDemoSession) ? getTaxUnrealized() : null;
        if (taxLotsPromise && !isDemoSession) {
          taxLotsPromise.then(applyTaxLots).catch(() => {});
        }

        const metricsPromise = portfolioMetrics(undefined, acct);
        const enrichedPromise = portfolioEnrichedHoldings(acct);
        const positionsPromise = portfolioPositions(acct);
        const secondaryPromise = Promise.allSettled([
          portfolioRiskAnalytics(acct).catch(() => null),
          portfolioXray(acct).catch(() => null),
          portfolioPerformance("year").catch(() => null),
        ]);

        const coreResults = await Promise.allSettled([
          metricsPromise,
          enrichedPromise,
          ...(isDemoSession && taxLotsPromise ? [taxLotsPromise] : []),
        ]);
        if (cancelled) return;
        if (coreResults[0].status === "fulfilled") setMetrics(coreResults[0].value);
        if (coreResults[2]?.status === "fulfilled") applyTaxLots(coreResults[2].value);
        setMetricsReady(true);

        // Merge enriched holdings with positions day_change data. The positions
        // endpoint returns `positions`; older UI code only looked for `items`,
        // leaving the page blank when the deeper coverage call timed out.
        let enriched: EnrichedHolding[] = [];
        if (coreResults[1].status === "fulfilled") {
          enriched = coreResults[1].value?.holdings || coreResults[1].value || [];
        }
        setHoldings(enriched);
        if (enriched.length > 0) setLoading(false);

        positionsPromise
          .then((value) => {
            if (cancelled) return;
            const posItems = portfolioPositionItems(value);
            if (posItems.length > 0) {
              setHoldings((prev) => {
                const base = prev.length > 0 ? prev : holdingsFromPositions(posItems);
                return mergePositionOverlay(base, posItems);
              });
            }
            setLoading(false);
          })
          .catch(() => {
            if (!cancelled) setLoading(false);
          });

        if (enriched.length === 0) {
          window.setTimeout(() => {
            if (!cancelled) setLoading(false);
          }, 8000);
        }

        secondaryPromise.then(results => {
          if (cancelled) return;

          if (results[0].status === "fulfilled" && results[0].value) setRisk(results[0].value);
          if (results[2].status === "fulfilled" && results[2].value) setPerfData(results[2].value);

          // Determine if we need background retries.
          // Trigger when:
          //   (a) backend explicitly signals data_warming (sector_weights
          //       missing or all "Unknown" — see /portfolio/xray route)
          //   (b) xray call failed entirely (null result)
          //   (c) we have positions but no signals AND no sector data —
          //       i.e. signals haven't propagated for the seeded portfolio
          // Avoids the previous fragile heuristic that triggered whenever
          // pe/roe/div_yield were ALL falsy, which false-positives for any
          // portfolio of zero-yield positions and held the warming banner
          // for the full 59s retry window.
          const needsWarmup = results[1].status === "fulfilled" && (results[1].value as any)?.data_warming;
          const perfMissing = !(results[2].status === "fulfilled" && results[2].value);

          if (results[1].status === "fulfilled" && results[1].value) {
            setXray(results[1].value?.xray || results[1].value);
          }

          const xrayVal: any = results[1].status === "fulfilled" ? (results[1].value?.xray || results[1].value) : null;
          const xrayMissing = !xrayVal;
          const haveSignals =
            Number.isFinite(xrayVal?.valuation?.pe) ||
            Number.isFinite(xrayVal?.quality?.roe) ||
            Number.isFinite(xrayVal?.income?.div_yield) ||
            (Array.isArray(xrayVal?.sector_weights) &&
              xrayVal.sector_weights.some(
                (s: any) => s?.sector && s.sector !== "Unknown" && (s.weight || s.weight_pct),
              ));

          // Show the warming banner only while the X-ray evidence is missing.
          // Performance history is slower secondary data; it retries in the
          // background without blocking the portfolio surface from
          // dismissing once xray is good. Previously the banner could
          // stay up for ~70s while perf history caught up, even though
          // the portfolio evidence was already usable.
          const xrayIncomplete = xrayMissing || (!haveSignals && !!xrayVal);
          const needsRetry = Boolean(needsWarmup) || xrayIncomplete || perfMissing;
          if (xrayIncomplete) setDataWarming(true);

          if (needsRetry && !cancelled) {
            // Shorter retry window now that xray data lands fast after
            // the unit fix (no more 30-45s aggregation lag). Backoff up
            // to ~25s — enough for any transient backend hiccup.
            const retryDelays = [2000, 4000, 8000, 12000];
            let attempt = 0;
            const doRetry = () => {
              if (cancelled || attempt >= retryDelays.length) {
                if (!cancelled) setDataWarming(false);
                return;
              }
              setTimeout(() => {
                if (cancelled) return;
                Promise.allSettled([
                  portfolioMetrics(undefined, acct),
                  portfolioEnrichedHoldings(acct),
                  portfolioXray(acct).catch(() => null),
                  portfolioRiskAnalytics(acct).catch(() => null),
                  portfolioPerformance("year").catch(() => null),
                ]).then(retry => {
                  if (cancelled) return;
                  if (retry[0].status === "fulfilled") { setMetrics(retry[0].value); setMetricsReady(true); }
                  if (retry[1].status === "fulfilled") {
                    const h = retry[1].value?.holdings || [];
                    if (h.length > 0) setHoldings((prev) => mergePositionOverlay(h, prev));
                  }
                  // 2026-05-17 — only overwrite xray when the retry returned
                  // RICHER data than we already have. Previously the retry
                  // always called `setXray(retry value || warming flag)`, so
                  // an in-flight retry that returned `{data_warming: true}`
                  // (no xray payload yet) would clobber a previously-good
                  // X-ray state, making portfolio evidence disappear seconds
                  // after it first appeared.
                  if (retry[2].status === "fulfilled" && retry[2].value) {
                    const candidate = (retry[2].value as any)?.xray || retry[2].value;
                    const candidateHasSignals =
                      Number.isFinite(candidate?.valuation?.pe) ||
                      Number.isFinite(candidate?.quality?.roe) ||
                      Number.isFinite(candidate?.income?.div_yield) ||
                      (Array.isArray(candidate?.sector_weights) &&
                        candidate.sector_weights.some(
                          (s: any) => s?.sector && s.sector !== "Unknown" && (s.weight || s.weight_pct),
                        ));
                    // Accept the retry value when (a) it has signals, or
                    // (b) we have no existing xray yet (better than nothing).
                    // Skip the overwrite when retry is degraded but we
                  // already have a good X-ray cached in component state.
                    setXray((prev: any) => (candidateHasSignals || !prev) ? candidate : prev);
                  }
                  if (retry[3].status === "fulfilled" && retry[3].value) setRisk(retry[3].value);
                  if (retry[4].status === "fulfilled" && retry[4].value) setPerfData(retry[4].value);

                  // Check if still warming or data incomplete
                  const stillWarming = (retry[2].status === "fulfilled" && (retry[2].value as any)?.data_warming);
                  const retryXray = retry[2].status === "fulfilled" ? ((retry[2].value as any)?.xray || retry[2].value) : null;
                  const stillHaveSignals =
                    Number.isFinite(retryXray?.valuation?.pe) ||
                    Number.isFinite(retryXray?.quality?.roe) ||
                    Number.isFinite(retryXray?.income?.div_yield) ||
                    (Array.isArray(retryXray?.sector_weights) &&
                      retryXray.sector_weights.some(
                        (s: any) => s?.sector && s.sector !== "Unknown" && (s.weight || s.weight_pct),
                      ));
                  const stillXrayIncomplete = !stillHaveSignals;
                  const stillMissingPerf = !(retry[4].status === "fulfilled" && retry[4].value);
                  // 2026-05-17 — dismiss the warming banner as soon as
                  // xray is complete; performance history retries silently in
                  // the background but don't block UX. Previously the
                  // banner stayed up for ~70s waiting on perf history.
                  if (!stillXrayIncomplete) setDataWarming(false);
                  if (stillWarming || stillXrayIncomplete || stillMissingPerf) {
                    attempt++;
                    doRetry();
                  }
                });
              }, retryDelays[attempt]);
            };
            doRetry();
          }
        }).catch(() => {
          if (!cancelled) setDataWarming(false);
        });
      } catch {
        if (!cancelled) {
          setMetricsReady(true);
          setLoading(false);
        }
      }
    })();
    return () => { cancelled = true; };
  }, [selectedAccount, isDemoSession, isPro]);

  // Lightweight re-fetch after add/edit/delete — avoids full page reload
  const refreshHoldings = useCallback(async () => {
    const acct = selectedAccount || undefined;
    try {
      const results = await Promise.allSettled([
        portfolioMetrics(undefined, acct),
        portfolioEnrichedHoldings(acct),
        portfolioPositions(acct),
        portfolioXray(acct).catch(() => null),
      ]);
      if (results[0].status === "fulfilled") { setMetrics(results[0].value); setMetricsReady(true); }
      let enriched: EnrichedHolding[] = [];
      if (results[1].status === "fulfilled") {
        enriched = results[1].value?.holdings || results[1].value || [];
      }
      let posItems: any[] = [];
      if (results[2].status === "fulfilled") {
        posItems = portfolioPositionItems(results[2].value);
      }
      if (enriched.length === 0 && posItems.length > 0) enriched = holdingsFromPositions(posItems);
      enriched = mergePositionOverlay(enriched, posItems);
      setHoldings(enriched);
      if (results[3].status === "fulfilled" && results[3].value) setXray(results[3].value?.xray || results[3].value);
    } catch { /* fail silently — data will refresh on next load */ }
  }, [selectedAccount]);

  // Toast notification helper
  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToastMsg(null), 3000);
  }, []);

  // Computed values
  const totalValue = metrics?.total_value || metrics?.totalValue || 0;
  const totalPnl = holdings.reduce((s, h) => s + (h.unrealized_pnl || 0), 0);
  const dayChange = holdings.reduce((s, h) => {
    const price = h.price || h.mkt_price || 0;
    const pct = h.day_change_pct || 0;
    const prevPrice = pct !== 0 ? price / (1 + pct / 100) : price;
    const qty = h.qty || 0;
    return s + (price - prevPrice) * qty;
  }, 0);
  const dayChangePct = totalValue > 0 ? (dayChange / (totalValue - dayChange)) * 100 : 0;

  // Sort + filter
  const handleSort = (key: SortKey) => {
    if (key === sortKey) setSortDir(sortDir === "desc" ? "asc" : "desc");
    else { setSortKey(key); setSortDir("desc"); }
  };

  const filtered = useMemo(() => {
    if (!searchQuery.trim()) return holdings;
    const q = searchQuery.toLowerCase();
    return holdings.filter(h =>
      h.symbol?.toLowerCase().includes(q) ||
      h.sector?.toLowerCase().includes(q) ||
      h.industry?.toLowerCase().includes(q)
    );
  }, [holdings, searchQuery]);

  const sorted = useMemo(() => {
    const mult = sortDir === "desc" ? -1 : 1;
    return [...filtered].sort((a, b) => {
      let av = 0, bv = 0;
      switch (sortKey) {
        case "symbol": return mult * (a.symbol || "").localeCompare(b.symbol || "");
        case "weight": av = a.current_weight || 0; bv = b.current_weight || 0; break;
        case "pnl": av = a.unrealized_pnl || 0; bv = b.unrealized_pnl || 0; break;
        case "dayChange": av = a.day_change_pct || 0; bv = b.day_change_pct || 0; break;
        case "value": av = a.mkt_value || 0; bv = b.mkt_value || 0; break;
        case "qty": av = a.qty || 0; bv = b.qty || 0; break;
      }
      return (av - bv) * mult;
    });
  }, [filtered, sortKey, sortDir]);

  const onHoldingClick = (h: EnrichedHolding) => {
    if (holdingsOnly) {
      // In Positions view, toggle inline expansion
      setExpandedRow(prev => prev === h.symbol ? null : h.symbol);
    } else if (onOpenHoldingDetail) {
      onOpenHoldingDetail(h.symbol, h);
    } else {
      onOpenResearch(h.symbol);
    }
  };

  const handleAddPosition = async () => {
    if (!addSymbol.trim() || !addQty) return;
    if (!/^[A-Z0-9.]{1,12}$/i.test(addSymbol.trim())) { showToast("Invalid symbol format"); return; }
    setAddingSaving(true);
    try {
      const { addPosition } = await import("@/lib/client");
      await addPosition(addSymbol.trim(), parseFloat(addQty), parseFloat(addCost) || 0);
      const sym = addSymbol.trim();
      setShowAddForm(false);
      setAddSymbol("");
      setAddQty("");
      setAddCost("");
      showToast(`Added ${sym}`);
      await refreshHoldings();
    } catch (e: any) { showToast(`Failed to add: ${e?.message || "Unknown error"}`); }
    finally { setAddingSaving(false); }
  };

  const handleExport = async () => {
    try {
      const { exportPortfolioCsv } = await import("@/lib/client");
      await exportPortfolioCsv();
    } catch { alert("Failed to export"); }
  };

  const handleExportMemo = async () => {
    try {
      const { exportPortfolioMemo } = await import("@/lib/client");
      await exportPortfolioMemo();
    } catch (e: any) {
      alert(
        e?.status === 403 ? "Portfolio review export is a Pro feature."
        : e?.status === 404 ? "No portfolio to export yet."
        : "Failed to export",
      );
    }
  };

  const handleInlineEdit = (h: EnrichedHolding) => {
    setEditingSymbol(h.symbol);
    setEditQty(String(h.qty || 0));
    setEditCost(String(h.avg_cost || 0));
    setConfirmDelete(null);
  };

  const handleInlineSave = async () => {
    if (!editingSymbol) return;
    try {
      const { updatePosition } = await import("@/lib/client");
      await updatePosition(editingSymbol, {
        qty: parseFloat(editQty) || 0,
        avg_cost: parseFloat(editCost) || 0,
      });
      const sym = editingSymbol;
      setEditingSymbol(null);
      showToast(`Updated ${sym}`);
      await refreshHoldings();
    } catch (e: any) { showToast(`Failed to update: ${e?.message || "Unknown error"}`); }
  };

  const handleInlineDelete = async (symbol: string) => {
    try {
      const { deletePosition } = await import("@/lib/client");
      await deletePosition(symbol);
      setConfirmDelete(null);
      showToast(`Removed ${symbol}`);
      await refreshHoldings();
    } catch (e: any) { showToast(`Failed to remove: ${e?.message || "Unknown error"}`); }
  };

  // Bulk edit handlers
  const enterBulkEdit = () => {
    const edits: Record<string, { qty: string; avgCost: string }> = {};
    for (const h of holdings) {
      edits[h.symbol] = { qty: String(h.qty || 0), avgCost: String(h.avg_cost || 0) };
    }
    setBulkEdits(edits);
    setBulkEditMode(true);
    setEditingSymbol(null);
    setConfirmDelete(null);
  };

  const handleBulkSave = async () => {
    setBulkSaving(true);
    try {
      const { updatePosition } = await import("@/lib/client");
      const changed = Object.entries(bulkEdits).filter(([sym, edit]) => {
        const h = holdings.find(x => x.symbol === sym);
        return h && (String(h.qty || 0) !== edit.qty || String(h.avg_cost || 0) !== edit.avgCost);
      });
      if (changed.length === 0) { showToast("No changes to save"); setBulkEditMode(false); setBulkEdits({}); return; }
      const results = await Promise.allSettled(
        changed.map(([sym, edit]) =>
          updatePosition(sym, { qty: parseFloat(edit.qty) || 0, avg_cost: parseFloat(edit.avgCost) || 0 })
        )
      );
      const succeeded = results.filter(r => r.status === "fulfilled").length;
      const failed = results.filter(r => r.status === "rejected").length;
      showToast(`Updated ${succeeded} position${succeeded !== 1 ? "s" : ""}${failed ? `, ${failed} failed` : ""}`);
      setBulkEditMode(false);
      setBulkEdits({});
      await refreshHoldings();
    } catch (e: any) { showToast(`Bulk save failed: ${e?.message || "Unknown error"}`); }
    finally { setBulkSaving(false); }
  };

  // ── Sample portfolio: auto-load on first visit + banner state ────────
  // 2026-05-17 — CRITICAL: these hooks MUST stay above the early LoadingState
  // return. React's Rules of Hooks require hook count to be stable across
  // renders; placing these effects after the early return caused "Rendered more
  // hooks than during the previous render" — the initial render returned before
  // they fired, subsequent renders (with data loaded) ran them all.
  //
  // Auto-load: silent CSV import of mega-cap sample for brand-new users
  // landing with 0 holdings (non-demo). Fires once per user thanks to
  // the user-scoped `dawo_autoload_sample_done_{userId}` localStorage
  // flag (2026-05-17 — was a global key, now per-user so account
  // deletion + recreation on the same browser gets a fresh onboarding).
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (!userId) return; // wait for session resolution
    if (isDemoSession) return;
    if (loading || metricsReady === false) return;
    if (holdings.length > 0) return;
    if (loadingSample) return;
    if (localStorage.getItem(`dawo_autoload_sample_done_${userId}`) === "1") return;
    loadSamplePortfolio(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, isDemoSession, loading, metricsReady, holdings.length, loadingSample]);

  // Post-mount sync of sampleActive from localStorage. Separate from the
  // useState initializer to avoid SSR/client hydration mismatch. Keyed
  // by userId so it doesn't bleed across account switches on the same browser.
  useEffect(() => {
    if (!userId) return;
    try {
      if (localStorage.getItem(`dawo_sample_active_${userId}`) === "1") {
        setSampleActive(true);
      }
    } catch {}
  }, [userId]);

  // Clear the sample-active flag when a real (non-sample) import lands.
  useEffect(() => {
    const onImport = () => {
      try {
        if (userId) localStorage.removeItem(`dawo_sample_active_${userId}`);
      } catch {}
      setSampleActive(false);
    };
    window.addEventListener("portfolio-real-imported", onImport);
    return () => window.removeEventListener("portfolio-real-imported", onImport);
  }, [userId]);

  // Refetch holdings whenever any import lands (CSV via AppLayout,
  // CSV via PortfolioScreen, transactions, etc.). Without this listener
  // the table only updated on SWR's natural refresh cycle, which made
  // it look like nothing happened after the modal closed.
  useEffect(() => {
    const onPortfolioImported = () => {
      refreshHoldings().catch(() => {});
    };
    window.addEventListener("portfolio-imported", onPortfolioImported);
    return () => window.removeEventListener("portfolio-imported", onPortfolioImported);
  }, [refreshHoldings]);

  // ── Build the per-holding conviction-status map (the lens) ──────────────
  // One join across two reads: GET /open-questions (held positions with no
  // fresh authored conviction → "open") and per-symbol GET /examined-conviction
  // (the user's authored calls → "authored"; an unresolved firing revisit →
  // "revisit"). Anything not covered stays "none" (calm — not red, not a nag).
  // Refetches on the `dawo-conviction-committed` window event so the lens flips
  // live after a capture from the row-expand (or anywhere else in the app).
  const loadConvictionStatus = useCallback(async () => {
    if (!rd) return;
    const symbols = heldSymbolsKey ? heldSymbolsKey.split(",") : [];
    if (symbols.length === 0) {
      setConvictionBySymbol({});
      return;
    }
    // Which held symbols are "open questions" (held, no fresh authored view).
    let openSet = new Set<string>();
    try {
      const oq = await getOpenQuestions();
      if (oq?.ok && Array.isArray(oq.open)) {
        openSet = new Set(oq.open.map((p) => (p.symbol || "").toUpperCase()));
      }
    } catch {
      /* graceful — open questions just won't tag rows */
    }
    // Per-symbol authored calls. authored wins; a firing (unresolved) revisit
    // condition surfaces as "revisit". Best-effort + tolerant of failures.
    const next: Record<string, { status: ConvictionStatus; action?: string }> = {};
    await Promise.all(
      symbols.map(async (sym) => {
        try {
          const res = await getExaminedConvictions(sym);
          const latest = res?.ok && Array.isArray(res.convictions) ? res.convictions[0] : null;
          if (latest) {
            // A revisit condition that has resolved with a fired/changed outcome
            // reads as "revisit firing"; an authored-but-unresolved call reads
            // as the user's standing view.
            const fired = latest.resolved_outcome === "condition_fired";
            next[sym] = fired
              ? { status: "revisit", action: latest.stance_action }
              : { status: "authored", action: latest.stance_action };
          } else if (openSet.has(sym)) {
            next[sym] = { status: "open" };
          } else {
            next[sym] = { status: "none" };
          }
        } catch {
          next[sym] = openSet.has(sym) ? { status: "open" } : { status: "none" };
        }
      }),
    );
    setConvictionBySymbol(next);
  }, [rd, heldSymbolsKey]);

  useEffect(() => {
    void loadConvictionStatus();
  }, [loadConvictionStatus]);

  // Live sync — a capture anywhere (row-expand here, the Brief, the Idea Lab)
  // broadcasts `dawo-conviction-committed`; re-derive the lens so the row flips
  // to "Your view: … · authored" without a reload. Also refreshes the ACC strip.
  useEffect(() => {
    if (!rd) return;
    const onCommitted = () => {
      void loadConvictionStatus();
    };
    window.addEventListener("dawo-conviction-committed", onCommitted);
    return () => window.removeEventListener("dawo-conviction-committed", onCommitted);
  }, [rd, loadConvictionStatus]);

  if (loading && !metricsReady) {
    return (
      <LoadingState
        message={isDemoSession ? "Preparing the sample portfolio..." : "Loading portfolio data..."}
        variant="screen"
        showProgress
      />
    );
  }

  const sortIndicator = (key: SortKey) => {
    if (sortKey !== key) return "";
    return sortDir === "desc" ? " ▾" : " ▴";
  };

  // Analytical label helper — regulatory-safe framing.
  //
  // 2026-05-17 — use the analyst VIEW (POSITIVE/NEGATIVE/NEUTRAL → Buy/
  // Sell/Hold) so the holdings badge matches the per-symbol page's
  // hero badge exactly. Previously the helper also looked at
  // `analyst_action` (BUY/SELL/HOLD from user_recommendations /
  // analyst_rankings), which is a portfolio-trade signal — and it was
  // overriding the valuation view when the two disagreed. Example:
  // GOOGL had view=NEUTRAL (fresh LA v1) but action=SELL (stale
  // rankings), so holdings showed "Sell" while per-symbol showed
  // "Hold". Pass empty action so analyticalLabel takes the view path.

  const workspace = buildWorkspaceOrganization({
    holdings,
    totalValue,
    currency: displayCurrency,
    locale,
    xray,
    risk,
    taxLotsBySymbol: taxSplitBySymbol,
  });
  const rawDecisionCandidates = workspace.decisions.candidates;
  const decisionCandidates = applyDecisionPreferences(rawDecisionCandidates, preferences);
  const hiddenDecisionCandidateCount = (() => {
    const availableIds = new Set(rawDecisionCandidates.map((candidate) => candidate.id));
    return preferences.hiddenDecisionCandidateIds.filter((id) => availableIds.has(id)).length;
  })();
  const activeDecisionCandidate = resolveVisibleDecisionCandidate(
    decisionCandidates,
    preferences.activeDecisionCandidateId,
    examinedDecisionCandidateId,
  );

  // ── Empty state for new users with no holdings ────────────────────────
  // `auto` flag distinguishes the silent first-visit preload from the
  // user clicking "Try a sample portfolio". Both end up writing the
  // same rows; both set `dawo_autoload_sample_done` so a user who
  // clears + revisits isn't surprised by a silent re-import.
  async function loadSamplePortfolio(auto: boolean = false) {
    setSampleError(null);
    setLoadingSample(true);
    try {
      // Curated mega-cap sample (~$10K notional each, 7 holdings, cross-sector)
      const csv =
        "symbol,quantity,avg_cost_usd\n" +
        "AAPL,50,200\n" +
        "MSFT,25,400\n" +
        "GOOGL,60,170\n" +
        "NVDA,80,120\n" +
        "AMZN,55,185\n" +
        "TSLA,40,250\n" +
        "JPM,50,200\n";
      const blob = new Blob([csv], { type: "text/csv" });
      const file = new File([blob], "dawo-sample-portfolio.csv", { type: "text/csv" });
      const res = await portfolioImportCsv(file, undefined, "replace");
      if (!res?.ok) {
        throw new Error(res?.error || "Sample import failed");
      }
      try {
        if (userId) {
          localStorage.setItem(`dawo_sample_active_${userId}`, "1");
          localStorage.setItem(`dawo_autoload_sample_done_${userId}`, "1");
        }
      } catch {}
      setSampleActive(true);
      clearApiCache();
      // 2026-05-20 — await the refresh before clearing loadingSample so
      // the button stays in its loading state until holdings actually
      // populate. Previously we dispatched portfolio-imported and exited
      // immediately, which (a) flashed the empty state back if the
      // refresh fetch returned 0 briefly, and (b) handed off to an
      // AppLayout remount that discarded local state mid-flow.
      await refreshHoldings().catch(() => {});
      window.dispatchEvent(new Event("portfolio-imported"));
    } catch (e: any) {
      setSampleError(e?.message || "Couldn't load sample portfolio");
    } finally {
      setLoadingSample(false);
    }
  }

  if (!loading && holdings.length === 0) {
    return (
      <div className="portfolioScreen">
        {demoHandoffNotice}
        {/* 2026-05-17 — defensive WelcomeCard render. If the auto-load
            sample-portfolio effect didn't fire (network error, API
            failure, transient state mismatch) the user still gets the
            unified onboarding checklist above the bare empty state.
            Suppressed in demo sessions per the existing convention. */}
        {!isDemoSession && (
          <WelcomeCard
            hasRealPortfolio={false}
            onOpenReview={() => {
              if (onOpenReview) onOpenReview();
              else window.location.hash = "review";
            }}
            onOpenCsvImport={() => setShowCsvImport(true)}
            onOpenQuickCheck={() => setShowManualCheck(true)}
          />
        )}
        <div className="portfolioEmptyState">
          <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 12V7H5a2 2 0 0 1 0-4h14v4" /><path d="M3 5v14a2 2 0 0 0 2 2h16v-5" /><path d="M18 12a2 2 0 0 0 0 4h4v-4Z" />
          </svg>
          <h2 className="portfolioEmptyTitle">No holdings yet</h2>
          <p className="portfolioEmptyDesc">
            Import your portfolio to see what you actually own, what each price needs, and what any change would cost.
          </p>
          <div className="portfolioEmptyActions">
            <button className="portfolioEmptyBtn portfolioEmptyBtnPrimary" onClick={() => setShowManualCheck((open) => !open)}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-4 4"/></svg>
              {showManualCheck ? "Hide quick check" : "Run quick check"}
            </button>
            <button
              className="portfolioEmptyBtn portfolioEmptyBtnSecondary"
              onClick={() => loadSamplePortfolio(false)}
              disabled={loadingSample}
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><path d="M8 12h8M12 8v8"/></svg>
              {loadingSample ? "Loading sample..." : "Try a sample portfolio"}
            </button>
            <button className="portfolioEmptyBtn portfolioEmptyBtnSecondary" onClick={() => setShowCsvImport(true)}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
              Upload screenshot or CSV
            </button>
            <button className="portfolioEmptyBtn portfolioEmptyBtnSecondary" onClick={() => {
              // The layout's handler runs the pre-connect trust screen and
              // the SnapTrade redirect. The hash was a dead end: nothing
              // ever handled "#connect", so this button did nothing.
              if (onConnectBroker) onConnectBroker(); else window.location.hash = "connect";
            }}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
              Connect Broker
            </button>
          </div>
          <p className="portfolioEmptySampleHint">
            Sample loads 7 mega-caps (AAPL, MSFT, GOOGL, NVDA, AMZN, TSLA, JPM) so you can explore Dawo immediately. You can replace it later from the top bar.
            Got real holdings? Drop screenshots from your brokerage app — we&apos;ll extract positions automatically.
          </p>
          {sampleError && (
            <div className="portfolioEmptyError">{sampleError}</div>
          )}
          {showManualCheck && (
            <div className="portfolioManualCheckInline">
              <ManualConcentrationCheck
                variant="app"
                onUseData={() => setShowCsvImport(true)}
              />
            </div>
          )}
        </div>
        {showCsvImport && (
          <CsvUploadModal
            busy={false}
            onUpload={async (file: File, mode?: string, accountId?: string | null) => {
              const response = await portfolioImportCsv(file, accountId ?? undefined, mode);
              dismissDemoHandoff();
              clearApiCache();
              window.dispatchEvent(new Event("portfolio-imported"));
              // Real (user-driven) import — clears the sample-active flag so
              // the SAMPLE banner stops showing.
              window.dispatchEvent(new Event("portfolio-real-imported"));
              return response;
            }}
            onClose={() => setShowCsvImport(false)}
          />
        )}
      </div>
    );
  }

  const renderHoldingRow = (h: EnrichedHolding) => {
            const price = h.price || h.mkt_price || 0;
            const dayPct = h.day_change_pct;
            const hasDayChange = dayPct != null;
            const dayDollar = price && hasDayChange ? price - price / (1 + (dayPct || 0) / 100) : 0;
            const pnl = h.unrealized_pnl || 0;
            const pnlPct = h.unrealized_pnl_pct || 0;
            const weight = h.current_weight || 0;
            const assetClass = h.asset_class || "";
            const isNonEquity = assetClass && assetClass !== "Equities" && assetClass !== "equity";
            const isEditing = editingSymbol === h.symbol;
            const isBulk = bulkEditMode;

            // ── Bulk edit row ──
            if (isBulk) {
              return (
                <div key={h.symbol} className="htRow htBulkEditRow">
                  <div className="htCellSymbol">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htCellPrice">
                    <span className="htPrice rd-num">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  </div>
                  <div className="htCellQty">
                    <input className="htEditInputInline" type="number"
                      value={bulkEdits[h.symbol]?.qty ?? ""}
                      onChange={e => setBulkEdits(prev => ({ ...prev, [h.symbol]: { ...prev[h.symbol], qty: e.target.value } }))}
                      placeholder="Shares" />
                  </div>
                  <div className="htCellNum">
                    <input className="htEditInputInline" type="number" step="0.01"
                      value={bulkEdits[h.symbol]?.avgCost ?? ""}
                      onChange={e => setBulkEdits(prev => ({ ...prev, [h.symbol]: { ...prev[h.symbol], avgCost: e.target.value } }))}
                      placeholder="Avg cost" />
                  </div>
                  <div className="htCellNum">
                    <span className="htWeight rd-num">{weight.toFixed(1)}%</span>
                  </div>
                  <div className="htCellVerdict" />
                  <div className="htCellActions" />
                </div>
              );
            }

            // ── Single inline edit row ──
            if (isEditing) {
              return (
                <div key={h.symbol} className="htRow htEditFullRow">
                  <div className="htCellSymbol">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htCellPrice">
                    <span className="htPrice rd-num">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  </div>
                  <div className="htCellQty">
                    <input className="htEditInputInline" type="number" value={editQty}
                      onChange={e => setEditQty(e.target.value)} placeholder="Shares"
                      autoFocus />
                  </div>
                  <div className="htCellNum">
                    <input className="htEditInputInline" type="number" step="0.01" value={editCost}
                      onChange={e => setEditCost(e.target.value)} placeholder="Avg cost" />
                  </div>
                  <div className="htCellNum">
                    <span className="htWeight rd-num">{weight.toFixed(1)}%</span>
                  </div>
                  <div className="htCellVerdict" />
                  <div className="htCellActions" onClick={e => e.stopPropagation()}>
                    <div className="htActionBtns" style={{ opacity: 1 }}>
                      <button className="htEditSave" onClick={handleInlineSave}>Save</button>
                      <button className="htEditCancel" onClick={() => setEditingSymbol(null)}>Cancel</button>
                    </div>
                  </div>
                </div>
              );
            }

            // ── Normal row ──
            return (
              <div key={h.symbol}>
              <div className={`htRow${panelHighlighted("holding_row", h.symbol) ? " htRowHighlighted" : ""}`} data-tour="holdings" data-symbol={h.symbol} onClick={() => onHoldingClick(h)}>
                <div className="htCellSymbol">
                  <span className="htSymbol">{h.symbol}</span>
                  <span className="htSector">
                    {h.sector || ""}
                    {isNonEquity && <span className="htAssetClassPill">{assetClass}</span>}
                    {h.forensic_flag && " · \u26A0"}
                  </span>
                </div>

                <div className="htCellPrice">
                  <span className="htPrice rd-num">${price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                  <span className={`htDayChange rd-num ${hasDayChange ? ((dayPct || 0) >= 0 ? "positive" : "negative") : ""}`}>
                    {hasDayChange ? `${(dayPct || 0) >= 0 ? "+" : ""}${(dayPct || 0).toFixed(2)}%` : "\u2014"}
                  </span>
                  {h.avg_cost ? <span className="htAvgCost rd-num">Avg ${h.avg_cost.toFixed(2)}</span> : null}
                </div>

                <div className="htCellQty">
                  <span className="htQtyValue rd-num">{(h.qty || 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}</span>
                </div>

                <div className="htCellNum">
                  <span className="htValue rd-num">${(h.mkt_value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span>
                  {h.avg_cost && h.qty ? <span className="htCostBasis rd-num">Cost ${(h.avg_cost * h.qty).toLocaleString(undefined, { maximumFractionDigits: 0 })}</span> : null}
                </div>

                <div className="htCellNum">
                  {holdingsView === "day" ? (
                    <>
                      <span className={`htPnl rd-num ${dayDollar >= 0 ? "positive" : "negative"}`}>
                        {dayDollar >= 0 ? "+$" : "-$"}{Math.abs(dayDollar * (h.qty || 0)).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                      </span>
                      <span className={`htPnlPct rd-num ${(dayPct || 0) >= 0 ? "positive" : "negative"}`}>
                        {hasDayChange ? `${(dayPct || 0) >= 0 ? "+" : ""}${(dayPct || 0).toFixed(2)}%` : "\u2014"}
                      </span>
                    </>
                  ) : (
                    <>
                      <span className={`htPnl rd-num ${pnl >= 0 ? "positive" : "negative"}`}>
                        {pnl >= 0 ? "+$" : "-$"}{Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                      </span>
                      <span className={`htPnlPct rd-num ${pnlPct >= 0 ? "positive" : "negative"}`}>
                        {pnlPct >= 0 ? "+" : ""}{pnlPct.toFixed(1)}%
                      </span>
                      {isPro && taxSplitBySymbol[h.symbol] && (taxSplitBySymbol[h.symbol].st !== 0 || taxSplitBySymbol[h.symbol].lt !== 0) && (
                        <span className="rd-num" style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 1 }}>
                          {taxSplitBySymbol[h.symbol].st !== 0 && (
                            <span style={{ color: "var(--tone-warn)" }}>ST {taxSplitBySymbol[h.symbol].st >= 0 ? "+" : ""}{Math.round(taxSplitBySymbol[h.symbol].st).toLocaleString()}</span>
                          )}
                          {taxSplitBySymbol[h.symbol].st !== 0 && taxSplitBySymbol[h.symbol].lt !== 0 && " / "}
                          {taxSplitBySymbol[h.symbol].lt !== 0 && (
                            <span style={{ color: "var(--tone-good)" }}>LT {taxSplitBySymbol[h.symbol].lt >= 0 ? "+" : ""}{Math.round(taxSplitBySymbol[h.symbol].lt).toLocaleString()}</span>
                          )}
                        </span>
                      )}
                    </>
                  )}
                </div>

                <div className="htCellNum">
                  <span className="htWeight rd-num">{weight.toFixed(1)}%</span>
                </div>

                <div className="htCellVerdict" />

                {/* Inline actions */}
                <div className="htCellActions" onClick={e => e.stopPropagation()}>
                  {confirmDelete === h.symbol ? (
                    <div className="htConfirmDelete">
                      <span className="htConfirmLabel">Remove?</span>
                      <button className="htConfirmYes" onClick={() => handleInlineDelete(h.symbol)}>Yes</button>
                      <button className="htConfirmNo" onClick={() => setConfirmDelete(null)}>No</button>
                    </div>
                  ) : (
                    <div className="htActionBtns">
                      <button className="htActionBtn" title={`Ask Dawo about ${h.symbol}`} onClick={() => askDawo(`Deep dive on ${h.symbol}. How does it look in my portfolio at ${weight.toFixed(1)}%?`)}>
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
                      </button>
                      <button className="htActionBtn htEditBtn" title="Edit position" onClick={() => handleInlineEdit(h)}>
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>
                      </button>
                      <button className="htActionBtn htRemoveBtn" title="Remove position" onClick={() => setConfirmDelete(h.symbol)}>
                        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>
                      </button>
                    </div>
                  )}
                </div>
              </div>
              {/* Expanded detail row — inline peek at key metrics */}
              {expandedRow === h.symbol && (() => {
                const a = h as any;
                const captureOpen = rd && captureOpenSymbol === h.symbol;
                const hasView = rd && convictionBySymbol[h.symbol]?.status === "authored";
                return (
                <div style={{
                  padding: "10px 16px",
                  background: "var(--card2, var(--card))",
                  borderBottom: "1px solid var(--border)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }} onClick={e => e.stopPropagation()}>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>
                    {a.pe_fwd != null && <MiniMetric label="P/E" value={Number(a.pe_fwd).toFixed(1)} />}
                    {a.fcf_yield != null && <MiniMetric label="FCF Yield" value={`${(Number(a.fcf_yield) * 100).toFixed(1)}%`} />}
                    {a.revenue_growth != null && <MiniMetric label="Growth" value={`${(Number(a.revenue_growth) * 100).toFixed(0)}%`} />}
                    {a.ebitda_margin != null && <MiniMetric label="Margin" value={`${Number(a.ebitda_margin).toFixed(0)}%`} />}
                    {a.beta != null && <MiniMetric label="Beta" value={Number(a.beta).toFixed(2)} />}
                    {a.piotroski_f != null && <MiniMetric label="Piotroski" value={String(a.piotroski_f)} />}
                    <div style={{ marginLeft: "auto", display: "flex", gap: 6 }}>
                      {/* Capture entry — available, not pushed. A deliberate
                          portfolio capture is "considered" → provenance "pull". */}
                      {rd && (
                        <button
                          type="button"
                          onClick={(e) => { e.stopPropagation(); setCaptureOpenSymbol(captureOpen ? null : h.symbol); }}
                          style={{ padding: "3px 10px", borderRadius: 5, fontSize: "0.68rem", fontWeight: 600, border: `1px solid ${captureOpen ? "var(--border)" : "var(--accent)"}`, background: captureOpen ? "transparent" : "var(--accent-bg)", color: captureOpen ? "var(--text-2)" : "var(--accent)", cursor: "pointer", fontFamily: "inherit" }}
                        >{captureOpen ? "Close" : hasView ? "Update your view" : "Make your call →"}</button>
                      )}
                      <button
                        type="button"
                        onClick={(e) => { e.stopPropagation(); onOpenResearch(h.symbol); }}
                        style={{ padding: "3px 10px", borderRadius: 5, fontSize: "0.68rem", fontWeight: 600, border: "1px solid var(--accent)", background: "var(--accent-bg)", color: "var(--accent)", cursor: "pointer", fontFamily: "inherit" }}
                      >Open Board →</button>
                      <button
                        type="button"
                        onClick={(e) => { e.stopPropagation(); askDawo(`Deep dive on ${h.symbol}`); }}
                        style={{ padding: "3px 10px", borderRadius: 5, fontSize: "0.68rem", fontWeight: 500, border: "1px solid var(--border)", background: "transparent", color: "var(--text-2)", cursor: "pointer", fontFamily: "inherit" }}
                      >Ask Dawo</button>
                    </div>
                  </div>
                  {/* Inline "Record your view" — the user authors the call; on save
                      it broadcasts dawo-conviction-committed → the lens flips live. */}
                  {captureOpen && (
                    <ConvictionCapture
                      symbol={h.symbol}
                      triggerProvenance="pull"
                      onSaved={() => setCaptureOpenSymbol(null)}
                    />
                  )}
                </div>
                );
              })()}
              </div>
            );
  };

  const rememberPortfolioDecisionCandidate = (candidate: WorkspaceDecisionCandidate) => {
    selectDecisionCandidate(candidate.id);
    const portfolioScope = candidate.type === "theme_cluster" || candidate.type === "risk_driver" || candidate.type === "whole_mix";
    rememberDecisionWorkspace({
      candidateId: candidate.id,
      candidateType: candidate.type,
      targetKind: candidate.targetKind,
      title: candidate.title,
      question: candidate.insight?.headline ?? candidate.reason,
      symbols: candidate.symbols,
      symbol: portfolioScope ? null : candidate.symbol ?? candidate.symbols[0] ?? null,
      action: portfolioScope ? "reshape" : null,
      currentWeight: candidate.weightPct != null ? candidate.weightPct / 100 : null,
    });
  };
  const exploreDecisionCandidate = (candidate: WorkspaceDecisionCandidate) => {
    setExaminedDecisionCandidateId(candidate.id);
    rememberPortfolioDecisionCandidate(candidate);
    try {
      trackEvent("portfolio_decision_candidate_explored", {
        id: candidate.id,
        type: candidate.type,
        action: candidate.action,
        symbol: candidate.symbol ?? null,
        score: candidate.score,
        mode: isDemoSession ? "demo" : "real",
      });
    } catch { /* ignore analytics failures */ }
  };
  const openDecisionCandidateInPlan = (candidate: WorkspaceDecisionCandidate) => {
    rememberPortfolioDecisionCandidate(candidate);
    try {
      trackEvent("portfolio_active_decision_opened_in_plan", {
        id: candidate.id,
        type: candidate.type,
        symbol: candidate.symbol ?? null,
        mode: isDemoSession ? "demo" : "real",
      });
    } catch { /* ignore analytics failures */ }
    if (typeof window !== "undefined") {
      window.location.hash = "strategy";
    }
  };
  const openDecisionCandidateTaxMap = (candidate: WorkspaceDecisionCandidate) => {
    rememberPortfolioDecisionCandidate(candidate);
    try {
      trackEvent("portfolio_priority_tax_lots_opened", {
        id: candidate.id,
        type: candidate.type,
        mode: isDemoSession ? "demo" : "real",
      });
    } catch { /* ignore analytics failures */ }
    const lotSymbol = candidate.symbol ?? candidate.symbols[0] ?? null;
    const lotHolding = lotSymbol
      ? holdings.find((holding) => holding.symbol.toUpperCase() === lotSymbol.toUpperCase())
      : undefined;
    const currentWeight = lotHolding ? holdingWeightPct(lotHolding, totalValue) / 100 : undefined;
    if (onOpenTaxCostMap) onOpenTaxCostMap(lotSymbol ?? undefined, currentWeight);
    else openDecisionCandidateInPlan(candidate);
  };
  const askDecisionCandidate = (candidate: WorkspaceDecisionCandidate) => {
    askDawo(`Why is this portfolio decision worth reviewing first?\n\nDecision: ${candidate.title}\nReason: ${candidate.reason}\nUse my holdings, research coverage, risk, related exposure, and tax context. Research only, not advice.`);
  };
  const addDecisionCandidateToReview = async (candidate: WorkspaceDecisionCandidate) => {
    rememberPortfolioDecisionCandidate(candidate);
    if (reviewAgendaCandidateIds.has(candidate.id)) {
      if (onOpenReview) onOpenReview();
      else if (typeof window !== "undefined") window.location.hash = "review";
      return;
    }
    setReviewAgendaSavingId(candidate.id);
    try {
      const reviewWorkspace = await getWealthReviewWorkspace();
      if (!reviewWorkspace.relationship || !reviewWorkspace.active_review) {
        setReviewWorkspaceAvailable(false);
        showToast("Set up your next wealth review, then add this priority to it.");
        if (onOpenReview) onOpenReview();
        else if (typeof window !== "undefined") window.location.hash = "review";
        return;
      }
      const alreadyAdded = reviewWorkspace.items.some((item) => item.item_type === "priority" && item.source_ref === candidate.id);
      if (!alreadyAdded) {
        await addWealthReviewItem(reviewWorkspace.active_review.id, {
          item_type: "priority",
          title: candidate.title,
          detail: candidate.reason,
          source_ref: candidate.id,
        });
      }
      setReviewWorkspaceAvailable(true);
      setReviewAgendaCandidateIds((current) => new Set(current).add(candidate.id));
      showToast("Added to your next wealth review");
      trackEvent("wealth_review_priority_added", {
        review_id: reviewWorkspace.active_review.id,
        candidate_id: candidate.id,
        source: "portfolio_priority",
      });
    } catch {
      showToast("Dawo could not add this priority. Open Review and try again.");
    } finally {
      setReviewAgendaSavingId(null);
    }
  };

  return (
    <div className="portfolioScreen" ref={rootRef}>
      {demoHandoffNotice}
      {!holdingsOnly && !isDemoSession && (
        <WelcomeCard
          hasRealPortfolio={hasRealPortfolio}
          onOpenReview={() => {
            if (onOpenReview) onOpenReview();
            else window.location.hash = "review";
          }}
          onOpenCsvImport={() => setShowCsvImport(true)}
          onOpenQuickCheck={() => setShowManualCheck(true)}
        />
      )}

      {!holdingsOnly && !isDemoSession && showManualCheck && (
        <div className="portfolioManualCheckInline">
          <ManualConcentrationCheck
            variant="app"
            onOpenTaxCostMap={holdings.length > 0 ? onOpenTaxCostMap : undefined}
            onUseData={() => setShowCsvImport(true)}
          />
        </div>
      )}

      {/* ══════════════════════════════════════════
          STICKY HEADER: Summary + Section Tabs
          ══════════════════════════════════════════ */}
      <div className="tabStickyHeader portfolioStickyHeader" ref={stickyHeaderRef} data-tour="portfolio">
        <div className="portfolioTabRow">
          {/* The view title now lives inside SectionNav, to its sections' left —
              which is the shape every tab shares. Positions keeps its own,
              because a flat holdings list has no sections to sit beside. */}
          {holdingsOnly && (
            <span className="viewHeaderTitle rd-display">Positions</span>
          )}
          {!holdingsOnly && (
            /* ScrollHint owns the horizontal scroll + fades the right edge so
               Risk / Findings don't hide offscreen on mobile with no affordance
               (mobile review). The nav is a non-scrolling flex child; its mobile
               overflow-x is dropped in CSS to avoid a double-scroll. */
            <ScrollHint className="portfolioSectionTabsScroller" fadeColor="var(--bg)">
              {/* A plain div, not a <nav>: SectionNav renders its own, and two
                  nested navs is both wrong markup and two things for a screen
                  reader to announce. This wrapper exists only to carry the ref
                  the scroll-spy centres against. */}
              <div className="portfolioSectionTabs" ref={sectionTabsRef}>
                <SectionNav
                  title={holdingsOnly ? VIEW_TITLES.positions : VIEW_TITLES.portfolio}
                  active={activeSection}
                  onSelect={(id) => { setActiveSection(id as SectionId); scrollToSection(id as SectionId); }}
                  items={SECTIONS
                    .filter((sec) => sec.id !== "priorities" || showDecisionWorkspace)
                    .map((sec) => ({ key: sec.id, label: sec.label }))}
                />
              </div>
            </ScrollHint>
          )}
          {/* Portfolio value/P&L now lives always-on atop the chat panel (desktop)
              and in the mobile TopNav — see AppLayout headerMetrics (2026-06-16). */}
          {/* Account filter: dropdown fallback for mobile when multi-account.
              Phase Q-demo (2026-05-15) — hidden in demo mode to remove
              the noisy "Primary / DEMO - hash / + Add" picker. */}
          {accounts.length > 1 && !isDemoSession && (
            <select
              className="accountFilter accountFilterMobile"
              value={selectedAccount || ""}
              onChange={e => {
                if (e.target.value === "__add__") {
                  setShowAccountCreate(true);
                } else {
                  setSelectedAccount(e.target.value || null);
                }
              }}
            >
              <option value="">All accounts</option>
              {accounts.map(a => (
                <option key={a} value={a}>{a === "primary" ? "Primary" : (accountNameMap[a] || a)}</option>
              ))}
              {isPro && <option value="__add__">＋ Add Account</option>}
            </select>
          )}
        </div>
      </div>

      {/* ── Account Cards — multi-account only, desktop ──
          Phase Q-demo (2026-05-15) — hidden entirely in demo mode.
          The demo backend creates BOTH a "Primary" placeholder and a
          "DEMO - <hash>" account, so accounts.length is always 2 here.
          The multi-account switcher adds friction to a first-time
          user who's just trying to evaluate the product; in demo the
	          sample 9-stock portfolio IS the only thing that matters. */}
      {accounts.length > 1 && !isDemoSession && (
        <div className="accountCardsDesktop" style={{ padding: "0 0 4px" }}>
          <AccountCards
            accounts={accountSummaries}
            selectedAccount={selectedAccount}
            onSelect={setSelectedAccount}
            onAdd={() => setShowAccountCreate(true)}
            isPro={isPro}
            aggregateValue={metrics?.total_value}
            aggregateHoldings={holdings.length}
          />
        </div>
      )}

      {showDecisionWorkspace && (
        <section
          id="priorities"
          className="portfolioPrioritySection portfolioScrollAnchor"
          ref={prioritiesRef}
          aria-label="Portfolio priorities"
        >
          <RevisitTriggerCenter compact />
          <PortfolioDecisionInbox
            candidates={decisionCandidates}
            activeId={activeDecisionCandidate?.id ?? null}
            pinnedIds={preferences.pinnedDecisionCandidateIds}
            hiddenCount={hiddenDecisionCandidateCount}
            onSelect={exploreDecisionCandidate}
            onPin={(candidate) => pinDecisionCandidate(candidate.id)}
            onUnpin={(candidate) => unpinDecisionCandidate(candidate.id)}
            onHide={(candidate) => {
              if (examinedDecisionCandidateId === candidate.id) setExaminedDecisionCandidateId(null);
              hideDecisionCandidate(candidate.id);
            }}
            onRestore={showAllDecisionCandidates}
            onAsk={askDecisionCandidate}
            detail={activeDecisionCandidate ? (
              <PortfolioActiveDecisionLens
                candidate={activeDecisionCandidate}
                holdings={holdings}
                totalValue={totalValue}
                currency={displayCurrency}
                locale={locale}
                taxSplitBySymbol={taxSplitBySymbol}
                risk={risk}
                rank={decisionCandidates.findIndex((candidate) => candidate.id === activeDecisionCandidate.id) + 1}
                totalPriorities={decisionCandidates.length}
                nextCandidate={decisionCandidates[decisionCandidates.findIndex((candidate) => candidate.id === activeDecisionCandidate.id) + 1] ?? null}
                inReview={reviewAgendaCandidateIds.has(activeDecisionCandidate.id)}
                reviewAvailable={reviewWorkspaceAvailable}
                addingToReview={reviewAgendaSavingId === activeDecisionCandidate.id}
                onAddToReview={() => void addDecisionCandidateToReview(activeDecisionCandidate)}
                onOpenPlan={() => openDecisionCandidateInPlan(activeDecisionCandidate)}
                onOpenTaxCostMap={() => openDecisionCandidateTaxMap(activeDecisionCandidate)}
                onOpenResearch={onOpenResearch}
                onAsk={() => askDecisionCandidate(activeDecisionCandidate)}
              />
            ) : null}
          />
        </section>
      )}

      {/* Data warming banner — below sticky header so it's never overlapped */}
      {!holdingsOnly && dataWarming && (
        <div className="dataWarmingBanner">
          <span className="dataWarmingSpinner" />
          {isDemoSession
            ? "Preparing sample reads, health, and holdings… The portfolio will fill in momentarily."
            : "Setting up your portfolio data… Some metrics may take a moment to appear."}
        </div>
      )}

      {/* All non-holdings sections — hidden when holdingsOnly */}
      {!holdingsOnly && <>

      {/* The ACC strip is gone from this tab (2026-08-26). "Make your first
          call · 0 of 8 holdings" said the same thing as Today's "8 holdings you
          have not recorded a view on", and Today is where that belongs — it is
          the surface that asks whether anything you decided has stopped being
          true. Two places asking for the same first decision is one place too
          many, and this tab opens on the performance chart instead. */}

      <section className="strategySection portfolioOverviewSection portfolioScrollAnchor" ref={overviewRef}>
        <h2 className="strategySectionTitle rd-display">Activity</h2>
        <PerformanceChart
          onUploadCSV={onUploadCSV}
          // 2026-05-19 — keep PerformanceSection's tiles in sync with
          // the chart's window. PerformanceChart fires this each time
          // its `load()` resolves; PortfolioScreen stores the payload
          // in `livePerfData` and threads it to PerformanceSection.
          onPerfDataLoaded={setLivePerfData}
          onWindowChange={setPerformanceWindow}
        />
        {/* 2026-05-19 — Performance metrics + monthly heatmap moved
            inline here (was a separate "Performance" section). The
            sparkline duplication is gone — PerformanceChart owns the
            visualization, PerformanceSection owns the numbers.
            divYield comes from xray.income (was on Snapshot's Key
            Metrics row pre-merge). */}
        {/* Why the line did what it did. A symbol page already explains its own
            chart; the portfolio chart offered a line and nothing else, so the
            most common question anyone has looking at it had no answer on the
            screen. */}
        <WhatMovedYou window={performanceWindow} />

        <PortfolioDailyBriefPreview
          isDemo={isDemoSession}
          holdingsCount={holdings.length}
          onAsk={askDawo}
        />

        <PerformanceSection
          perfData={livePerfData ?? perfData}
          divYield={xray?.income?.div_yield ?? null}
          totalValue={totalValue}
          onAskDawo={askDawo}
        />
      </section>

      <section id="holdings-coverage" ref={coverageRef} className="strategySection portfolioScrollAnchor">
        <h2 className="strategySectionTitle rd-display">Holdings</h2>
        <CoverageTable onOpen={(sym) => onOpenResearch?.(sym)} fallbackHoldings={holdings} isDemo={isDemoSession} />
      </section>

      {/* ══════════════════════════════════════════
          DIAGNOSTIC BLOCK (Exposure / Risk)
          ─────────────────────────────────────────────────────────
          2026-05-19 — Portfolio + Analysis merged. AnalysisTerminal
          renders in `embedded` mode here, contributing the two
          diagnostic sections without its own jump-bar or snapshot.
          Each div carries an id ("exposure", "risk") so this screen's
          active-section tracker can pick
          them up and the jump-bar can scroll to them.
          The old Portfolio Allocation section is gone — its donuts
          live inside AnalysisTerminal's Exposure section, which is
          materially the same view.
          ══════════════════════════════════════════ */}
      <AnalysisTerminal
        embedded
        onOpenResearch={onOpenResearch}
        onDataReady={onAnalysisDataReady}
      />
      {/* Trailing scroll room so the last section tab (Risk) can
          scroll their heading up under the sticky tab bar. */}
      <div aria-hidden style={{ height: "50vh", flexShrink: 0 }} />
      </>}

      {/* ══════════════════════════════════════════
          SECTION 6: HOLDINGS TABLE
          ══════════════════════════════════════════ */}
      <section className="strategySection" ref={holdingsRef} style={holdingsOnly ? undefined : { display: "none" }}>
        <div className="holdingsTableHeader" style={holdingsOnly ? { flexWrap: "wrap", maxWidth: "100%", overflow: "hidden" } : undefined}>
          {!holdingsOnly && <h2 className="strategySectionTitle rd-display">Holdings</h2>}
          <div className="holdingsHeaderRight">
            <div className="portfolioActionBtns">
              <button className="portfolioActionBtn" onClick={() => { setShowAddForm(p => !p); setBulkEditMode(false); }}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
                Add
              </button>
              <button className="portfolioActionBtn" onClick={() => { if (bulkEditMode) { setBulkEditMode(false); setBulkEdits({}); } else enterBulkEdit(); }}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>
                {bulkEditMode ? "Cancel Edit" : "Bulk Edit"}
              </button>
              <button className="portfolioActionBtn" onClick={() => setShowCsvImport(true)}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
                Import CSV
              </button>
              <button className="portfolioActionBtn" onClick={handleExport}>
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
                Export CSV
              </button>
              <button className="portfolioActionBtn" onClick={handleExportMemo} title="Download a portfolio review memo (.md) — holdings, concentration, attention items, scenarios with the figures">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>
                Review memo
              </button>
            </div>
            <div className="holdingsViewToggle">
              <button
                className={`holdingsViewBtn ${holdingsView === "all" ? "holdingsViewBtnActive" : ""}`}
                onClick={() => { setHoldingsView("all"); setSortKey("weight"); }}
              >All</button>
              <button
                className={`holdingsViewBtn ${holdingsView === "day" ? "holdingsViewBtnActive" : ""}`}
                onClick={() => { setHoldingsView("day"); setSortKey("dayChange"); setSortDir("desc"); }}
              >Day</button>
            </div>
            <input
              type="text"
              className="holdingsSearch"
              placeholder="Filter by symbol or sector..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>
        </div>

        {/* Inline add position form */}
        {showAddForm && (
          <div className="addPositionRow">
            <input className="addPositionInput" placeholder="Symbol" value={addSymbol} onChange={e => setAddSymbol(e.target.value.toUpperCase())} style={{ width: 80 }} />
            <input className="addPositionInput" placeholder="Shares" type="number" value={addQty} onChange={e => setAddQty(e.target.value)} />
            <input className="addPositionInput" placeholder="Avg cost" type="number" step="0.01" value={addCost} onChange={e => setAddCost(e.target.value)} />
            <button className="addPositionBtn" disabled={!addSymbol || !addQty || addingSaving} onClick={handleAddPosition}>
              {addingSaving ? "..." : "Add"}
            </button>
            <button className="hdCancelBtn" onClick={() => setShowAddForm(false)} style={{ padding: "6px 10px", fontSize: "0.75rem" }}>Cancel</button>
          </div>
        )}

        {/* Bulk edit toolbar */}
        {bulkEditMode && (
          <div className="bulkEditToolbar">
            <span>Editing {Object.keys(bulkEdits).length} positions</span>
            <button className="addPositionBtn" disabled={bulkSaving} onClick={handleBulkSave}>
              {bulkSaving ? "Saving..." : "Save All"}
            </button>
            <button className="hdCancelBtn" onClick={() => { setBulkEditMode(false); setBulkEdits({}); }} style={{ padding: "6px 10px", fontSize: "0.75rem" }}>
              Cancel
            </button>
          </div>
        )}

        {/* Desktop table */}
        <div className="htGrid">
          <div className="htHeaderRow">
            <button className="htHeaderCell htCellSymbol" onClick={() => handleSort("symbol")}>
              Symbol{sortIndicator("symbol")}
            </button>
            <button className="htHeaderCell htCellPrice" onClick={() => handleSort("dayChange")}>
              Price{sortIndicator("dayChange")}
            </button>
            <button className="htHeaderCell htCellQty" onClick={() => handleSort("qty")}>
              Qty{sortIndicator("qty")}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort("value")}>
              {bulkEditMode || editingSymbol ? "Shares" : "Value"}{!bulkEditMode && !editingSymbol ? sortIndicator("value") : ""}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort(holdingsView === "day" ? "dayChange" : "pnl")}>
              {bulkEditMode || editingSymbol ? "Avg Cost" : holdingsView === "day" ? "Day P&L" : "P&L"}{!bulkEditMode && !editingSymbol ? sortIndicator(holdingsView === "day" ? "dayChange" : "pnl") : ""}
            </button>
            <button className="htHeaderCell htCellNum" onClick={() => handleSort("weight")}>
              Weight{sortIndicator("weight")}
            </button>
            <div className="htHeaderCell htCellVerdict" />
            <div className="htHeaderCell htCellActions"></div>
          </div>

          {/* Grouped holdings by account in aggregate view */}
          {!selectedAccount && accounts.length > 1 ? (() => {
            const grouped = new Map<string, typeof sorted>();
            for (const h of sorted) {
              const acct = (h as any).account_id || "primary";
              if (!grouped.has(acct)) grouped.set(acct, []);
              grouped.get(acct)!.push(h);
            }
            const TAX_FREE_SET = new Set(["roth_ira", "hsa", "529", "isa", "lisa", "tax_free_intl"]);
            const TAX_DEFERRED_SET = new Set(["traditional_ira", "401k", "403b", "sipp", "tax_deferred_intl"]);
            const TYPE_LABEL: Record<string, string> = {
              taxable: "Taxable", traditional_ira: "Trad. IRA", roth_ira: "Roth IRA",
              "401k": "401(k)", "403b": "403(b)", hsa: "HSA", "529": "529",
              isa: "ISA", sipp: "SIPP", lisa: "Lifetime ISA", gia: "GIA", pea: "PEA",
              trust: "Trust", joint: "Joint", custodial: "Custodial",
              tax_deferred_intl: "Tax-Deferred", tax_free_intl: "Tax-Free", other: "Other",
            };
            return Array.from(grouped.entries()).map(([acct, items]) => {
              const acctType = accountTypeMap[acct] || "taxable";
              const acctName = acct === "primary" ? "Primary" : (accountNameMap[acct] || acct);
              const badgeColor = TAX_FREE_SET.has(acctType) ? "#22c55e" : TAX_DEFERRED_SET.has(acctType) ? "#eab308" : "var(--muted)";
              const acctTotal = items.reduce((s, h) => s + (h.mkt_value || 0), 0);
              return (
                <div key={acct}>
                  <div style={{
                    display: "flex", alignItems: "center", gap: 8,
                    padding: "8px 12px 4px", marginTop: 8,
                    borderBottom: "1px solid var(--border-soft, #333)",
                  }}>
                    <span style={{ fontWeight: 600, fontSize: "0.82rem", color: "var(--text)" }}>{acctName}</span>
                    <span style={{
                      fontSize: "0.68rem", fontWeight: 500, padding: "1px 8px",
                      borderRadius: 10, border: `1px solid ${badgeColor}33`,
                      background: `${badgeColor}11`, color: badgeColor,
                    }}>
                      {TYPE_LABEL[acctType] || acctType}
                    </span>
                    <span className="rd-num" style={{ marginLeft: "auto", fontSize: "0.8rem", fontWeight: 600, color: "var(--text)" }}>
                      ${acctTotal.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                    </span>
                  </div>
                  {items.map(renderHoldingRow)}
                </div>
              );
            });
          })() : sorted.map(renderHoldingRow)}
        </div>

        {/* Mobile card layout */}
        <div className="htMobileList">
          {sorted.map((h) => {
            const price = h.price || h.mkt_price || 0;
            const dayPct = h.day_change_pct;
            const hasDayChange = dayPct != null;
            const pnl = h.unrealized_pnl || 0;

            return (
              <div key={h.symbol} className="htMobileCard" onClick={() => onHoldingClick(h)}>
                <div className="htMobileTop">
                  <div className="htMobileLeft">
                    <span className="htSymbol">{h.symbol}</span>
                    <span className="htSector">{h.sector || ""}</span>
                  </div>
                  <div className="htMobileRight">
                    <span className="htPrice rd-num">${price.toFixed(2)}</span>
                    <span className={`htDayChange rd-num ${hasDayChange ? ((dayPct || 0) >= 0 ? "positive" : "negative") : ""}`}>
                      {hasDayChange ? `${(dayPct || 0) >= 0 ? "+" : ""}${(dayPct || 0).toFixed(2)}%` : "\u2014"}
                    </span>
                  </div>
                </div>
                <div className="htMobileBottom">
                  <span className="htShares rd-num">${(h.mkt_value || 0).toLocaleString(undefined, { maximumFractionDigits: 0 })} \u00B7 {(h.qty || 0).toFixed(1)} shares</span>
                  {h.avg_cost ? <span className="htAvgCost rd-num">Avg ${h.avg_cost.toFixed(2)}</span> : null}
                  <span className={`htPnl rd-num ${pnl >= 0 ? "positive" : "negative"}`}>
                    {pnl >= 0 ? "+$" : "-$"}{Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })}
                  </span>
                  {rd && convictionBySymbol[h.symbol] && (
                    <ConvictionLens
                      status={convictionBySymbol[h.symbol].status}
                      action={convictionBySymbol[h.symbol].action}
                      compact
                    />
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* CSV Import Modal */}
      {showCsvImport && (
        <CsvUploadModal
          busy={false}
          onUpload={async (file: File, mode?: string, accountId?: string | null) => {
            const response = await portfolioImportCsv(file, accountId ?? undefined, mode);
            dismissDemoHandoff();
            window.dispatchEvent(new Event("portfolio-imported"));
            window.dispatchEvent(new Event("portfolio-real-imported"));
            await refreshHoldings();
            return response;
          }}
          onClose={() => setShowCsvImport(false)}
          planTier={planTier || undefined}
          accounts={accounts}
        />
      )}

      {/* Account creation modal */}
      {showAccountCreate && (
        <AccountCreateModal
          onCreated={(newId) => {
            setShowAccountCreate(false);
            setAccounts(prev => [...prev, newId]);
            setSelectedAccount(newId);
            showToast("Account created");
          }}
          onClose={() => setShowAccountCreate(false)}
        />
      )}

      {/* Toast notification */}
      {toastMsg && <div className="portfolioToast">{toastMsg}</div>}
    </div>
  );
}

function MiniMetric({ label, value }: { label: string; value: string }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 1 }}>
      <span className="rd-sechead" style={{ fontSize: "0.54rem", fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>{label}</span>
      <span className="rd-num" style={{ fontSize: "0.76rem", fontWeight: 600, fontVariantNumeric: "tabular-nums", color: "var(--text)" }}>{value}</span>
    </div>
  );
}

function PortfolioDecisionInbox({
  candidates,
  activeId,
  pinnedIds = [],
  hiddenCount = 0,
  onSelect,
  onPin,
  onUnpin,
  onHide,
  onRestore,
  onAsk,
  detail,
}: {
  candidates: WorkspaceDecisionCandidate[];
  activeId: string | null;
  pinnedIds?: string[];
  hiddenCount?: number;
  onSelect: (candidate: WorkspaceDecisionCandidate) => void;
  onPin: (candidate: WorkspaceDecisionCandidate) => void;
  onUnpin: (candidate: WorkspaceDecisionCandidate) => void;
  onHide: (candidate: WorkspaceDecisionCandidate) => void;
  onRestore: () => void;
  onAsk: (candidate: WorkspaceDecisionCandidate) => void;
  detail?: ReactNode;
}) {
  const carouselRef = useRef<HTMLDivElement>(null);
  const priorityCandidateOrder = candidates.slice(0, 3).map((candidate) => candidate.id).join("|");
  useEffect(() => {
    const carousel = carouselRef.current;
    if (!carousel || !activeId || typeof window === "undefined" || !window.matchMedia("(max-width: 900px)").matches) return;
    const activeCard = Array.from(carousel.querySelectorAll<HTMLElement>("[data-candidate-id]"))
      .find((card) => card.dataset.candidateId === activeId);
    if (!activeCard) return;
    carousel.scrollTo({
      left: activeCard.offsetLeft - carousel.offsetLeft,
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
  }, [activeId, priorityCandidateOrder]);
  if (candidates.length === 0 && hiddenCount === 0) return null;
  const pinned = new Set(pinnedIds);
  const lead = candidates[0];
  const priorityCandidates = candidates.slice(0, 3);
  const reviewCandidates = candidates.slice(3);
  const scrollCarousel = (direction: -1 | 1) => {
    carouselRef.current?.scrollBy({
      left: direction * Math.max(280, carouselRef.current.clientWidth * 0.8),
      behavior: "smooth",
    });
  };
  return (
    <section className="portfolioDecisionInbox" aria-label="Portfolio decisions worth reviewing">
      <div className="portfolioDecisionInboxHeader">
        <div className="portfolioDecisionInboxCopy">
          <h2 className="portfolioDecisionInboxTitle rd-display">
            The insights most likely to change a decision
          </h2>
          <p className="portfolioDecisionInboxText">
            {lead ? "Ranked by capital affected, decision leverage, and the evidence available now." : "Restore hidden insights to rebuild the priority set."}
          </p>
        </div>
        {hiddenCount > 0 && (
          <button type="button" className="portfolioDecisionInboxGhost" onClick={onRestore}>
            Restore {hiddenCount}
          </button>
        )}
      </div>

      {candidates.length === 0 ? (
        <div className="portfolioDecisionInboxEmpty">
          All current suggestions are set aside. Restore them when you want Dawo to rebuild the starting queue.
        </div>
      ) : (
        <>
          <div className="portfolioDecisionGroupLabel">
            <strong>Top insights</strong>
            <span>{priorityCandidates.length} ranked</span>
            {priorityCandidates.length > 1 && (
              <div className="portfolioDecisionCarouselControls" aria-label="Browse top insights">
                <button type="button" onClick={() => scrollCarousel(-1)} title="Previous insight" aria-label="Previous insight">←</button>
                <button type="button" onClick={() => scrollCarousel(1)} title="Next insight" aria-label="Next insight">→</button>
              </div>
            )}
          </div>
          <div ref={carouselRef} className="portfolioDecisionInboxGrid" role="list" aria-label="Top portfolio insights">
            {priorityCandidates.map((candidate, index) => {
              const active = activeId === candidate.id;
              const isPinned = pinned.has(candidate.id);
              return (
                <article
                  key={candidate.id}
                  role="listitem"
                  data-candidate-id={candidate.id}
                  className={`portfolioDecisionCard${active ? " portfolioDecisionCardActive" : ""}`}
                >
                  <div className="portfolioDecisionCardTop">
                    <div>
                      <div className="portfolioDecisionCardKicker">
                        {index === 0 ? "Recommended first" : `Priority ${index + 1}`}
                      </div>
                      <h3 className="portfolioDecisionCardTitle">{candidate.title}</h3>
                    </div>
                    {active && <span className="portfolioDecisionCardBadge">Selected</span>}
                    {isPinned && <span className="portfolioDecisionCardBadge">Kept first</span>}
                  </div>
                  <p className="portfolioDecisionCardReason">
                    {candidate.reason}
                  </p>
                  <div className="portfolioDecisionEvidence">
                    {candidate.evidence.slice(0, 2).map((item) => (
                      <span
                        key={`${candidate.id}-${item.label}`}
                        className={`portfolioDecisionEvidenceChip portfolioDecisionEvidenceChip-${item.tone}`}
                        title={item.detail}
                      >
                        {item.label}: <b>{item.value}</b>
                      </span>
                    ))}
                  </div>
                  <div className="portfolioDecisionCardActions">
                    <button
                      type="button"
                      className="portfolioDecisionActionPrimary"
                      aria-pressed={active}
                      onClick={() => onSelect(candidate)}
                    >
                      {active ? "Selected" : "Examine"}
                    </button>
                    <details className="portfolioDecisionMore">
                      <summary>More</summary>
                      <div className="portfolioDecisionMoreMenu">
                        <button type="button" onClick={() => onAsk(candidate)}>Ask why</button>
                        <button type="button" onClick={() => isPinned ? onUnpin(candidate) : onPin(candidate)}>
                          {isPinned ? "Let Dawo choose" : "Keep first"}
                        </button>
                        <button type="button" onClick={() => onHide(candidate)}>Not now</button>
                      </div>
                    </details>
                  </div>
                </article>
              );
            })}
          </div>
          {detail}
          {reviewCandidates.length > 0 && (
            <details className="portfolioReviewQueue">
              <summary>
                <span>More portfolio context</span>
                <b>{reviewCandidates.length}</b>
                <small>Useful context, not an immediate decision</small>
              </summary>
              <div className="portfolioReviewQueueList" role="list" aria-label="More portfolio context">
                {reviewCandidates.map((candidate) => (
                  <div key={candidate.id} className="portfolioReviewQueueRow" role="listitem">
                    <div>
                      <strong>{candidate.title}</strong>
                      <span>{candidate.insight?.headline ?? candidate.reason}</span>
                    </div>
                    <button type="button" onClick={() => onSelect(candidate)}>{candidate.actionLabel}</button>
                  </div>
                ))}
              </div>
            </details>
          )}
        </>
      )}
    </section>
  );
}

function portfolioActiveDecisionCopy(candidate: WorkspaceDecisionCandidate): {
  title: string;
  body: string;
  planLabel: string;
} {
  const symbol = candidate.symbol ?? candidate.symbols[0] ?? "this holding";
  if (candidate.insight) {
    return {
      title: candidate.insight.headline,
      body: candidate.insight.whyItMatters,
      planLabel: candidate.type === "theme_cluster" ? "Work the cluster" : candidate.type === "whole_mix" ? "Shape the mix" : "Test the decision",
    };
  }
  if (candidate.type === "single_name") {
    return {
      title: `${symbol} is the portfolio decision in focus.`,
      body: "Treat the rest of this page as evidence for one question: how much of this company should still be owned on purpose?",
      planLabel: "Work this decision",
    };
  }
  if (candidate.type === "research_gap") {
    return {
      title: `${symbol} needs a current view before the portfolio decision is trusted.`,
      body: "The position is already material enough that the read should come before a saved target, route, or watch rule.",
      planLabel: "Work this decision",
    };
  }
  if (candidate.type === "theme_cluster") {
    return {
      title: "This decision may be about related exposure, not one ticker.",
      body: "Read the grouped names together, then decide whether to reduce the cluster, rotate within it, or keep it as intentional exposure.",
      planLabel: "Work the cluster",
    };
  }
  if (candidate.type === "risk_driver") {
    return {
      title: "The risk behavior is the active decision.",
      body: "Use the portfolio facts below to decide whether the current risk profile is intentional, then price a route only if it should change.",
      planLabel: "Work the risk",
    };
  }
  return {
    title: "The whole portfolio mix is the active decision.",
    body: "Use the health and exposure sections as inputs to the target mix, then test the mix and historical behavior in Review.",
    planLabel: "Shape the mix",
  };
}

type PortfolioCorrelationPair = {
  first: string;
  second: string;
  correlation: number;
};

function portfolioCorrelationPairs(symbols: string[], matrix: any): PortfolioCorrelationPair[] {
  if (!matrix || symbols.length < 2) return [];
  const pairs: PortfolioCorrelationPair[] = [];
  for (let firstIndex = 0; firstIndex < symbols.length; firstIndex += 1) {
    for (let secondIndex = firstIndex + 1; secondIndex < symbols.length; secondIndex += 1) {
      const first = symbols[firstIndex];
      const second = symbols[secondIndex];
      const rowKey = Object.keys(matrix).find((key) => key.toUpperCase() === first);
      const row = rowKey ? matrix[rowKey] : null;
      const valueKey = row && typeof row === "object"
        ? Object.keys(row).find((key) => key.toUpperCase() === second)
        : null;
      const value = valueKey ? Number(row[valueKey]) : Number.NaN;
      if (Number.isFinite(value)) pairs.push({ first, second, correlation: value });
    }
  }
  return pairs.sort((a, b) => b.correlation - a.correlation);
}

function correlationRead(value: number): string {
  if (value >= 0.8) return "Strongly related";
  if (value >= 0.6) return "Meaningfully related";
  if (value >= 0.3) return "Some shared movement";
  return "Limited shared movement";
}

function PortfolioActiveDecisionLens({
  candidate,
  holdings,
  totalValue,
  currency,
  locale,
  taxSplitBySymbol,
  risk,
  rank,
  totalPriorities,
  nextCandidate,
  inReview,
  reviewAvailable,
  addingToReview,
  onAddToReview,
  onOpenPlan,
  onOpenTaxCostMap,
  onOpenResearch,
  onAsk,
}: {
  candidate: WorkspaceDecisionCandidate;
  holdings: EnrichedHolding[];
  totalValue: number;
  currency: string;
  locale: string;
  taxSplitBySymbol?: Record<string, { st: number; lt: number; count?: number }>;
  risk?: any;
  rank: number;
  totalPriorities: number;
  nextCandidate: WorkspaceDecisionCandidate | null;
  inReview: boolean;
  reviewAvailable: boolean | null;
  addingToReview: boolean;
  onAddToReview: () => void;
  onOpenPlan: () => void;
  onOpenTaxCostMap?: () => void;
  onOpenResearch: (symbol: string, context?: ResearchContext) => void;
  onAsk: () => void;
}) {
  const copy = portfolioActiveDecisionCopy(candidate);
  const wholePortfolioScope = candidate.type === "whole_mix";
  const symbols = candidate.symbols.map((symbol) => symbol.toUpperCase()).filter(Boolean).slice(0, 6);
  const scopedSymbols = wholePortfolioScope
    ? holdings.map((holding) => holding.symbol?.toUpperCase()).filter((symbol): symbol is string => Boolean(symbol))
    : symbols;
  const bySymbol = new Map(holdings.map((holding) => [(holding.symbol || "").toUpperCase(), holding]));
  const selectedHoldings = symbols
    .map((symbol) => bySymbol.get(symbol))
    .filter((holding): holding is EnrichedHolding => Boolean(holding));
  const combinedValue = selectedHoldings.reduce((sum, holding) => sum + Number(holding.mkt_value || 0), 0);
  const combinedWeight = selectedHoldings.reduce((sum, holding) => sum + holdingWeightPct(holding, totalValue), 0);
  const routeVisible = scopedSymbols.filter((symbol) => {
    const split = taxSplitBySymbol?.[symbol];
    return split && (split.st !== 0 || split.lt !== 0);
  });
  const primarySymbol = candidate.symbol ?? symbols[0] ?? null;
  const weightValue = combinedWeight > 0
    ? pct(combinedWeight, 1)
    : candidate.weightPct != null
      ? pct(candidate.weightPct, 1)
      : "—";
  const valueLabel = wholePortfolioScope && totalValue > 0
    ? fmtCurrencyCompact(totalValue, currency, locale)
    : combinedValue > 0
    ? fmtCurrencyCompact(combinedValue, currency, locale)
    : selectedHoldings.length === 0 && candidate.weightPct != null && totalValue > 0
      ? fmtCurrencyCompact((candidate.weightPct / 100) * totalValue, currency, locale)
      : "—";
  const routeValue = scopedSymbols.length === 0
    ? "—"
    : routeVisible.length > 0
      ? `${routeVisible.length}/${scopedSymbols.length} visible`
      : "Check lots";
  const correlationPairs = portfolioCorrelationPairs(symbols, risk?.correlation_matrix);
  const averageCorrelation = correlationPairs.length > 0
    ? correlationPairs.reduce((sum, pair) => sum + pair.correlation, 0) / correlationPairs.length
    : null;
  const nextValue = nextCandidate?.dollarValue != null
    ? fmtCurrencyCompact(nextCandidate.dollarValue, currency, locale)
    : nextCandidate?.weightPct != null && totalValue > 0
      ? fmtCurrencyCompact((nextCandidate.weightPct / 100) * totalValue, currency, locale)
      : null;
  const rankingScope = wholePortfolioScope
    ? `the full ${valueLabel} portfolio`
    : `${valueLabel} across ${symbols.length || 1} ${symbols.length === 1 ? "holding" : "holdings"}`;
  const rankingSummary = rank === 1
    ? `${rankingScope} makes this the highest-leverage portfolio insight right now.${nextCandidate ? ` The next priority is ${nextCandidate.title}${nextValue ? ` at ${nextValue}` : ""}.` : ""}`
    : `This is priority ${rank} because it affects ${rankingScope}.${nextCandidate ? ` The next ranked insight is ${nextCandidate.title}${nextValue ? ` at ${nextValue}` : ""}.` : ""}`;

  const openSymbol = (symbol: string) => {
    onOpenResearch(symbol, {
      source: "holding",
      channel: "portfolio_active_decision_lens",
      channel_reason: candidate.reason,
      portfolio_tags: ["active-decision", candidate.type],
      why_now: `${candidate.title}: ${candidate.reason}`,
      weight_pct: holdingWeightPct(bySymbol.get(symbol), totalValue),
      mkt_value: bySymbol.get(symbol)?.mkt_value ?? undefined,
      decision: {
        candidate_id: candidate.id,
        title: candidate.title,
        question: candidate.insight?.headline ?? candidate.reason,
        symbols,
        current_weight: wholePortfolioScope
          ? 1
          : combinedWeight > 0
          ? combinedWeight / 100
          : candidate.weightPct != null
            ? candidate.weightPct / 100
            : null,
        target_weight: null,
        stage: "lab",
      },
    });
  };

  return (
    <section id="portfolio-priority-workspace" className="portfolioActiveDecisionLens" aria-label="Selected portfolio insight">
      <div className="portfolioActiveDecisionMain">
        <div className="portfolioActiveDecisionKicker">Priority {rank} of {totalPriorities}</div>
        <h2 className="portfolioActiveDecisionTitle rd-display">{copy.title}</h2>
        <p className="portfolioActiveDecisionBody">{copy.body}</p>
        <div className="portfolioActiveDecisionSummary" aria-label="Selected insight impact">
          <div>
            <span>{candidate.type === "whole_mix" ? "Frame" : "Portfolio weight"}</span>
            <strong className="rd-num">{candidate.type === "whole_mix" ? "Whole mix" : weightValue}</strong>
          </div>
          <div>
            <span>Capital affected</span>
            <strong className="rd-num">{valueLabel}</strong>
          </div>
          <div>
            <span>Route data</span>
            <strong className="rd-num">{routeValue}</strong>
          </div>
        </div>

        <div className="portfolioPriorityEvidenceStack">
          <details className="portfolioPriorityEvidenceSection">
            <summary>
              <span>What is inside this insight</span>
              <strong>{wholePortfolioScope ? holdings.length : symbols.length || 1} {wholePortfolioScope ? "holdings" : symbols.length === 1 ? "name" : "names"}</strong>
            </summary>
            <div className="portfolioPriorityEvidenceBody">
              <p>{candidate.reason}</p>
              {wholePortfolioScope && selectedHoldings.length > 0 && (
                <p className="portfolioPriorityEvidenceNote">Largest contributors shown below; the decision scope is the full portfolio.</p>
              )}
              <div className="portfolioPriorityHoldingList">
                {selectedHoldings.map((holding) => {
                  const symbol = holding.symbol.toUpperCase();
                  return (
                    <button key={symbol} type="button" onClick={() => openSymbol(symbol)}>
                      <strong>{symbol}</strong>
                      <span>{pct(holdingWeightPct(holding, totalValue), 1)} of portfolio</span>
                      <b className="rd-num">{fmtCurrencyCompact(Number(holding.mkt_value || 0), currency, locale)}</b>
                    </button>
                  );
                })}
              </div>
            </div>
          </details>

          {!wholePortfolioScope && (
            <details className="portfolioPriorityEvidenceSection">
              <summary>
                <span>How the names relate</span>
                <strong>{averageCorrelation != null ? `${averageCorrelation.toFixed(2)} average` : candidate.type === "theme_cluster" ? "Shared exposure" : "Portfolio context"}</strong>
              </summary>
              <div className="portfolioPriorityEvidenceBody">
                {correlationPairs.length > 0 ? (
                  <>
                    <div className="portfolioPriorityCorrelationList">
                      {correlationPairs.slice(0, 6).map((pair) => (
                        <div key={`${pair.first}-${pair.second}`}>
                          <strong>{pair.first} + {pair.second}</strong>
                          <span>{correlationRead(pair.correlation)}</span>
                          <b className="rd-num">{pair.correlation.toFixed(2)}</b>
                        </div>
                      ))}
                    </div>
                    <p>
                      Daily-return correlation uses {risk?.days_used ? `${risk.days_used} trading days` : "the available overlapping price history"}. Theme exposure identifies the shared source of portfolio concentration; correlation adds how the names have moved together.
                    </p>
                  </>
                ) : (
                  <p>
                    {candidate.type === "theme_cluster"
                      ? "The shared theme exposure is available now. Daily-return relationships will appear here when enough overlapping price history is available."
                      : "This priority is based on portfolio impact and evidence state rather than a multi-name relationship."}
                  </p>
                )}
              </div>
            </details>
          )}

          <details className="portfolioPriorityEvidenceSection">
            <summary>
              <span>Why Dawo prioritised it</span>
              <strong>Priority {rank}</strong>
            </summary>
            <div className="portfolioPriorityEvidenceBody">
              <p>{rankingSummary}</p>
              <div className="portfolioActiveDecisionEvidence">
                {candidate.evidence.map((item) => (
                  <span
                    key={`${candidate.id}-lens-${item.label}`}
                    className={`portfolioDecisionEvidenceChip portfolioDecisionEvidenceChip-${item.tone}`}
                    title={item.detail}
                  >
                    {item.label}: <b>{item.value}</b>
                  </span>
                ))}
              </div>
            </div>
          </details>
        </div>

      </div>

      <aside className="portfolioActiveDecisionActions" aria-label={`Next steps for ${candidate.title}`}>
        <div className="portfolioPriorityActionHeader">
          <span>Next steps</span>
          <strong>Choose what happens next</strong>
        </div>
        <button type="button" className="portfolioActiveDecisionPrimary" disabled={addingToReview} onClick={onAddToReview}>
          <span>{addingToReview ? "Adding…" : inReview ? "In next review" : reviewAvailable === false ? "Set up review" : "Add to next review"}</span>
          <small>{inReview ? "This priority is attached to the agenda" : reviewAvailable === false ? "Create the review brief that will hold this priority" : "Carry the insight and evidence into the conversation"}</small>
        </button>
        <div className="portfolioDecisionActionLinks" aria-label="Examine this insight">
          <button type="button" onClick={onOpenPlan}>{copy.planLabel}</button>
          <button type="button" onClick={onOpenTaxCostMap ?? onOpenPlan}>
            {primarySymbol ? `Check ${primarySymbol} lots` : "Check lots"}
          </button>
          {primarySymbol && (
            <button type="button" onClick={() => openSymbol(primarySymbol)}>
              {symbols.length > 1 ? `Examine ${symbols.length} reads` : `Open ${primarySymbol} read`}
            </button>
          )}
          <button type="button" onClick={onAsk}>Ask Dawo</button>
        </div>
        {symbols.length > 1 && (
          <div className="portfolioActiveDecisionNames" aria-label="Open a company read from this insight">
            {symbols.slice(0, 6).map((symbol) => (
              <button key={symbol} type="button" onClick={() => openSymbol(symbol)}>
                {symbol}
              </button>
            ))}
          </div>
        )}
      </aside>
    </section>
  );
}

// ── ConvictionLens — the per-holding STATUS chip (ACC / wedge, Batch 1) ────
// REPORTS whether the user has authored a view on this name. It is a calm
// status read, NOT a prompt — it never says "make a call!" on every row.
//   authored → "Your view: {Hold/Add/Trim/Exit} · authored" (tone-good dot)
//   revisit  → "Revisit firing"                              (tone-warn dot)
//   open     → "Open question"                               (tone-info dot)
//   none     → "No view yet"                                 (muted — not red)
// One compact line, designed to sit beside Dawo's verdict without crowding.
const STANCE_LABEL: Record<string, string> = { hold: "Hold", add: "Add", trim: "Trim", exit: "Exit" };
function ConvictionLens({
  status,
  action,
  compact,
}: {
  status: "authored" | "revisit" | "open" | "none";
  action?: string;
  /** Tighter type on the mobile card / dense rows. */
  compact?: boolean;
}) {
  let dot = "var(--muted)";
  let color = "var(--muted)";
  let label = "No view yet";
  if (status === "authored") {
    dot = "var(--tone-good)";
    color = "var(--text-2)";
    label = `Your view: ${(action && STANCE_LABEL[action]) || "recorded"} · authored`;
  } else if (status === "revisit") {
    dot = "var(--tone-warn)";
    color = "var(--tone-warn)";
    label = "Revisit firing";
  } else if (status === "open") {
    dot = "var(--tone-info)";
    color = "var(--text-2)";
    label = "Open question";
  }
  return (
    <span
      className="htConvictionLens"
      title="Your conviction status — you author the view, Dawo keeps the record"
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 5,
        fontSize: compact ? "0.62rem" : "0.66rem",
        fontWeight: 500,
        color,
        lineHeight: 1.2,
        whiteSpace: "nowrap",
        maxWidth: "100%",
        overflow: "hidden",
        textOverflow: "ellipsis",
      }}
    >
      <span
        aria-hidden
        style={{ flexShrink: 0, width: 5, height: 5, borderRadius: "50%", background: dot }}
      />
      {label}
    </span>
  );
}
