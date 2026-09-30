"use client";

import { useState, useCallback, useEffect, useRef } from "react";
import { useChat } from "@/providers/ChatProvider";
import { fetchMorningBrief } from "@/lib/client";
import type { MorningBrief } from "@/lib/types";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { TopNav } from "./TopNav";
import { AppRail } from "./AppRail";
import { CopilotPanel } from "@/components/chat/CopilotPanel";
import { PlanScreen } from "@/components/screens/PlanScreen";
import { OpportunitiesScreen, type OppView } from "@/components/screens/OpportunitiesScreen";
import { UpdatesScreen } from "@/components/screens/UpdatesScreen";
import { PortfolioScreen } from "@/components/screens/PortfolioScreen";
// 2026-06-14 — UpdatesScreen re-mounted as the de-gamified "Today" surface.
import { SlideOver } from "@/components/shared/SlideOver";
import { SymbolDetailScreen, type SymbolSelection } from "@/components/symbol/SymbolDetailScreen";
import type { ViewId } from "@/components/views/ViewSelector";
import { ViewHeader } from "@/components/views/ViewHeader";
import { VIEW_TITLES, viewTitle } from "@/components/views/viewTitles";
import { useRedesign } from "@/lib/useRedesign";
import { useEntrySource } from "@/lib/useEntrySource";
import { MacroResearchPanel } from "@/components/research/MacroResearchPanel";
// 2026-06-27 — Macro Desk Track B: the dedicated "Macro View → Deploy" surface.
// useRedesign()-gated (mount + nav both guarded by `rd`) so flag-off is identical.
import { DeployScreen } from "@/components/deploy/DeployScreen";
import { GoalFormPanel } from "@/components/strategy/GoalFormPanel";
import type { ResearchContext } from "@/lib/researchContext";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import { portfolioImportCsv, portfolioReview, portfolioPositions, portfolioXray, portfolioEnrichedHoldings, portfolioAccounts, snaptradeConnectUrl, clearApiCache } from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";
import { trackEvent } from "@/providers/PostHogProvider";
import { supabase } from "@/lib/supabase";
import { BrokerTrustGate, connectWithTrust } from "@/components/onboarding/BrokerTrustGate";
import { DemoTourModal, type DemoIntroAction } from "@/components/onboarding/DemoTourModal";
import { DemoTourStopModal } from "@/components/onboarding/DemoTourStopModal";
import { OnboardingConvictionFlow } from "@/components/onboarding/OnboardingConvictionFlow";
import { TOUR_SCRIPTS, type TourPath } from "@/components/onboarding/tourScripts";
import { ActionsPanel } from "@/components/actions/ActionsPanel";
import { FeedbackButton } from "@/components/feedback/FeedbackButton";
import { Icon } from "@/components/ui/Icon";
import { FetchErrorToast } from "@/components/shared/FetchErrorToast";
import { HealthBeaconBanner } from "@/components/shared/HealthBeaconBanner";
import { AnalysisRunsProvider } from "@/providers/AnalysisRunsProvider";
import { WatchlistProvider } from "@/providers/WatchlistProvider";
import { AnalysisCompletionToast } from "@/components/notifications/AnalysisCompletionToast";
import { DemoFeedbackIntercept } from "@/components/feedback/DemoFeedbackIntercept";
import { TrialBanner } from "@/components/billing/TrialBanner";
import {
  parseHash,
  screenFromHash,
  symbolFromHash,
  buildSymbolHash,
  buildCompareHash,
  type Screen as HashScreen,
  type HashState,
} from "@/lib/hashRoute";
import { CompareScreen } from "@/components/symbol/CompareScreen";
import { requestTaxCostMapFocus, TAX_COST_MAP_HASH } from "@/lib/taxCostFocus";
import { requestPlanDecisionFocus, type DecisionPathIntent } from "@/lib/planDecisionIntent";
import {
  DECISION_WORKSPACE_EVENT,
  readDecisionWorkspace,
  rememberDecisionWorkspace,
  type DecisionWorkspaceAction,
} from "@/lib/decisionWorkspace";
import type { PlanAssistantContext } from "@/components/plan/assistantContext";
import { decisionContextAppliesToSymbol } from "@/lib/advisorContext";
// BetaWelcomeModal retired — Pro trial now auto-activated during onboarding

export type Screen = HashScreen;
// SlideOver no longer hosts symbol detail — that migrated to the middle-panel
// overlay (see `selectedSymbol` state). SlideOver remains for Goal form only.
export type SlideOverContent =
  | { type: "csv_import" }
  | { type: "goal_form"; onSave?: () => void }
  | null;

// M2.4 first-wow — never fire for the seeded sample portfolio (mirrors the
// check in PortfolioScreen so a sample view isn't mistaken for the user's own).
const FIRST_WOW_SAMPLE_SYMBOLS = ["AAPL", "MSFT", "GOOGL", "NVDA", "AMZN", "TSLA", "JPM"];
function isSampleHoldings(holdings: { symbol?: string }[]): boolean {
  if (!holdings || holdings.length !== FIRST_WOW_SAMPLE_SYMBOLS.length) return false;
  const set = new Set(holdings.map((h) => (h?.symbol || "").toUpperCase()));
  return FIRST_WOW_SAMPLE_SYMBOLS.every((s) => set.has(s));
}

// Build a lightweight portfolio_summary artifact from the holdings already in
// memory (biggest position + sector mix) — no extra round-trips. The canvas
// PortfolioSummaryResult tone-guards optional sections, so a partial payload
// renders cleanly.
function buildPortfolioOverview(holdings: any[]): Record<string, any> | null {
  if (!Array.isArray(holdings) || holdings.length === 0) return null;
  const total = holdings.reduce((s, h) => s + (Number(h?.mkt_value) || 0), 0);
  const weighted = holdings.map((h) => {
    const mv = Number(h?.mkt_value) || 0;
    const w = total > 0 ? mv / total : (Number(h?.weight) || 0);
    return { symbol: (h?.symbol || "").toUpperCase(), sector: h?.sector || "Unknown", weight: w };
  });
  const biggest = weighted.reduce((a, b) => (b.weight > a.weight ? b : a), weighted[0]);
  const bySector: Record<string, number> = {};
  for (const w of weighted) bySector[w.sector] = (bySector[w.sector] || 0) + w.weight;
  const sector_weights = Object.entries(bySector)
    .map(([sector, weight]) => ({ sector, weight }))
    .sort((a, b) => b.weight - a.weight);
  return {
    type: "portfolio_summary",
    concentration: {
      biggest_position: { symbol: biggest.symbol, weight: biggest.weight },
      sector_count: sector_weights.length,
    },
    sector_weights,
  };
}

// 2026-06-20 — Mobile-web AI-native redesign. When on (default), mobile lands
// in the conversation (chat overlay as home) and the bottom tab bar is replaced
// by a single hamburger menu holding every destination. Strictly ≤768px-gated
// (a root `.mobileChatHome` class + matchMedia) so desktop is untouched.
// Set NEXT_PUBLIC_MOBILE_CHAT_HOME=0 to revert to the 5-tab bottom bar.
const MOBILE_CHAT_HOME = process.env.NEXT_PUBLIC_MOBILE_CHAT_HOME !== "0";

function rightViewForScreen(s: Screen): ViewId | undefined {
  return s === "strategy" ? "plan"
    : s === "updates" ? "updates"
    : s === "portfolio" ? "portfolio"
    : s === "opportunities" ? "ideas"
    : s === "deploy" ? "deploy"
    : undefined;
}

function rightViewForHashState(state: HashState, fallback?: ViewId): ViewId | undefined {
  if (state.screen === "opportunities") {
    if (state.researchTab === "stocks") return "ideas";
    if (state.researchTab === "themes") return "themes";
    if (state.researchTab === "ipo") return "ipo";
    if (state.researchTab === "sectors") return "sectors";
    if (state.researchTab === "macro") return "markets";
    if (state.researchTab === "saved" || state.researchTab === "watchlist") return "saved";
  }
  return state.screen ? rightViewForScreen(state.screen) : fallback;
}

function opportunitiesInitialView(view: ViewId): OppView {
  return view === "markets" ? "macro" : view as OppView;
}

function routeForView(view: ViewId): { screen: Screen; hash: string } {
  if (view === "plan") return { screen: "strategy", hash: "strategy" };
  if (view === "updates") return { screen: "updates", hash: "updates" };
  if (view === "ideas") return { screen: "opportunities", hash: "research/stocks" };
  if (view === "themes") return { screen: "opportunities", hash: "research/themes" };
  if (view === "ipo") return { screen: "opportunities", hash: "research/ipo" };
  if (view === "sectors") return { screen: "opportunities", hash: "research/sectors" };
  if (view === "markets") return { screen: "opportunities", hash: "research/macro" };
  if (view === "saved") return { screen: "opportunities", hash: "watch" };
  return { screen: "portfolio", hash: "portfolio" };
}

export function AppLayout() {
  // Portfolio is the authenticated home. Explicit hashes still win, but a
  // bare app URL must not drop a returning user into the middle of Plan.
  const _authDestinationPortfolio = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("auth_destination") === "portfolio";
  const _noInitialHash = typeof window !== "undefined" && (!window.location.hash || window.location.hash === "#");
  const _initialHashState = typeof window === "undefined" ? parseHash("") : parseHash();
  const _initialScreen: Screen = _authDestinationPortfolio ? "portfolio" : _noInitialHash ? "portfolio" : screenFromHash();
  const [screen, setScreen] = useState<Screen>(_initialScreen);

  // "Editorial Terminal" redesign flag — gates the Idea Studio (Flow A). When
  // on, the desktop Ideas/Saved/Sectors segments collapse into one steerable
  // field; flag-off renders today's tabs unchanged (additive + reversible).
  const rd = useRedesign();

  // Deploy wedge — the chat trigger threads "I have $X" through the navigate
  // channel; we stash the amount here and pass it to the DeployScreen mounts so
  // the surface opens pre-filled. Reset when the user leaves the deploy surface
  // so a later MANUAL visit isn't stuck with a stale amount.
  const [deployInitialAmount, setDeployInitialAmount] = useState<number | undefined>(undefined);

  // Return-source attribution (pull vs push). Reads ?src= on load, persists it
  // for the session, fires `app_return`, and cleans the URL. (2026-06-26)
  useEntrySource();

  useEffect(() => {
    if (!_authDestinationPortfolio) return;
    try {
      const url = new URL(window.location.href);
      url.searchParams.delete("auth_destination");
      url.searchParams.delete("code");
      url.searchParams.delete("state");
      url.hash = "portfolio";
      const cleaned =
        url.pathname +
        (url.searchParams.toString() ? `?${url.searchParams.toString()}` : "") +
        url.hash;
      window.history.replaceState(null, "", cleaned);
    } catch {
      window.history.replaceState(null, "", "/#portfolio");
    }
  }, [_authDestinationPortfolio]);

  const [slideOver, setSlideOver] = useState<SlideOverContent>(null);
  // Symbol detail — rendered as an overlay inside contentZone so chat (left)
  // and actions (right) panels stay visible. The underlying screen stays
  // mounted behind the overlay so state/scroll are preserved on back.
  const [selectedSymbol, setSelectedSymbol] = useState<SymbolSelection | null>(() => {
    if (typeof window === "undefined") return null;
    const sym = symbolFromHash();
    if (!sym) return null;
    return {
      symbol: sym,
      holdingData: null,
      context: null,
      returnTo: { screen: "portfolio", scrollY: 0 },
    };
  });
  // Head-to-head compare overlay (#compare/NVDA,AMD). Takes precedence over the
  // symbol overlay in the content zone; null when not comparing.
  const [compareSyms, setCompareSyms] = useState<string[] | null>(() => {
    if (typeof window === "undefined") return null;
    const c = parseHash().compare;
    return c && c.length >= 2 ? c : null;
  });
  const contentZoneRef = useRef<HTMLElement | null>(null);
  const mobileContentZoneRef = useRef<HTMLDivElement | null>(null);
  const desktopViewScrollRef = useRef<HTMLDivElement | null>(null);
  // Guard: hash updates from in-app actions also fire hashchange. Without this,
  // the listener would clobber `selectedSymbol` with a fresh stub (losing
  // holdingData + context) every time we open a symbol.
  const suppressHashSyncRef = useRef<boolean>(false);
  const firstWowFiredRef = useRef(false); // M2.4 — once-per-session first-wow guard
  const { chatDrawerOpen, toggleChatDrawer, sendMessage, newSession, streaming } = useChat();
  // Session-list visibility lifted here so the rail's New-chat / History controls
  // (AppRail) drive the chat panel (2026-06-16).
  const [showSessions, setShowSessions] = useState(false);
  // 2026-06-16 — the always-on chat-header metrics must match the Today panel
  // EXACTLY, so read the same backend portfolio_recap the morning brief shows
  // (not a separate client-side computation). Falls back to the client estimate
  // only until the recap loads / when it's unavailable.
  const [briefRecap, setBriefRecap] = useState<MorningBrief["portfolio_recap"] | null>(null);
  useEffect(() => {
    let alive = true;
    const load = () => fetchMorningBrief()
      .then((b) => { if (alive && b?.ok && !b.empty && !b.skipped) setBriefRecap(b.portfolio_recap ?? null); })
      .catch(() => {});
    load();
    window.addEventListener("portfolio-imported", load);
    return () => { alive = false; window.removeEventListener("portfolio-imported", load); };
  }, []);
  const { lastNavigate, consumeNavigate, canvasPanels, focusArtifact, pinnedArtifacts, lastFocusProposal, consumeFocusProposal, dispatch: panelDispatch } = usePanelCommand();
  const { email, planTier, isDemoSession, endDemoSession, onboardingDone } = useAuth();
  // Path C (2026-05-18) — ActionsPanel (Recommended/Simulate/Screen/Plan) is the
  // home for action-verb / personalized-recommendation surfaces, so it lives
  // behind the Advisor tier. Non-Advisor users see silent absence — no
  // "coming soon" message, no upgrade CTA. Flips on automatically when
  // post-license Advisor purchases land.
  const isAdvisor = planTier === "advisor";
  const [userAccounts, setUserAccounts] = useState<string[]>([]);
  const [copilotOpen, setCopilotOpen] = useState(true);
  // 2026-09-12: the copilot is always visible on the symbol page too. The
  // pass-1 "collapsed rail unless pinned" state is gone; the divider is the
  // one control, and it is the user's.
  // Phase D1 iteration 6 (2026-05-15) — demo tour modal state lifted
  // to AppLayout so persistent tour entries can open the same modal.
  const [demoTourOpen, setDemoTourOpen] = useState(false);
  // Phase D2 (2026-05-15) — deeper-tour state. After the user picks
  // a path in the welcome modal (research/chat/analysis), a
  // contextual stop modal pops up explaining what they're looking
  // at + offers a Next CTA that can either advance to the next
  // stop in the same path OR bridge to a sibling path (D4 "guided
  // journey" pattern).
  const [tourState, setTourState] = useState<{ path: TourPath; stepIndex: number } | null>(null);
  const [showAllConvos, setShowAllConvos] = useState(false);
  const [actionsOpen, setActionsOpen] = useState(false);
  const [copilotExpanded, setCopilotExpanded] = useState(false);
  const [rightView, setRightView] = useState<ViewId>(
    // Keep the screen and working surface aligned on first render.
    _authDestinationPortfolio
      ? "portfolio"
      : _noInitialHash
      ? "portfolio"
      : rightViewForHashState(_initialHashState, "portfolio") || "portfolio"
  );
  const [planAssistantContext, setPlanAssistantContext] = useState<PlanAssistantContext | null>(null);
  const [boardSymbol, setBoardSymbol] = useState<string | null>(null);
  // Pitch context carried into the desktop board (why_now/channel) so the deep
  // dive opens mid-thread referencing why the idea was surfaced.
  const [boardContext, setBoardContext] = useState<ResearchContext | null>(null);
  const [selectedSector, setSelectedSector] = useState<string | null>(null);
  const [prevView, setPrevView] = useState<ViewId>("portfolio");

  // When board symbol changes, switch to board view. Explicit navigation
  // clears any focused tool artifact (the whiteboard surface) — explicit
  // user navigation always wins over a conversation-promoted artifact.
  const openBoard = useCallback((sym: string, context?: ResearchContext | null) => {
    panelDispatch({ action: "clear_focus" });
    setPrevView(rightView === "board" ? prevView : rightView);
    setBoardSymbol(sym);
    setBoardContext(context ?? null);
    setRightView("board");
    if (typeof window !== "undefined") {
      const target = `#${buildSymbolHash(sym)}`;
      if (window.location.hash !== target) {
        suppressHashSyncRef.current = true;
        window.location.hash = target;
      }
    }
  }, [rightView, prevView, panelDispatch]);

  const closeBoard = useCallback(() => {
    const decision = boardContext?.decision;
    if (decision) {
      const action: DecisionWorkspaceAction = decision.current_weight == null || decision.target_weight == null
        ? null
        : decision.target_weight > decision.current_weight + 0.0005
          ? "increase"
          : decision.target_weight < decision.current_weight - 0.0005
            ? "reduce"
            : "hold";
      rememberDecisionWorkspace({
        candidateId: decision.candidate_id,
        title: decision.title,
        question: decision.question,
        symbols: decision.symbols,
        symbol: boardSymbol,
        stage: decision.stage,
        action,
        currentWeight: decision.current_weight,
        targetWeight: decision.target_weight,
      });
    }
    const returnView = decision ? "plan" : prevView === "board" ? "portfolio" : prevView;
    const destination = routeForView(returnView);
    setBoardSymbol(null);
    setBoardContext(null);
    setSelectedSymbol(null);
    setRightView(returnView);
    setScreen(destination.screen);
    panelDispatch({ action: "clear_focus" });
    if (typeof window !== "undefined") {
      window.history.replaceState(null, "", `#${destination.hash}`);
    }
  }, [boardContext?.decision, boardSymbol, panelDispatch, prevView]);

  // Switching a right-panel view tab is explicit navigation → drop focus.
  const changeView = useCallback((v: ViewId) => {
    panelDispatch({ action: "clear_focus" });
    setRightView(v);
    const destination = routeForView(v);
    setScreen(destination.screen);
    if (typeof window !== "undefined") {
      window.history.replaceState(null, "", `#${destination.hash}`);
    }
  }, [panelDispatch]);
  const [chatHeight, setChatHeight] = useState(() => {
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("dawo_chat_height");
      return saved ? parseInt(saved) : Math.round(window.innerHeight * 0.35);
    }
    return 300;
  });
  const [showCsvModal, setShowCsvModal] = useState(false);
  const [connectError, setConnectError] = useState<string | null>(null);
  const [headerCollapsed, setHeaderCollapsed] = useState(false);
  const [mobileMoreOpen, setMobileMoreOpen] = useState(false);
  const [isMobileViewport, setIsMobileViewport] = useState(false);
  // Mobile: which Opportunities segment the drawer last navigated to. Each of
  const [mobileActionsOpen, setMobileActionsOpen] = useState(false);
  const [mobileAskExpanded, setMobileAskExpanded] = useState(false);
  const [mobileAskText, setMobileAskText] = useState("");
  const mobileAskInputRef = useRef<HTMLInputElement | null>(null);
  // 2026-05-20 — Mobile Updates unread badge + polling retired with
  // the Updates tab. Restore alongside the redesigned Updates surface.
  const [analysisData, setAnalysisData] = useState<{ positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }>({
    positions: [], totalValue: 0, attentionItems: [], missingSectors: [],
  });
  const [actionsDataLoaded, setActionsDataLoaded] = useState(false);
  const handleAnalysisDataReady = useCallback((data: { positions: any[]; totalValue: number; attentionItems: any[]; missingSectors: string[] }) => {
    setAnalysisData(data);
    setActionsDataLoaded(true);
  }, []);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const media = window.matchMedia("(max-width: 768px)");
    const sync = () => setIsMobileViewport(media.matches);
    sync();
    media.addEventListener?.("change", sync);
    return () => media.removeEventListener?.("change", sync);
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const panes = [mobileContentZoneRef.current, desktopViewScrollRef.current].filter(Boolean) as HTMLDivElement[];
    const cleanups = panes.map((pane) => {
      let lastY = pane.scrollTop;
      let hidden = false;
      let ticking = false;

      pane.classList.toggle("tabContentScrolled", lastY > 8);

      const setHidden = (next: boolean) => {
        if (hidden === next) return;
        hidden = next;
        pane.classList.toggle("tabMenusHidden", next);
      };
      setHidden(false);

      const onScroll = () => {
        if (ticking) return;
        ticking = true;
        window.requestAnimationFrame(() => {
          const nextY = pane.scrollTop;
          const delta = nextY - lastY;
          pane.classList.toggle("tabContentScrolled", nextY > 8);
          if (nextY <= 8) setHidden(false);
          else if (delta > 8) setHidden(true);
          else if (delta < -8) setHidden(false);
          lastY = nextY;
          ticking = false;
        });
      };

      pane.addEventListener("scroll", onScroll, { passive: true });
      return () => {
        pane.removeEventListener("scroll", onScroll);
        pane.classList.remove("tabMenusHidden");
        pane.classList.remove("tabContentScrolled");
      };
    });
    return () => cleanups.forEach((cleanup) => cleanup());
  }, [isMobileViewport, rightView, screen, selectedSymbol, compareSyms, focusArtifact]);

  useEffect(() => {
    if (!mobileAskExpanded) return;
    const id = window.requestAnimationFrame(() => mobileAskInputRef.current?.focus());
    return () => window.cancelAnimationFrame(id);
  }, [mobileAskExpanded]);

  useEffect(() => {
    if (!chatDrawerOpen) return;
    setMobileAskExpanded(false);
  }, [chatDrawerOpen]);

  // Listen for portfolio-imported events to refresh screens + AppLayout data
  useEffect(() => {
    const handler = () => {
      setRefreshKey((k) => k + 1);
      refetchAppData();
    };
    window.addEventListener("portfolio-imported", handler);
    return () => window.removeEventListener("portfolio-imported", handler);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Escape key exits demo mode
  useEffect(() => {
    if (!isDemoSession) return;
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        endDemoSession();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [isDemoSession, endDemoSession]);

  // Global keyboard shortcuts
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const meta = e.metaKey || e.ctrlKey;
      // Cmd+B: cycle right panel view
      if (meta && e.key === "b" && !e.shiftKey) {
        e.preventDefault();
        panelDispatch({ action: "clear_focus" });
        const views: ViewId[] = ["portfolio", "positions", "ideas", "ipo", "saved"];
        setRightView(prev => {
          const idx = views.indexOf(prev as any);
          return views[(idx + 1) % views.length];
        });
      }
      // Cmd+K: focus Terminal input
      if (meta && e.key === "k") {
        e.preventDefault();
        const input = document.querySelector(".copilotInputArea textarea, .copilotInputArea input") as HTMLElement;
        input?.focus();
      }
      // Cmd+S: save last analysis to Saved
      if (meta && e.key === "s") {
        e.preventDefault();
        // Find last tool result or synthesis from chat
        const msgs = (window as any).__dawoChatMessages;
        if (Array.isArray(msgs)) {
          // Look backwards for the most recent finalize_analysis or tool_complete
          for (let i = msgs.length - 1; i >= 0; i--) {
            const m = msgs[i];
            if (m.type === "tool_complete" && m.result) {
              const sym = m.result?.symbol || boardSymbol || null;
              const title = `${m.tool?.replace(/_/g, " ") || "Analysis"}${sym ? ` — ${sym}` : ""}`;
              import("@/lib/client").then(({ saveAnalysis }) => {
                saveAnalysis(sym, title, m.result).catch(() => {});
              });
              // Brief visual feedback
              const el = document.createElement("div");
              el.textContent = `✓ Saved: ${title}`;
              el.style.cssText = "position:fixed;top:50px;left:50%;transform:translateX(-50%);background:var(--card,#222);color:var(--text,#eee);padding:8px 16px;border-radius:8px;font-size:0.78rem;z-index:9999;border:1px solid var(--border,#333);pointer-events:none;";
              document.body.appendChild(el);
              setTimeout(() => el.remove(), 2000);
              break;
            }
          }
        }
      }
      // Esc: dismiss Board
      if (e.key === "Escape" && boardSymbol) {
        setBoardSymbol(null);
      }
      // Esc: close the mobile menu drawer (chat-home). Unconditional setter is a
      // no-op when already closed, so no extra dep on mobileMoreOpen is needed.
      if (e.key === "Escape") {
        setMobileMoreOpen(false);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [boardSymbol]);

  const [enrichedHoldings, setEnrichedHoldings] = useState<any[]>([]);
  // Resolved session user id (Supabase real session OR demo). Used to scope the
  // once-per-user onboarding-conviction flag (MVP M2).
  const [sessionUserId, setSessionUserId] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const uid = (await supabase.auth.getSession())?.data?.session?.user?.id ?? null;
        if (!alive) return;
        if (uid) { setSessionUserId(uid); return; }
        // Demo session — no Supabase session; use the seeded demo user id.
        const demoUid = typeof window !== "undefined" ? localStorage.getItem("dawo_demo_user_id") : null;
        if (demoUid) setSessionUserId(demoUid);
      } catch { /* ignore */ }
    })();
    return () => { alive = false; };
  }, [email, isDemoSession]);
  const [headerLoading, setHeaderLoading] = useState(true);
  const [copilotWidth, setCopilotWidth] = useState(() => {
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("dawo_copilot_width");
      return saved ? parseInt(saved) : Math.min(440, Math.max(360, Math.round(window.innerWidth * 0.29)));
    }
    return 400;
  });
  const activePlanAssistantContext = planAssistantContext;
  const decisionContextForSymbol = useCallback((symbol?: string | null) => (
    decisionContextAppliesToSymbol(activePlanAssistantContext, symbol)
      ? activePlanAssistantContext ?? undefined
      : undefined
  ), [activePlanAssistantContext]);

  // The active decision follows the investor through Portfolio, Research and
  // Watch. Rehydrate it after refresh and keep it in sync with the durable
  // workspace snapshot instead of discarding it when the visible tab changes.
  useEffect(() => {
    const sync = (event?: Event) => {
      const detail = (event as CustomEvent | undefined)?.detail;
      if (detail === null) {
        setPlanAssistantContext(null);
        return;
      }
      const saved = readDecisionWorkspace();
      if (saved?.assistantContext) setPlanAssistantContext(saved.assistantContext);
    };
    sync();
    window.addEventListener(DECISION_WORKSPACE_EVENT, sync);
    return () => window.removeEventListener(DECISION_WORKSPACE_EVENT, sync);
  }, []);

  // The chat is a persistent analyst sidebar, not the primary canvas. Keep the
  // default compact enough that Portfolio, Decisions and Watch own the first
  // viewport, while preserving any user-saved manual resize.
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (localStorage.getItem("dawo_copilot_width")) return;
    const target = Math.min(440, Math.max(360, Math.round(window.innerWidth * 0.29)));
    setCopilotWidth(target);
  }, []);
  const [actionsWidth, setActionsWidth] = useState(() => {
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("dawo_actions_width");
      return saved ? parseInt(saved) : 320;
    }
    return 320;
  });

  const handleResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = copilotWidth;
    let finalW = startW;
    const onMove = (ev: MouseEvent) => {
      // Terminal is on the LEFT — dragging RIGHT increases width.
      const maxW = Math.round(window.innerWidth * 0.62);
      const newW = Math.max(300, Math.min(maxW, startW + (ev.clientX - startX)));
      finalW = newW;
      setCopilotWidth(newW);
    };
    const onUp = () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      localStorage.setItem("dawo_copilot_width", String(finalW));
    };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [copilotWidth]);

  // Vertical resize: canvas (top) / chat (bottom) split
  const handleVerticalResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    const startY = e.clientY;
    const startH = chatHeight;
    const onMove = (ev: MouseEvent) => {
      // Dragging up increases chat height (chat is at bottom)
      const newH = Math.max(120, Math.min(600, startH - (ev.clientY - startY)));
      setChatHeight(newH);
    };
    const onUp = () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      localStorage.setItem("dawo_chat_height", String(chatHeight));
    };
    document.body.style.cursor = "row-resize";
    document.body.style.userSelect = "none";
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [chatHeight]);

  const handleActionsResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startW = actionsWidth;
    const onMove = (ev: MouseEvent) => {
      const newW = Math.max(240, Math.min(500, startW - (ev.clientX - startX)));
      setActionsWidth(newW);
    };
    const onUp = () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      localStorage.setItem("dawo_actions_width", String(actionsWidth));
    };
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [actionsWidth]);

  // Fetch portfolio data for header metrics + ActionsPanel
  const refetchAppData = useCallback(async () => {
    try {
      const [reviewResp, posResp, xrayResp, enrichedResp, acctsResp] = await Promise.allSettled([
        portfolioReview().catch(() => null),
        portfolioPositions().catch(() => null),
        portfolioXray().catch(() => null),
        portfolioEnrichedHoldings().catch(() => null),
        portfolioAccounts().catch(() => null),
      ]);
      const items = reviewResp.status === "fulfilled" ? (reviewResp.value?.review?.attention_items || []) : [];
      const positions = posResp.status === "fulfilled" ? (posResp.value?.positions || []) : [];
      const xrayRaw: any = xrayResp.status === "fulfilled" ? (xrayResp.value?.xray || xrayResp.value || null) : null;
      const totalValue = positions.reduce((sum: number, p: any) => sum + (p.mkt_value || 0), 0);
      const missingSectors: string[] = xrayRaw?.missing_sectors || [];
      const holdings = enrichedResp.status === "fulfilled" ? (enrichedResp.value?.holdings || enrichedResp.value || []) : [];
      if (Array.isArray(holdings) && holdings.length > 0) setEnrichedHoldings(holdings);
      setHeaderLoading(false);
      const rawAccts = acctsResp.status === "fulfilled" ? (acctsResp.value?.accounts || []) : [];
      const accts: string[] = rawAccts.map((a: any) => typeof a === "string" ? a : a.account_id).filter(Boolean);
      if (accts.length > 0) setUserAccounts(accts);
      setAnalysisData((prev) => ({
        positions: positions.length > 0 ? positions : prev.positions,
        totalValue: totalValue > 0 ? totalValue : prev.totalValue,
        attentionItems: items.length > 0 ? items : prev.attentionItems,
        missingSectors: missingSectors.length > 0 ? missingSectors : prev.missingSectors,
      }));
    } catch {
      // Non-critical — ActionsPanel will derive items client-side
    } finally {
      setActionsDataLoaded(true);
    }
  }, []);

  // Fetch on mount
  useEffect(() => {
    refetchAppData();
  }, [refetchAppData]);

  // M2.4 — First-wow: on a NEW user's first real portfolio, gently surface a
  // real overview of THEIR holdings on the working surface (propose_focus — the
  // veto effect drops it if they've opened a board, so it never steals focus)
  // and fire the existing copilot greeting. Fires exactly once per user
  // (localStorage + ref guard); skips sample/demo/returning users and users
  // with no portfolio. Kill-switch: NEXT_PUBLIC_FIRST_WOW=0.
  useEffect(() => {
    if (firstWowFiredRef.current) return;
    if (process.env.NEXT_PUBLIC_FIRST_WOW === "0") return;
    if (isDemoSession || screen !== "portfolio" || boardSymbol) return;
    const holdings = enrichedHoldings;
    if (!Array.isArray(holdings) || holdings.length === 0 || isSampleHoldings(holdings)) return;

    firstWowFiredRef.current = true; // in-session guard, set before async work
    let cancelled = false;
    (async () => {
      let uid: string | null = null;
      try { uid = (await supabase.auth.getSession())?.data?.session?.user?.id ?? null; } catch { /* ignore */ }
      const key = `dawo_first_wow_done_${uid || "anon"}`;
      try {
        if (localStorage.getItem(key)) return;   // returning user → skip silently
        localStorage.setItem(key, "1");          // dedup BEFORE dispatch
      } catch { /* ignore */ }
      if (cancelled) return;

      const overview = buildPortfolioOverview(holdings);
      if (overview) {
        panelDispatch({
          action: "propose_focus",
          panel: {
            id: "portfolio-overview-firstrun",
            type: "portfolio_summary",
            tool: "portfolio_summary",
            data: overview,
            title: "Portfolio Overview",
          },
        });
      }
      // Leverage the existing (idle) greeting path: hidden user turn → Dawo
      // leads with a headline observation + [SUGGEST] chips. Non-empty text so
      // it passes sendMessage's empty-guard; hidden so no user bubble shows.
      try {
        sendMessage(
          "Give me a quick read on my portfolio — what stands out and what should I look at first?",
          { screen: "portfolio", greeting: true, hidden: true },
        );
      } catch { /* ignore */ }
      try { trackEvent("first_wow_fired", { holdings: holdings.length }); } catch { /* ignore */ }
    })();
    return () => { cancelled = true; };
  }, [enrichedHoldings, isDemoSession, screen, boardSymbol, panelDispatch, sendMessage]);

  // Sync hash → state on popstate (browser back/forward) + on in-app hash pushes.
  // Symbol hashes (#symbol/AAPL) drive selectedSymbol; screen hashes drive screen.
  useEffect(() => {
    const onHash = () => {
      if (suppressHashSyncRef.current) {
        suppressHashSyncRef.current = false;
        return;
      }
      const focusTaxCostMap = window.location.hash.replace(/^#/, "").trim().toLowerCase() === TAX_COST_MAP_HASH;
      if (focusTaxCostMap) requestTaxCostMapFocus();
      const parsed = parseHash();
      const { screen: s, symbol: sym, compare: cmp } = parsed;
      // `#compare/A,B` → the head-to-head overlay (precedence over symbol).
      if (cmp && cmp.length >= 2) {
        setCompareSyms(cmp);
        setSelectedSymbol(null);
        return;
      }
      // Phase 7.32 — unknown hash (e.g. `#cite-3-ADBE` from a citation
      // footnote click, or any other in-page anchor): `parseHash`
      // signals unroutable via `screen:null + symbol:null`. Do nothing —
      // the user's current screen / symbol-detail state stays intact
      // and the browser's native scroll-to-id behaviour handles the
      // anchor. Prior behaviour fell through to portfolio and closed
      // the symbol overlay on every citation click.
      if (s === null && sym === null) return;
      setCompareSyms(null);  // leaving the compare overlay
      if (sym) {
        // Deep-link or browser-forward into a symbol — no holdingData/context
        // available (those live in memory only); the detail screen will still
        // render the analyst research, just without a held-position chrome
        // until portfolio data loads and the user re-opens from a list.
        setSelectedSymbol((prev) =>
          prev && prev.symbol === sym
            ? prev
            : {
                symbol: sym,
                holdingData: null,
                context: null,
                returnTo: { screen, scrollY: 0 },
              }
        );
      } else {
        setSelectedSymbol(null);
        setBoardSymbol(null);
        setBoardContext(null);
        panelDispatch({ action: "clear_focus" });
        if (s) {
          setScreen(s);
          const v = rightViewForHashState(parsed);
          if (v) setRightView(v);
        }
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
    // `screen` read in the effect is intentionally live via closure; we don't
    // want hash-listener reinstallation on every screen flip.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Desktop deep-link bridge — a `#symbol/X` hash sets `selectedSymbol`, which
  // on desktop only renders the brief in `.mobileContentZone` (display:none
  // ≥768px). The desktop brief is the rightView="board" panel, so mirror a
  // hash-selected symbol into the board. Without this, desktop deep-links
  // (incl. the digest email's `#symbol/{sym}` links) showed the prior view with
  // the brief hidden. Mobile renders `selectedSymbol` directly, so skip there.
  // Keyed on the last-bridged SELECTION (not boardSymbol) so it fires only when
  // the hash-selection changes — never when a desktop click sets boardSymbol to
  // a different symbol (which would otherwise reopen the stale selection).
  // `onCloseBoard` clears `selectedSymbol`, resetting the ref so a re-deep-link
  // to the same symbol opens again.
  const lastBridgedSymRef = useRef<string | null>(null);
  useEffect(() => {
    const sym = selectedSymbol?.symbol;
    if (!sym) { lastBridgedSymRef.current = null; return; }
    if (typeof window !== "undefined" && window.matchMedia("(max-width: 768px)").matches) return;
    if (lastBridgedSymRef.current === sym) return;
    lastBridgedSymRef.current = sym;
    openBoard(sym, selectedSymbol?.context ?? null);
  }, [selectedSymbol, openBoard]);

  // Desktop content is rightView-driven (the `screen`-based mobileContentZone
  // is hidden ≥768px), so mirror the "Today" surface into the right-panel view
  // whenever screen becomes "updates" — covers the mobile tab, #updates
  // deep-links (digest / notifications), and initial load with #updates.
  useEffect(() => {
    if (screen === "updates") {
      panelDispatch({ action: "clear_focus" });
      setRightView("updates");
    }
    // Macro Desk Track B — mirror `#deploy` into the desktop right-panel view so
    // deep-links (the Macro panel CTA, a shared link) land on the Deploy surface.
    // rd-gated so flag-off never moves the desktop view (byte-identical).
    if (screen === "deploy" && rd) {
      panelDispatch({ action: "clear_focus" });
      setRightView("deploy");
    }
    // #portfolio deep-links / browser-nav (and initial load): mirror into the
    // desktop right-panel view too. Previously the mirror handled only
    // updates/deploy, so a hash nav from Today to #portfolio left the desktop
    // still showing Today until the rail was clicked. Explicit screen navigation
    // now clears an open board before this effect runs, so portfolio means
    // portfolio here.
    if (screen === "portfolio" && !selectedSymbol && !boardSymbol && !compareSyms) {
      setRightView("portfolio");
    }
    // Deploy wedge — drop any stashed chat-trigger amount once we leave the
    // deploy surface, so a later MANUAL visit (rail / #deploy deep-link) starts
    // clean instead of re-prefilling a stale figure.
    if (screen !== "deploy") {
      setDeployInitialAmount((prev) => (prev === undefined ? prev : undefined));
    }
  }, [screen, selectedSymbol, boardSymbol, compareSyms, panelDispatch, rd]);

  const pushSymbolHash = useCallback((symbol: string) => {
    // Push so browser Back pops us out of the detail view. Suppress the
    // hashchange listener for this single event (we've already updated state).
    const target = `#${buildSymbolHash(symbol)}`;
    if (window.location.hash === target) return;
    suppressHashSyncRef.current = true;
    window.location.hash = target;
  }, []);

  // Panel sketchboard — react to navigate commands from chat
  useEffect(() => {
    if (!lastNavigate) return;
    consumeNavigate();
    const { screen: targetScreen, symbol, section, tab, amount } = lastNavigate as any;
    if (targetScreen === "symbol" && symbol) {
      openResearch(symbol, { source: "copilot" });
    } else if (targetScreen === "portfolio") {
      setScreen("portfolio");
      if (section) {
        requestAnimationFrame(() => {
          const el = document.getElementById(section);
          el?.scrollIntoView({ behavior: "smooth", block: "start" });
        });
      }
    } else if (targetScreen === "strategy") {
      setScreen("strategy");
      setRightView("plan");
    } else if (targetScreen === "opportunities") {
      setScreen("opportunities");
    } else if (targetScreen === "deploy") {
      // The old new-capital deploy surface is isolated from the current product.
      // Legacy commands land in Plan instead of opening a recommendation-like path.
      void amount;
      setDeployInitialAmount(undefined);
      setSlideOver(null);
      setSelectedSymbol(null);
      setCompareSyms(null);
      setScreen("strategy");
      setRightView("plan");
      suppressHashSyncRef.current = true;
      window.location.hash = "plan";
    }
  }, [lastNavigate]);

  // Agent-promoted artifact (PR2) → honor it on the working surface, UNLESS
  // the user has explicitly opened a symbol board (don't steal that focus).
  // Desktop-only: the right panel doesn't exist on mobile.
  useEffect(() => {
    if (!lastFocusProposal) return;
    consumeFocusProposal();
    if (boardSymbol) return; // user is reading an explicitly-opened board
    panelDispatch({ action: "focus_artifact", panel: lastFocusProposal });
  }, [lastFocusProposal, boardSymbol, consumeFocusProposal, panelDispatch]);

  const openResearch = useCallback((symbol: string, context?: ResearchContext) => {
    const scrollY = contentZoneRef.current?.scrollTop ?? 0;
    setSelectedSymbol({
      symbol,
      holdingData: null,
      context: context ?? null,
      returnTo: { screen, scrollY },
    });
    pushSymbolHash(symbol);
    // Phase Q-PostHog (2026-05-15) — research_opened is the single
    // most-valuable feature event. Tracks symbol + source (ideas tile,
    // chat link, search bar, etc. via the context.source field).
    trackEvent("research_opened", {
      symbol,
      source: context?.source ?? "unknown",
      from_screen: screen,
      is_demo: isDemoSession,
    });
  }, [screen, pushSymbolHash, isDemoSession]);

  const openHoldingDetail = useCallback((symbol: string, _holdingData?: any) => {
    // Open in the Board view (right panel) instead of the old overlay
    openBoard(symbol);
    trackEvent("holding_detail_opened", {
      symbol,
      from_screen: screen,
      is_demo: isDemoSession,
    });
  }, [screen, openBoard, isDemoSession]);

  const handleSymbolBack = useCallback(() => {
    const sel = selectedSymbol;
    const returnScreen = sel?.returnTo.screen ?? "portfolio";
    const scrollY = sel?.returnTo.scrollY ?? 0;
    setSelectedSymbol(null);
    if (returnScreen === "portfolio") {
      history.replaceState(null, "", window.location.pathname);
      setScreen("portfolio");
    } else {
      suppressHashSyncRef.current = true;
      window.location.hash = returnScreen;
      setScreen(returnScreen);
    }
    // Restore scroll after the screen re-renders. Two rAFs gives the underlying
    // screen one paint to populate layout before we seek.
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        if (contentZoneRef.current) contentZoneRef.current.scrollTop = scrollY;
      });
    });
  }, [selectedSymbol]);

  // Single owner + sole hash-writer for the compare ticker set. Uses
  // replaceState (no hashchange → no listener round-trip + no stuck suppress
  // flag); CompareScreen is controlled and routes add/remove through here so
  // state and the URL never diverge. <2 symbols = a transient "pick a peer"
  // state with no routable hash.
  const setCompareSet = useCallback((syms: string[]) => {
    const uniq = Array.from(new Set(
      (syms || []).map((s) => (s || "").trim().toUpperCase()).filter(Boolean),
    )).slice(0, 8);
    if (uniq.length < 1) return;
    setCompareSyms(uniq);
    if (typeof window !== "undefined") {
      if (uniq.length >= 2) history.replaceState(null, "", `#${buildCompareHash(uniq)}`);
      else history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  // Open the head-to-head compare overlay, seeded with 1-8 symbols.
  const openCompare = useCallback((syms: string[]) => {
    const seed = (syms || []).map((s) => (s || "").trim().toUpperCase()).filter(Boolean);
    if (!seed.length) return;
    trackEvent("compare_opened", { symbols: seed.join(","), count: seed.length, is_demo: isDemoSession });
    setSelectedSymbol(null);
    setCompareSet(seed);
  }, [isDemoSession, setCompareSet]);

  // Drilling from the compare matrix into a single symbol: close compare first
  // (it has content-zone precedence, so the symbol overlay would otherwise be
  // masked), then open the symbol.
  const openSymbolFromCompare = useCallback((sym: string) => {
    setCompareSyms(null);
    openResearch(sym);
  }, [openResearch]);

  const handleCompareBack = useCallback(() => {
    setCompareSyms(null);
    history.replaceState(null, "", window.location.pathname);
    setScreen("portfolio");
  }, []);

  const navigate = useCallback((s: Screen) => {
    // Phase Q-PostHog (2026-05-15) — screen_changed lets us measure
    // session depth + which tabs users actually use vs ignore.
    if (s !== screen) {
      trackEvent("screen_changed", { to: s, from: screen, is_demo: isDemoSession });
    }
    setScreen(s);
    setSlideOver(null);
    setSelectedSymbol(null);
    setCompareSyms(null);
    setBoardSymbol(null);
    setBoardContext(null);
    panelDispatch({ action: "clear_focus" });
    if (s === "portfolio") {
      history.replaceState(null, "", window.location.pathname);
    } else if (s === "opportunities") {
      suppressHashSyncRef.current = true;
      window.location.hash = "research/stocks";
    } else {
      suppressHashSyncRef.current = true;
      window.location.hash = s;
    }
  }, [screen, isDemoSession, panelDispatch]);

  // Mobile chat-home (NEXT_PUBLIC_MOBILE_CHAT_HOME): open the conversation
  // overlay as the landing surface, starting a fresh session. Used by the
  // hamburger menu's "New chat" + the brand wordmark on mobile.
  const goChatHome = useCallback(() => {
    setMobileMoreOpen(false);
    setSelectedSymbol(null);
    setCompareSyms(null);
    newSession();
    if (!chatDrawerOpen) toggleChatDrawer();
  }, [chatDrawerOpen, toggleChatDrawer, newSession]);

  // On mobile, land in the conversation when arriving at the default (no
  // deep-link to a symbol/compare/explicit screen). Desktop + flag-off: no-op.
  // Runs once on mount; the overlay is mobile-only CSS so desktop is untouched.
  useEffect(() => {
    if (!MOBILE_CHAT_HOME || typeof window === "undefined") return;
    const isMobile = window.matchMedia("(max-width: 768px)").matches;
    if (isMobile && _noInitialHash && !selectedSymbol && !compareSyms && !chatDrawerOpen) {
      toggleChatDrawer();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Explicit mobile content routes should show their destination, even if a
  // previous visit persisted "chat open" in localStorage. Run once only; after
  // the content appears, the Ask Dawo dock can open chat normally.
  const mobileExplicitContentRouteHandledRef = useRef(false);
  useEffect(() => {
    if (mobileExplicitContentRouteHandledRef.current) return;
    if (!MOBILE_CHAT_HOME || typeof window === "undefined") return;
    const isMobile = window.matchMedia("(max-width: 768px)").matches;
    const explicitHash = window.location.hash && window.location.hash !== "#";
    if (!isMobile || !explicitHash) return;
    if (chatDrawerOpen) {
      mobileExplicitContentRouteHandledRef.current = true;
      toggleChatDrawer();
      return;
    }
    const markHandled = window.setTimeout(() => {
      mobileExplicitContentRouteHandledRef.current = true;
    }, 900);
    return () => window.clearTimeout(markHandled);
  }, [chatDrawerOpen, toggleChatDrawer]);

  // 2026-06-16 — the left rail's primary nav must drive BOTH surfaces: the
  // `screen` (mobile content zone + the #hash + the updates→view effect) AND
  // the desktop right panel, which is `rightView`-driven. navigate() alone
  // only moves `screen`, so the desktop view wouldn't change. Map screen→view.
  const railNavigate = useCallback((s: Screen) => {
    navigate(s);
    const v = rightViewForScreen(s);
    if (v) changeView(v);
  }, [navigate, changeView]);

  const openTaxCostMap = useCallback((symbol?: string, currentWeight?: number) => {
    const normalizedSymbol = symbol?.trim().toUpperCase();
    if (normalizedSymbol) {
      requestPlanDecisionFocus({
        symbol: normalizedSymbol,
        action: "trim",
        source: "symbol_decision_path",
        held: true,
        currentWeight: currentWeight ?? null,
        currentWeightPct: currentWeight != null ? currentWeight * 100 : null,
        driverId: null,
        driverLabel: null,
        unit: null,
        priceNeeds: null,
        priceNeedsStatus: "unavailable",
        trend: null,
        lastPrint: null,
        userValues: {},
        createdAt: new Date().toISOString(),
      });
    }
    requestTaxCostMapFocus();
    if (chatDrawerOpen) toggleChatDrawer();
    navigate("strategy");
    changeView("plan");
    if (typeof window !== "undefined") {
      window.history.replaceState(null, "", `#${TAX_COST_MAP_HASH}`);
    }
  }, [chatDrawerOpen, toggleChatDrawer, navigate, changeView]);

  const openDecisionPath = useCallback((intent: DecisionPathIntent) => {
    const normalized = { ...intent, symbol: intent.symbol.trim().toUpperCase() };
    try {
      trackEvent("symbol_decision_path_opened", {
        symbol: normalized.symbol,
        action: normalized.action,
        held: normalized.held,
        source: normalized.source,
        driver_id: normalized.driverId,
        is_demo: isDemoSession,
      });
    } catch { /* ignore analytics failures */ }
    requestPlanDecisionFocus(normalized);
    if (normalized.action === "trim" && normalized.held) requestTaxCostMapFocus();
    if (chatDrawerOpen) toggleChatDrawer();
    setSelectedSymbol(null);
    setBoardSymbol(null);
    setBoardContext(null);
    navigate("strategy");
    changeView("plan");
    if (typeof window !== "undefined") {
      window.history.replaceState(null, "", normalized.action === "trim" && normalized.held ? `#${TAX_COST_MAP_HASH}` : "#strategy");
    }
  }, [chatDrawerOpen, toggleChatDrawer, navigate, changeView, isDemoSession]);

  const mobileAskPrompt = selectedSymbol ? `Ask about ${selectedSymbol.symbol}…`
    : compareSyms ? `Ask about ${compareSyms.join(" vs. ")}…`
    : screen === "updates" ? "Ask about today…"
    : screen === "portfolio" ? (rightView === "positions" ? "Ask about your positions…" : "Ask about your portfolio…")
    : screen === "opportunities" ? "Ask about research…"
    : screen === "deploy" ? "Ask about deploying…"
    : screen === "strategy" ? "Ask about this mix…"
    : "Ask Dawo…";

  const openMobileAskDock = useCallback(() => {
    setMobileMoreOpen(false);
    setMobileActionsOpen(false);
    setMobileAskExpanded(true);
  }, []);

  const submitMobileAsk = useCallback((event?: React.FormEvent<HTMLFormElement>) => {
    event?.preventDefault();
    if (!mobileAskExpanded) {
      openMobileAskDock();
      return;
    }
    const text = mobileAskText.trim();
    if (!text || streaming) {
      mobileAskInputRef.current?.focus();
      return;
    }
    setMobileAskText("");
    setMobileAskExpanded(false);
    sendMessage(text, {
      screen,
      currentSymbol: selectedSymbol?.symbol ?? boardSymbol ?? activePlanAssistantContext?.symbol ?? undefined,
      decisionContext: decisionContextForSymbol(selectedSymbol?.symbol ?? boardSymbol),
    });
    trackEvent("chat_message_sent", { source: "mobile_inline_dock" });
    if (!chatDrawerOpen) toggleChatDrawer();
  }, [mobileAskExpanded, mobileAskText, streaming, sendMessage, screen, selectedSymbol?.symbol, boardSymbol, activePlanAssistantContext?.symbol, decisionContextForSymbol, chatDrawerOpen, toggleChatDrawer, openMobileAskDock]);

  const [brokerGateOpen, setBrokerGateOpen] = useState(false);
  const startBrokerRedirect = useCallback(async () => {
    setConnectError(null);
    try {
      const res = await snaptradeConnectUrl();
      if (res?.redirect_url) {
        trackEvent("connect_broker_redirect", { has_url: true });
        window.location.href = res.redirect_url;
      } else {
        trackEvent("connect_broker_failed", { reason: "no_redirect_url" });
        setConnectError("No redirect URL received. Please try again.");
      }
    } catch (e: any) {
      const msg = e?.message || "Failed to connect brokerage. Please sign out and sign in again.";
      trackEvent("connect_broker_failed", { error_message: String(msg).slice(0, 120) });
      setConnectError(msg);
    }
  }, []);
  // The trust screen sits between the click and the redirect (2026-09-10):
  // what Dawo sees, what it can never do, where the data goes.
  const handleConnectBroker = useCallback(() => {
    trackEvent("connect_broker_clicked", { is_demo: isDemoSession });
    connectWithTrust(() => { void startBrokerRedirect(); }, () => setBrokerGateOpen(true), email);
  }, [isDemoSession, startBrokerRedirect, email]);

  // MVP M2 — the OnboardingConvictionFlow is the PRIMARY onboarding ask. When
  // it's eligible/active for this (demo/sample) user, the older demo feedback
  // pulse would compete with it ("start here" vs "start here"). Suppress that
  // pulse while the conviction flow is live so exactly ONE onboarding ask shows.
  //
  // Mirrors the orchestrator's eligibility (OnboardingConvictionFlow): rd on +
  // an active backend session (demo OR a sample-loaded real account) + holdings
  // present + the once-flag not yet set. Flag-OFF (rd false) or already-
  // onboarded users → false → the existing demo onboarding renders byte-
  // identically. The `active` shape is the same expression passed to the flow.
  const onboardingConvictionActive =
    Array.isArray(enrichedHoldings) &&
    enrichedHoldings.length > 0 &&
    (isDemoSession ||
      (onboardingDone === false && isSampleHoldings(enrichedHoldings)));
  const shouldShowOnboardingConviction =
    onboardingConvictionActive &&
    screen !== "opportunities" &&
    !selectedSymbol &&
    !compareSyms;
  const onboardingConvictionEligible = (() => {
    if (!rd || !shouldShowOnboardingConviction) return false;
    try {
      const done =
        typeof window !== "undefined" &&
        localStorage.getItem(`dawo_first_conviction_done_${sessionUserId || "anon"}`) === "1";
      return !done;
    } catch {
      return true;
    }
  })();

  const canvasDefaultScreen = compareSyms ? (
    <CompareScreen
      symbols={compareSyms}
      onSymsChange={setCompareSet}
      onBack={handleCompareBack}
      onOpenSymbol={openSymbolFromCompare}
    />
  ) : selectedSymbol ? (
    <SymbolDetailScreen
      selection={selectedSymbol}
      onBack={handleSymbolBack}
      onRefresh={() => window.dispatchEvent(new Event("portfolio-imported"))}
      onAskDawo={(prompt) => {
        sendMessage(prompt, {
          screen: "research",
          currentSymbol: selectedSymbol.symbol,
          decisionContext: decisionContextForSymbol(selectedSymbol.symbol),
        });
        if (!copilotOpen) setCopilotOpen(true);
      }}
      onCompare={openCompare}
      onDecisionAction={openDecisionPath}
    />
  ) : (
    <>
      {/* Restored 2026-08-25 alongside the board branch. Mobile is screen-driven
          (desktop is rightView-driven), so without this the whole mobile content
          column was blank, not just the symbol brief. `markets` is not restored
          — that screen was retired and its component is gone. */}
      {screen === "strategy" && (
        <PlanScreen
          onOpenResearch={(sym, context) => openResearch(sym, context)}
          onUploadCSV={() => setShowCsvModal(true)}
          onConnectBroker={handleConnectBroker}
          onAskDawo={(prompt) => sendMessage(prompt, {
            screen: "strategy",
            currentSymbol: activePlanAssistantContext?.symbol ?? undefined,
            decisionContext: activePlanAssistantContext ?? undefined,
          })}
          onAssistantContextChange={setPlanAssistantContext}
        />
      )}
      {screen === "portfolio" && (
        <PortfolioScreen
          onOpenResearch={(sym, context) => openResearch(sym, context ?? { source: "holding" })}
          onOpenHoldingDetail={openHoldingDetail}
          onUploadCSV={() => setShowCsvModal(true)}
          onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
          onConnectBroker={handleConnectBroker}
          onAnalysisDataReady={handleAnalysisDataReady}
          onOpenTaxCostMap={openTaxCostMap}
          /* Positions = the holdings-only variant. On mobile "positions" is a
             view rather than a screen, so it keys off rightView. */
          holdingsOnly={rightView === "positions"}
        />
      )}
      {screen === "opportunities" && (
        <OpportunitiesScreen
          key={refreshKey}
          initialView={opportunitiesInitialView(rightView)}
          hideTabs={rightView === "saved"}
          onOpenResearch={(sym) => openResearch(sym, { source: "opportunity" })}
        />
      )}
      {screen === "updates" && (
        <UpdatesScreen onOpenResearch={(sym) => openResearch(sym, { source: "holding" })} />
      )}
      {screen === "deploy" && rd && (
        <DeployScreen initialAmount={deployInitialAmount} />
      )}
    </>
  );

  // 2026-06-16 — left nav rail replaces the desktop top header. Flag-gated
  // (NEXT_PUBLIC_LEFT_RAIL=0 falls back to the TopNav layout) for a reversible
  // rollout. When on, `.appLayout.hasRail` CSS hides TopNav on desktop and the
  // rail is hidden ≤768px (mobile keeps TopNav + the bottom tab bar).
  const leftRail = process.env.NEXT_PUBLIC_LEFT_RAIL !== "0";

  // Portfolio value / day-change — shown always-on atop the chat panel (desktop)
  // and in the mobile TopNav. MUST match the Today panel exactly, so prefer the
  // same backend portfolio_recap the morning brief renders; fall back to a
  // client estimate only until the recap loads (or when it's unavailable).
  const headerMetrics = (briefRecap && briefRecap.total_value > 0)
    ? {
        totalValue: briefRecap.total_value,
        dayChange: briefRecap.day_change,
        dayChangePct: briefRecap.day_change_pct,
        wtdChange: briefRecap.wtd_change ?? null,
        wtdChangePct: briefRecap.wtd_change_pct ?? null,
        marketContext: briefRecap.market_context ?? null,
        positionCount: briefRecap.position_count || enrichedHoldings.length || 0,
      }
    : (() => {
        const tv = analysisData.totalValue || enrichedHoldings.reduce((s: number, h: any) => s + (h.mkt_value || 0), 0);
        const dp = enrichedHoldings.reduce((s: number, h: any) => {
          const price = h.price || h.mkt_price || 0;
          const pct = h.day_change_pct || 0;
          const prev = pct !== 0 ? price / (1 + pct / 100) : price;
          return s + (price - prev) * (h.qty || 0);
        }, 0);
        const dpPct = tv > 0 ? (dp / (tv - dp)) * 100 : 0;
        const cnt = enrichedHoldings.length || analysisData.positions.length || 0;
        return { totalValue: tv, dayChange: dp, dayChangePct: dpPct, positionCount: cnt };
      })();

  return (
    <WatchlistProvider>
    <AnalysisRunsProvider>
    <div className={`appLayout${leftRail ? " hasRail" : ""}${MOBILE_CHAT_HOME ? " mobileChatHome" : ""}`}>
      {/* 2026-05-20 — Phase C.1 background-mode UX. The
          AnalysisCompletionToast renders once when a backgrounded LA
          run finishes (driven by AnalysisRunsProvider). The
          RunningAnalysesBadge inside TopNav surfaces in-flight runs
          so users see at a glance that their click is being worked
          on even after they navigate away. */}
      <AnalysisCompletionToast />
      {/* 2026-05-18 — beta reliability surfaces. HealthBeaconBanner pings
          /health every 60s and shows a top banner when the API is
          unreachable; FetchErrorToast shows a corner toast when
          fetchWithTimeout retries have been exhausted. Both are
          dispatched from lib/client.ts via Sentry breadcrumbs + custom
          window events so they're observable everywhere we fetch. */}
      <HealthBeaconBanner />
      <FetchErrorToast />
      <TopNav
        screen={screen}
        onNavigate={navigate}
        copilotOpen={copilotOpen}
        onToggleCopilot={() => setCopilotOpen((p) => !p)}
        onImportCsv={() => setShowCsvModal(true)}
        onConnectBroker={handleConnectBroker}
        onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
        onMobileMenu={MOBILE_CHAT_HOME ? () => setMobileMoreOpen(true) : undefined}
        onMobileHome={MOBILE_CHAT_HOME ? goChatHome : undefined}
        metrics={headerMetrics}
        rightView={rightView}
        onChangeView={changeView}
        boardSymbol={boardSymbol}
        onCloseBoard={closeBoard}
      />


      {/* 2026-05-17 — betaBanner retired. Three roles collapsed:
            - "BETA" indicator → users already know they're in beta;
              the DEMO badge in TopNav is sufficient state
            - "30-day Pro trial — no card required" → TrialBanner
              (below) already surfaces trial state contextually
            - "Send feedback →" → the floating FeedbackButton (FAB)
              covers this affordance from any screen */}

      <TrialBanner isDemoSession={isDemoSession} />

      <div className="appLayoutBody">
        {/* Left nav rail (desktop only; hidden ≤768px via CSS). Replaces the
            top header — primary nav + account/actions/notifications. */}
        {leftRail && !isMobileViewport && (
          <AppRail
            screen={screen}
            rightView={rightView}
            onNavigate={railNavigate}
            onChangeView={changeView}
            onNewChat={() => { newSession(); setShowSessions(false); }}
            onToggleSessions={() => setShowSessions((p) => !p)}
            sessionsOpen={showSessions}
            onGoHome={() => {
              setShowSessions(false);
              requestAnimationFrame(() => {
                (document.querySelector(".copilotInputArea textarea, .copilotInputArea input") as HTMLElement | null)?.focus();
              });
            }}
            onImportCsv={() => setShowCsvModal(true)}
            onConnectBroker={handleConnectBroker}
            onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
          />
        )}
        {/* Mobile content zone — full-screen, single column.
            Hidden on desktop via CSS; shows on ≤768px. */}
        <div
          className="mobileContentZone"
          ref={mobileContentZoneRef}
          aria-hidden={!isMobileViewport}
          inert={!isMobileViewport ? true : undefined}
          data-active-surface={isMobileViewport ? "mobile" : undefined}
        >
          {isMobileViewport ? canvasDefaultScreen : null}
        </div>

        {/* Terminal (left) — CopilotPanel, adjustable width. Hidden on mobile via CSS. */}
        <div className="desktopCopilotCol" style={{ width: copilotWidth }} data-testid="copilot-col">
          <div style={{ flex: 1, overflow: "hidden" }}>
            <CopilotPanel
            screen={screen}
            activeSymbol={boardSymbol ?? selectedSymbol?.symbol ?? null}
            onOpenResearch={openBoard}
            onNavigate={navigate}
            onClose={() => {}}
            initialShowSessions={false}
            showSessions={leftRail ? showSessions : undefined}
            onSetShowSessions={leftRail ? setShowSessions : undefined}
            metrics={leftRail ? headerMetrics : null}
            expanded={false}
            onToggleExpand={() => {}}
            onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
            onImportCsv={() => setShowCsvModal(true)}
            rightView={rightView}
            onChangeView={changeView}
            boardSymbol={boardSymbol}
            planAssistantContext={activePlanAssistantContext}
            onCloseBoard={closeBoard}
          />
          </div>
        </div>

        {/* Resize handle — desktop only */}
        <div className="resizeHandle" onMouseDown={handleResizeStart} />

        {/* View Panel (right half) — like Claude Code's right panel */}
        {!isMobileViewport && (
          <div
            className="desktopViewCol"
            data-active-surface="desktop"
          >
          <div
            ref={(node) => {
              desktopViewScrollRef.current = node;
              contentZoneRef.current = node;
            }}
            style={{ flex: 1, overflow: "auto" }}
          >
            {/* Single-focus working surface: a conversation-promoted (or
                user-opened) tool artifact takes over the right panel as the
                one thing being worked on. Explicit navigation clears it. */}
            {!focusArtifact && (<>
            {/* Shared sticky title header for the simple views. Today owns its
                own (it needs the refresh action); Portfolio/Positions fold the
                title into their sticky tab bar; board has its own back-bar.
                Under the redesign, the Idea Studio (ideas/sectors/saved) brings
                its own market-pulse header, so suppress the plain title there —
                IPOs keep theirs (still a separate tab in this phase). */}
            {(rightView === "ipo" || rightView === "themes" || rightView === "markets" || (!rd && (rightView === "ideas" || rightView === "sectors" || rightView === "saved"))) && (
              <ViewHeader title={viewTitle(rightView, boardSymbol)} />
            )}
            {/* Themes — comprehension discovery surface (research-not-advice). Its own
                working-surface view; self-contained (catalog → value-chain drill-in). */}
            {/* Idea Studio (Flow A) — one steerable field replacing the
                Ideas/Saved/Sectors segments under the flag. Reversible: drop
                the `rd &&` guard here and the `!rd &&` guards below to restore. */}
            {rightView === "updates" && (
              <UpdatesScreen onOpenResearch={openBoard} />
            )}
            {/* Ideas — one surface with its own segment row: stocks, themes,
                saved, sectors, macro, IPOs. Themes lives inside it rather than
                beside it, because "what themes are running" and "what names
                are interesting" are the same question asked two ways. */}
            {(rightView === "ideas" || rightView === "themes" || rightView === "saved"
              || rightView === "sectors" || rightView === "ipo" || rightView === "markets") && (
              <OpportunitiesScreen
                onOpenResearch={openBoard}
                initialView={opportunitiesInitialView(rightView)}
                hideTabs={rightView === "saved"}
              />
            )}
            {rightView === "plan" && (
              <PlanScreen
                onOpenResearch={openBoard}
                onUploadCSV={() => setShowCsvModal(true)}
                onConnectBroker={handleConnectBroker}
                onAskDawo={(prompt) => sendMessage(prompt, {
                  screen: "strategy",
                  currentSymbol: activePlanAssistantContext?.symbol ?? undefined,
                  decisionContext: activePlanAssistantContext ?? undefined,
                })}
                onAssistantContextChange={setPlanAssistantContext}
              />
            )}
            {rightView === "portfolio" && (
              <PortfolioScreen
                onOpenResearch={openBoard}
                onOpenHoldingDetail={openHoldingDetail}
                onUploadCSV={() => setShowCsvModal(true)}
                onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
                onConnectBroker={handleConnectBroker}
                onAnalysisDataReady={handleAnalysisDataReady}
                onOpenTaxCostMap={openTaxCostMap}
              />
            )}
            {rightView === "positions" && (
              <PortfolioScreen
                onOpenResearch={openBoard}
                onOpenHoldingDetail={openHoldingDetail}
                onUploadCSV={() => setShowCsvModal(true)}
                onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
                onConnectBroker={handleConnectBroker}
                onAnalysisDataReady={handleAnalysisDataReady}
                onOpenTaxCostMap={openTaxCostMap}
                holdingsOnly
              />
            )}
            {rightView === "sectors" && !rd && (
              <div style={{ padding: "12px 16px" }}>
              </div>
            )}
            {/* Macro Desk Track B — the dedicated Macro View → Deploy surface.
                Redesign-only mount: flag-off never reaches `deploy` (the route +
                nav entry are `rd`-gated), so flag-off output is byte-identical. */}
            {/* The chat trigger ("I have $X to deploy") threads its amount through
                the navigate channel → `deployInitialAmount` → here. */}
            {rightView === "deploy" && rd && (
              <DeployScreen initialAmount={deployInitialAmount} />
            )}
            {/* Macro Desk — the "Markets" READ front page (house macro view +
                regime sector playbook + sectors + collapsed indicators).
                Redesign-only mount: flag-off never reaches `markets` (the route
                + rail entry are `rd`-gated), so flag-off output is byte-identical.
                Deploy is folded in — the house view's CTA navigates to #deploy. */}
            {/* The brief itself. Restored 2026-08-25: this branch was removed
                with the experimental surfaces and nothing failed, because the
                placeholder below is guarded on `!boardSymbol` — so opening a
                symbol rendered an empty column rather than an error. Same
                class as the swallowed `<AppRail>`.
                `ResearchChecklist` is deliberately not restored with it; that
                one was cut on purpose and no longer exists. */}
            {rightView === "board" && boardSymbol && (
              <SymbolDetailScreen
                selection={{ symbol: boardSymbol, returnTo: { screen: "portfolio", scrollY: 0 }, context: boardContext }}
                onBack={closeBoard}
                onRefresh={() => window.dispatchEvent(new Event("portfolio-imported"))}
                onAskDawo={(prompt) => {
                  sendMessage(prompt);
                  if (!copilotOpen) setCopilotOpen(true);
                }}
                onCompare={openCompare}
                onDecisionAction={openDecisionPath}
              />
            )}
            {rightView === "board" && !boardSymbol && (
              <div style={{ padding: 20, color: "var(--muted)", fontSize: "0.82rem", textAlign: "center" }}>
                Click a symbol from Portfolio, Ideas, or the Terminal to open the research Board.
              </div>
            )}
            </>)}
          </div>
          </div>
        )}
      </div>

      {/* 2026-05-17 — Goal form rendered as a centered modal (matches the
          CSV import modal). The SlideOver wrapper retired since this is
          the only consumer left after symbol detail moved to the
          middle-panel overlay. */}
      {slideOver && slideOver.type === "goal_form" && (
        <GoalFormPanel onClose={() => {
          const onSave = slideOver.onSave;
          setSlideOver(null);
          onSave?.();
        }} />
      )}

      {/* CSV Upload Modal — rendered at top level, not inside SlideOver.
          Modal owns its own busy/result state; we just resolve the
          backend response back to it so it can show the success summary
          and we trigger downstream refreshes. */}
      {showCsvModal && (
        <CsvUploadModal
          busy={false}
          onUpload={async (file: File, mode?: string, accountId?: string | null, accountType?: string | null) => {
            const response = await portfolioImportCsv(file, accountId ?? undefined, mode, accountType ?? undefined);
            clearApiCache();
            window.dispatchEvent(new Event("portfolio-imported"));
            // 2026-05-17 — flag a "real" import so the sample-portfolio
            // banner (PortfolioScreen) hides itself.
            window.dispatchEvent(new Event("portfolio-real-imported"));
            return response;
          }}
          onClose={() => setShowCsvModal(false)}
          planTier={planTier || undefined}
          accounts={userAccounts}
          isDemoSession={isDemoSession}
        />
      )}

      {/* Phase D1 iteration 6 (2026-05-15) — Demo tour modal.
          Lifted to AppLayout so persistent tour controls can open the
          same surface. Action dispatch (open research / chat / analysis)
          also lives here so the modal stays a pure presentation
          component. */}
      {demoTourOpen && (
        <DemoTourModal
          onClose={() => {
            trackEvent("demo_tour_dismissed");
            setDemoTourOpen(false);
          }}
          onAction={(action: DemoIntroAction) => {
            trackEvent("demo_welcome_action_taken", { action });
            setDemoTourOpen(false);
            if (action === "research") {
              // Demo portfolio is deterministic; first holding is
              // AAPL. Fall back explicitly if holdings haven't
              // loaded yet (rare since banner only shows on Portfolio
              // screen which always loads holdings first).
              const firstSym = enrichedHoldings[0]?.symbol || "AAPL";
              openResearch(firstSym, { source: "holding" });
            } else if (action === "chat") {
              if (!copilotOpen) setCopilotOpen(true);
              sendMessage("Review this portfolio. What stands out?");
            } else if (action === "analysis") {
              navigate("analysis");
            }
            // Phase D2 — start the deeper contextual tour on the
            // chosen path. 1.2s delay so the destination feature has
            // time to render (research card loads, chat panel
            // expands, analysis screen mounts) before the tour stop
            // appears on top of it.
            setTimeout(() => {
              setTourState({ path: action, stepIndex: 0 });
              trackEvent("demo_tour_step_shown", {
                path: action,
                step: 0,
                key: TOUR_SCRIPTS[action][0]?.key,
              });
            }, 1200);
          }}
        />
      )}

      {/* Phase D2 (2026-05-15) — deeper contextual tour stop modal.
          Renders when the user is on a tour path after picking an
          entry-point action. Bottom-right anchored, doesn't block
          the underlying feature. */}
      {tourState && (() => {
        const path = tourState.path;
        const script = TOUR_SCRIPTS[path];
        const stop = script[tourState.stepIndex];
        if (!stop) return null;
        const pathLabel = path === "research" ? "Deep research"
          : path === "chat" ? "Ask Dawo"
          : "Analysis";
        return (
          <DemoTourStopModal
            stop={stop}
            stepNumber={tourState.stepIndex + 1}
            totalSteps={script.length}
            pathLabel={pathLabel}
            onClose={() => {
              trackEvent("demo_tour_step_action", {
                path,
                step: tourState.stepIndex,
                action: "close",
              });
              setTourState(null);
            }}
            onCta={(cta) => {
              trackEvent("demo_tour_step_action", {
                path,
                step: tourState.stepIndex,
                action: cta.nextAction,
                cta_label: cta.label,
              });
              if (cta.nextAction === "done") {
                setTourState(null);
                return;
              }
              if (cta.nextAction === "next") {
                // Advance within the same path; if no next stop,
                // treat as "done".
                const nextIdx = tourState.stepIndex + 1;
                if (nextIdx >= script.length) {
                  setTourState(null);
                  return;
                }
                setTourState({ path, stepIndex: nextIdx });
                trackEvent("demo_tour_step_shown", {
                  path,
                  step: nextIdx,
                  key: script[nextIdx]?.key,
                });
                return;
              }
              // Otherwise the CTA's nextAction is a sibling path —
              // bridge into that path (D4 cross-path pattern).
              const nextPath = cta.nextAction as TourPath;
              trackEvent("demo_tour_bridge_taken", {
                from: path,
                to: nextPath,
              });
              // Clear current tour, fire the destination action,
              // then start the new path's tour.
              setTourState(null);
              if (nextPath === "research") {
                const firstSym = enrichedHoldings[0]?.symbol || "AAPL";
                openResearch(firstSym, { source: "holding" });
              } else if (nextPath === "chat") {
                if (!copilotOpen) setCopilotOpen(true);
                sendMessage("Review this portfolio. What stands out?");
              } else if (nextPath === "analysis") {
                navigate("analysis");
              }
              setTimeout(() => {
                setTourState({ path: nextPath, stepIndex: 0 });
                trackEvent("demo_tour_step_shown", {
                  path: nextPath,
                  step: 0,
                  key: TOUR_SCRIPTS[nextPath][0]?.key,
                });
              }, 1200);
            }}
          />
        );
      })()}

      {/* BetaWelcomeModal retired — Pro trial now auto-activated during onboarding */}

      {/* FirstRunTour 3-step coachmark retired 2026-05-17.
          The new WelcomeCard at the top of PortfolioScreen captures
          orientation + first-actions in one inline surface. */}

      {/* MVP M2 — onboarding ends in ONE captured conviction. Active for a
          brand-new user with a sample/demo portfolio (both backend-authed, so
          the capture persists). Leads with the biggest open question, routes
          into the existing Brief (question-first), and on commit confirms +
          converts to connecting their own holdings. Flag-off / already-onboarded
          users: renders nothing. */}
      <OnboardingConvictionFlow
        userId={sessionUserId}
        // `active` (demo session → always a seeded demo portfolio, backend-
        // authed; real new user → only the client-side sample set) is computed
        // once as `onboardingConvictionActive` above and reused for the
        // competing-surface suppression, so the two stay in lockstep.
        active={shouldShowOnboardingConviction}
        holdings={enrichedHoldings}
        onOpenBrief={(sym) => openResearch(sym, { source: "onboarding" })}
        onImportPortfolio={() => setShowCsvModal(true)}
        onConnectBroker={handleConnectBroker}
      />

      <BrokerTrustGate open={brokerGateOpen} who={email} onClose={() => setBrokerGateOpen(false)}
                       onContinue={() => { setBrokerGateOpen(false); trackEvent("connect_broker_trust_continue", {}); void startBrokerRedirect(); }} />

      {/* Feedback Button (bottom-right) */}
      <FeedbackButton />
      {/* Pulse-check intercept — fires once, ~90s into the session (signed-in
          beta users; demo sessions self-skip internally). MVP M2: suppressed
          while the OnboardingConvictionFlow is the live onboarding ask so the
          two don't compete. Flag-off / already-onboarded →
          onboardingConvictionEligible is false → renders exactly as before. */}
      {!onboardingConvictionEligible && <DemoFeedbackIntercept />}

      {/* Mobile: Full-screen chat — renders as content replacement, not overlay.
          Its empty state reflects the screen it was opened from (via the "Ask
          Dawo" dock), so asking from Deploy/Markets/Portfolio shows that
          context's prompts. Lands on Today (updates) by default — the initial
          chat-home screen is "updates". */}
      <div className={`mobileChatScreen ${chatDrawerOpen ? "mobileChatScreenActive" : ""}`}>
        <CopilotPanel
          screen={screen}
          emptyScreenOverride={screen}
          activeSymbol={selectedSymbol?.symbol ?? null}
          onOpenResearch={(sym) => { openResearch(sym, { source: "copilot" }); if (chatDrawerOpen) toggleChatDrawer(); }}
          onNavigate={(s) => { navigate(s); toggleChatDrawer(); }}
          onClose={toggleChatDrawer}
          planAssistantContext={activePlanAssistantContext}
        />
      </div>

      {/* Mobile: Actions Drawer Overlay — Advisor-tier only */}
      {mobileActionsOpen && isAdvisor && (
        <div className="mobileActionsOverlay" onClick={(e) => { if (e.target === e.currentTarget) setMobileActionsOpen(false); }}>
          <div className="mobileActionsDrawer">
            <ActionsPanel
              positions={analysisData.positions}
              totalValue={analysisData.totalValue}
              attentionItems={analysisData.attentionItems}
              missingSectors={analysisData.missingSectors}
              collapsed={false}
              onToggle={() => setMobileActionsOpen(false)}
              dataLoaded={actionsDataLoaded}
              focusedSymbol={selectedSymbol?.symbol ?? null}
            />
          </div>
        </div>
      )}

      {/* Mobile: Three-dot bottom sheet — rendered OUTSIDE nav to avoid
          backdrop-filter containing block bug */}
      {mobileMoreOpen && (
        <>
          <div className="mobileMenuScrim" onClick={() => setMobileMoreOpen(false)} />
          <div className="mobileMenuSheet">
            <div className="mobileMenuSheetHandle" />
            {MOBILE_CHAT_HOME && (
              <>
                <div className="mobileMenuSheetBrand">
                  <span className="mobileMenuSheetWordmark rd-display">Dawo</span>
                  <span className="mobileMenuSheetTag">Your investment workspace</span>
                </div>
                <div className="mobileMenuSheetGroupLabel">Navigate</div>
                <button aria-current={rightView === "portfolio" || rightView === "positions" ? "page" : undefined} className={`mobileMenuSheetItem${rightView === "portfolio" || rightView === "positions" ? " mobileMenuSheetItemActive" : ""}`} onClick={() => { setMobileMoreOpen(false); railNavigate("portfolio"); if (chatDrawerOpen) toggleChatDrawer(); }}>
                  <Icon name="portfolio" size={18} strokeWidth={1.5} />
                  Portfolio
                </button>
                <button aria-current={rightView === "plan" ? "page" : undefined} className={`mobileMenuSheetItem${rightView === "plan" ? " mobileMenuSheetItemActive" : ""}`} onClick={() => { setMobileMoreOpen(false); railNavigate("strategy"); if (chatDrawerOpen) toggleChatDrawer(); }}>
                  <Icon name="plan" size={18} strokeWidth={1.5} />
                  {VIEW_TITLES.plan}
                </button>
                <button aria-current={rightView === "ideas" || rightView === "ipo" ? "page" : undefined} className={`mobileMenuSheetItem${rightView === "ideas" || rightView === "ipo" ? " mobileMenuSheetItemActive" : ""}`} onClick={() => { setMobileMoreOpen(false); railNavigate("opportunities"); if (chatDrawerOpen) toggleChatDrawer(); }}>
                  <Icon name="ideas" size={18} strokeWidth={1.5} />
                  {VIEW_TITLES.ideas}
                </button>
                <button aria-current={rightView === "saved" ? "page" : undefined} className={`mobileMenuSheetItem${rightView === "saved" ? " mobileMenuSheetItemActive" : ""}`} onClick={() => { setMobileMoreOpen(false); railNavigate("opportunities"); changeView("saved"); if (chatDrawerOpen) toggleChatDrawer(); }}>
                  <Icon name="watch" size={18} strokeWidth={1.5} />
                  {VIEW_TITLES.saved}
                </button>
                <div className="mobileMenuSheetDivider" />
                <div className="mobileMenuSheetGroupLabel">Workspace</div>
                <button className="mobileMenuSheetItem" onClick={goChatHome}>
                  <Icon name="newChat" size={18} strokeWidth={1.5} />
                  New chat
                </button>
                <div className="mobileMenuSheetDivider" />
              </>
            )}
            <div className="mobileMenuSheetGroupLabel">Tools</div>
            <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) }); }}>
              <Icon name="goal" size={18} strokeWidth={1.5} />
              Set target
            </button>
            <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); setShowCsvModal(true); }}>
              <Icon name="import" size={18} strokeWidth={1.5} />
              Import CSV
            </button>
            <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); handleConnectBroker(); }}>
              <Icon name="connect" size={18} strokeWidth={1.5} />
              Connect Broker
            </button>
            {isAdvisor && (
              <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); setMobileActionsOpen(true); chatDrawerOpen && toggleChatDrawer(); }}>
                <Icon name="actions" size={18} strokeWidth={1.5} />
                Actions
              </button>
            )}
            <a href="/settings" className="mobileMenuSheetItem" onClick={() => setMobileMoreOpen(false)}>
              <Icon name="settings" size={18} strokeWidth={1.5} />
              Settings
            </a>
            {MOBILE_CHAT_HOME && email && (
              <div className="mobileMenuSheetAccount">
                <span className="mobileMenuSheetAccountAvatar">{(email[0] || "D").toUpperCase()}</span>
                <span className="mobileMenuSheetAccountEmail">{email}</span>
                {isDemoSession ? (
                  <button
                    type="button"
                    className="mobileMenuSheetSignout"
                    onClick={() => {
                      setMobileMoreOpen(false);
                      endDemoSession();
                    }}
                  >Exit demo</button>
                ) : (
                  <button
                    type="button"
                    className="mobileMenuSheetSignout"
                    onClick={() => { setMobileMoreOpen(false); supabase.auth.signOut().then(() => window.location.reload()); }}
                  >Sign out</button>
                )}
              </div>
            )}
          </div>
        </>
      )}

      {/* Mobile (chat-home): persistent "Ask Dawo" dock — a page-level inline
          composer. Tapping it stays on the current surface; submitting opens the
          full chat with the sent message in flight. Hidden while chat is open
          because the full chat owns its composer then. */}
      {MOBILE_CHAT_HOME && !chatDrawerOpen && (
        <form
          className={`mobileAskDock ${mobileAskExpanded ? "mobileAskDockExpanded" : ""}`}
          aria-label="Ask Dawo"
          onSubmit={submitMobileAsk}
        >
          <Icon name="dawo" size={18} className="mobileAskDockIcon" />
          {mobileAskExpanded ? (
            <input
              ref={mobileAskInputRef}
              className="mobileAskDockInput"
              aria-label="Ask Dawo"
              placeholder={mobileAskPrompt}
              value={mobileAskText}
              onChange={(event) => setMobileAskText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  event.preventDefault();
                  setMobileAskText("");
                  setMobileAskExpanded(false);
                }
              }}
            />
          ) : (
            <button
              type="button"
              className="mobileAskDockPrompt"
              onClick={openMobileAskDock}
              aria-label={mobileAskPrompt}
            >
              <span className="mobileAskDockText">{mobileAskPrompt}</span>
            </button>
          )}
          {mobileAskExpanded && (
            <button
              type="button"
              className="mobileAskDockCancel"
              onClick={() => {
                setMobileAskText("");
                setMobileAskExpanded(false);
              }}
              aria-label="Close Ask Dawo"
            >
              x
            </button>
          )}
          <button
            type={mobileAskExpanded ? "submit" : "button"}
            className="mobileAskDockSend"
            aria-label={mobileAskExpanded ? "Send message" : "Start asking Dawo"}
            disabled={mobileAskExpanded && (!mobileAskText.trim() || streaming)}
            onClick={mobileAskExpanded ? undefined : openMobileAskDock}
          >
            <Icon name="send" size={15} />
          </button>
        </form>
      )}

      {/* Mobile: Bottom Tab Bar — Portfolio, Dawo, and More */}
      <nav className="mobileBottomBar">
        <button
          className={`mobileTab ${screen === "portfolio" && !chatDrawerOpen ? "mobileTabActive" : ""}`}
          onClick={() => {
            navigate("portfolio");
            changeView("portfolio"); // reset from Positions (holdings-only) view
            if (chatDrawerOpen) toggleChatDrawer();
            setMobileActionsOpen(false);
            setMobileMoreOpen(false);
          }}
        >
          <Icon name="portfolio" size={22} />
          <span className="rd-display">Portfolio</span>
        </button>
        <button
          className={`mobileTab mobileTabDawo ${chatDrawerOpen ? "mobileTabActive" : ""}`}
          onClick={() => { toggleChatDrawer(); setMobileActionsOpen(false); setMobileMoreOpen(false); }}
          aria-label={chatDrawerOpen ? "Close Dawo" : "Ask Dawo"}
        >
          <Icon name="dawo" size={22} />
          <span className="rd-display">Dawo</span>
        </button>
        <button
          className="mobileTab mobileTabMore"
          onClick={() => { setMobileMoreOpen(!mobileMoreOpen); setMobileActionsOpen(false); }}
          aria-label="More options"
        >
          <Icon name="moreVertical" size={22} />
        </button>
      </nav>
    </div>
    </AnalysisRunsProvider>
    </WatchlistProvider>
  );
}
