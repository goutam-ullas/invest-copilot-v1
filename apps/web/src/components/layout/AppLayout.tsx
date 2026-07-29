"use client";

import { useState, useCallback, useEffect, useRef } from "react";
import { useChat } from "@/providers/ChatProvider";
import { fetchMorningBrief } from "@/lib/client";
import type { MorningBrief } from "@/lib/types";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import { TopNav } from "./TopNav";
import { AppRail } from "./AppRail";
import { CopilotPanel } from "@/components/chat/CopilotPanel";
import { PortfolioScreen } from "@/components/screens/PortfolioScreen";
// 2026-06-14 — UpdatesScreen re-mounted as the de-gamified "Today" surface.
import { UpdatesScreen } from "@/components/screens/UpdatesScreen";
import { OpportunitiesScreen, type OppView } from "@/components/screens/OpportunitiesScreen";
import { ThemesSection } from "@/components/themes/ThemesSection";
import { TrackAlongDashboard } from "@/components/track-along/TrackAlongDashboard";
import { SlideOver } from "@/components/shared/SlideOver";
import { SymbolDetailScreen, type SymbolSelection } from "@/components/symbol/SymbolDetailScreen";
import { CanvasPanel } from "@/components/canvas/CanvasPanel";
import { PinStrip } from "@/components/canvas/PinStrip";
import type { ViewId } from "@/components/views/ViewSelector";
import { ViewHeader } from "@/components/views/ViewHeader";
import { viewTitle } from "@/components/views/viewTitles";
import { IdeasView } from "@/components/views/IdeasView";
import { SavedView } from "@/components/views/SavedView";
import { IdeaStudio } from "@/components/studio/IdeaStudio";
import { useRedesign } from "@/lib/useRedesign";
import { useEntrySource } from "@/lib/useEntrySource";
import { SectorScorecard } from "@/components/sectors/SectorScorecard";
import { SectorDetailPage } from "@/components/sectors/SectorDetailPage";
import { ResearchChecklist } from "@/components/board/ResearchChecklist";
import { MacroResearchPanel } from "@/components/research/MacroResearchPanel";
// 2026-06-27 — Macro Desk Track B: the dedicated "Macro View → Deploy" surface.
// useRedesign()-gated (mount + nav both guarded by `rd`) so flag-off is identical.
import { DeployScreen } from "@/components/deploy/DeployScreen";
import { MarketsScreen } from "@/components/markets/MarketsScreen";
import { IpoPanel } from "@/components/opportunities/IpoPanel";
import { GoalFormPanel } from "@/components/strategy/GoalFormPanel";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import { portfolioImportCsv, portfolioReview, portfolioPositions, portfolioXray, portfolioEnrichedHoldings, portfolioAccounts, snaptradeConnectUrl, clearApiCache } from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";
import { trackEvent } from "@/providers/PostHogProvider";
import { supabase } from "@/lib/supabase";
import { DemoWelcomeBanner } from "@/components/onboarding/DemoWelcomeBanner";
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
} from "@/lib/hashRoute";
import { CompareScreen } from "@/components/symbol/CompareScreen";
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

export function AppLayout() {
  // 2026-06-14 — Default landing is the "Today" surface, not Portfolio.
  // A specific hash (#portfolio, #symbol/…) is still honoured; only a
  // bare/empty hash falls through to Today.
  const _noInitialHash = typeof window !== "undefined" && (!window.location.hash || window.location.hash === "#");
  const _initialScreen: Screen = _noInitialHash ? "updates" : screenFromHash();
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
  // Guard: hash updates from in-app actions also fire hashchange. Without this,
  // the listener would clobber `selectedSymbol` with a fresh stub (losing
  // holdingData + context) every time we open a symbol.
  const suppressHashSyncRef = useRef<boolean>(false);
  const firstWowFiredRef = useRef(false); // M2.4 — once-per-session first-wow guard
  const { chatDrawerOpen, toggleChatDrawer, sendMessage, newSession } = useChat();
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
  // Phase D1 iteration 6 (2026-05-15) — demo tour modal state lifted
  // to AppLayout so both the one-shot DemoWelcomeBanner and the
  // persistent "?" button in TopNav can open the same modal.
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
    (_noInitialHash || _initialScreen === "updates") ? "updates" : "portfolio"
  );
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
  }, [rightView, prevView, panelDispatch]);

  // Switching a right-panel view tab is explicit navigation → drop focus.
  const changeView = useCallback((v: ViewId) => {
    panelDispatch({ action: "clear_focus" });
    setRightView(v);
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
  // Mobile: which Opportunities segment the drawer last navigated to. Each of
  // Ideas / Saved / IPOs / Sectors / Market backdrop is its own menu item
  // (the in-view segment tabs are hidden on mobile via hideTabs).
  const [mobileOppView, setMobileOppView] = useState<OppView>("ideas");
  const [mobileActionsOpen, setMobileActionsOpen] = useState(false);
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
        window.location.href = "/";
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
      return saved ? parseInt(saved) : Math.round(window.innerWidth * 0.50);
    }
    return 600;
  });

  // Phase D7 (2026-05-15) — first-mount default = 40% of viewport
  // when no user-saved width exists. Larger screens get a wider chat
  // panel proportionally; manually-resized users keep their saved
  // value (localStorage check inside the effect). Clamped to the
  // resize bounds (280-900) so it stays in usable range on extreme
  // viewports.
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (localStorage.getItem("dawo_copilot_width")) return;
    const target = Math.min(900, Math.max(280, Math.round(window.innerWidth * 0.4)));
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
    const onMove = (ev: MouseEvent) => {
      // Terminal is on the LEFT — dragging RIGHT increases width.
      const maxW = Math.round(window.innerWidth * 0.75);
      const newW = Math.max(300, Math.min(maxW, startW + (ev.clientX - startX)));
      setCopilotWidth(newW);
    };
    const onUp = () => {
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      localStorage.setItem("dawo_copilot_width", String(copilotWidth));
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
      const { screen: s, symbol: sym, compare: cmp } = parseHash();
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
        if (s) setScreen(s);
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
    // Macro Desk — mirror `#markets` (the READ front page) into the desktop
    // right-panel view too. rd-gated → flag-off never moves the desktop view.
    if (screen === "markets" && rd) {
      panelDispatch({ action: "clear_focus" });
      setRightView("markets");
    }
    // #portfolio deep-links / browser-nav (and initial load): mirror into the
    // desktop right-panel view too. Previously the mirror handled only
    // updates/deploy, so a hash nav from Today to #portfolio left the desktop
    // still showing Today until the rail was clicked. Functional updater so we
    // NEVER steal an open symbol board (rightView "board") or no-op a view
    // that's already "portfolio".
    if (screen === "portfolio") {
      setRightView(prev => (prev === "board" || prev === "portfolio") ? prev : "portfolio");
    }
    // Deploy wedge — drop any stashed chat-trigger amount once we leave the
    // deploy surface, so a later MANUAL visit (rail / #deploy deep-link) starts
    // clean instead of re-prefilling a stale figure.
    if (screen !== "deploy") {
      setDeployInitialAmount((prev) => (prev === undefined ? prev : undefined));
    }
  }, [screen, panelDispatch, rd]);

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
    } else if (targetScreen === "opportunities") {
      setScreen("opportunities");
    } else if (targetScreen === "deploy") {
      // Deploy wedge chat trigger — stash the amount so the DeployScreen mounts
      // open pre-filled, then route to #deploy. rd-gated end-to-end: the deploy
      // route/mounts only exist under the redesign, so flag-off never lands here.
      // Inlined nav (mirrors navigate("deploy")) — `navigate` is declared below
      // this effect, so we can't reference it here without a TDZ error.
      setDeployInitialAmount(typeof amount === "number" && amount > 0 ? amount : undefined);
      setSlideOver(null);
      setSelectedSymbol(null);
      setCompareSyms(null);
      setScreen("deploy");
      suppressHashSyncRef.current = true;
      window.location.hash = "deploy";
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
  }, [screen, pushSymbolHash, isDemoSession]);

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
    if (s === "portfolio") {
      history.replaceState(null, "", window.location.pathname);
    } else {
      suppressHashSyncRef.current = true;
      window.location.hash = s;
    }
  }, [screen, isDemoSession]);

  // C1 — personalized center-stage landing. A user with NO real connected
  // portfolio is a prosumer researcher: land them on the Research feed (the
  // front door) instead of Today. A connected user keeps Today/Portfolio (the
  // ACC wedge). "Connected" = has real, non-sample holdings, so a demo/sample
  // session is treated as unconnected and also lands on Research.
  // Guardrails: only on a BARE-hash landing (no explicit destination), only
  // once, only before the user navigates, and only after portfolio data loads.
  // Kill-switch: NEXT_PUBLIC_C1_RESEARCH_LANDING=0.
  const c1LandingDoneRef = useRef(false);
  const c1BareHashRef = useRef(_noInitialHash);
  useEffect(() => {
    if (c1LandingDoneRef.current) return;
    if (process.env.NEXT_PUBLIC_C1_RESEARCH_LANDING === "0") return;
    if (!actionsDataLoaded) return;            // wait for the portfolio load
    if (!c1BareHashRef.current) return;        // only bare-hash landings
    if (screen !== "updates" || boardSymbol) return;  // user hasn't navigated
    c1LandingDoneRef.current = true;
    const hasReal =
      (analysisData.positions?.length ?? 0) > 0 && !isSampleHoldings(enrichedHoldings);
    if (!hasReal) navigate("opportunities");
  }, [actionsDataLoaded, analysisData.positions, enrichedHoldings, screen, boardSymbol, navigate]);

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

  // Mobile drawer → an Opportunities segment (Ideas / Saved / IPOs / Sectors /
  // Market backdrop). Each is a top-level menu item; the in-view tab row is
  // hidden on mobile, so the segment is driven by `mobileOppView`.
  const goOpp = useCallback((v: OppView) => {
    setMobileMoreOpen(false);
    setMobileOppView(v);
    navigate("opportunities");
    if (chatDrawerOpen) toggleChatDrawer();
  }, [navigate, chatDrawerOpen, toggleChatDrawer]);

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

  // 2026-06-16 — the left rail's primary nav must drive BOTH surfaces: the
  // `screen` (mobile content zone + the #hash + the updates→view effect) AND
  // the desktop right panel, which is `rightView`-driven. navigate() alone
  // only moves `screen`, so the desktop view wouldn't change. Map screen→view.
  const railNavigate = useCallback((s: Screen) => {
    navigate(s);
    const v: ViewId | undefined =
      s === "updates" ? "updates" : s === "portfolio" ? "portfolio"
        : s === "opportunities" ? "ideas" : s === "deploy" ? "deploy"
        : s === "markets" ? "markets" : undefined;
    if (v) changeView(v);
  }, [navigate, changeView]);

  const handleConnectBroker = useCallback(async () => {
    setConnectError(null);
    trackEvent("connect_broker_clicked", { is_demo: isDemoSession });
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
  }, [isDemoSession]);

  // MVP M2 — the OnboardingConvictionFlow is the PRIMARY onboarding ask. When
  // it's eligible/active for this (demo/sample) user, the older demo-onboarding
  // surfaces — DemoWelcomeBanner + the ~90s DemoFeedbackIntercept pulse-check —
  // would compete with it ("start here" vs "start here"). Suppress them while
  // the conviction flow is live so exactly ONE onboarding ask shows.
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
  const onboardingConvictionEligible = (() => {
    if (!rd || !onboardingConvictionActive) return false;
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
        sendMessage(prompt);
        if (!copilotOpen) setCopilotOpen(true);
      }}
      onCompare={openCompare}
    />
  ) : (
    <>
      <DemoWelcomeBanner isDemo={isDemoSession && !onboardingConvictionEligible} onOpenTour={() => setDemoTourOpen(true)} />
      {screen === "portfolio" && (
        <PortfolioScreen
          onOpenResearch={openResearch}
          onOpenHoldingDetail={openHoldingDetail}
          onUploadCSV={() => setShowCsvModal(true)}
          onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
          onConnectBroker={handleConnectBroker}
          onAnalysisDataReady={handleAnalysisDataReady}
        />
      )}
      {screen === "opportunities" && (
        <OpportunitiesScreen key={refreshKey} onOpenResearch={openResearch} />
      )}
      {screen === "updates" && (
        <UpdatesScreen onOpenResearch={openResearch} />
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
        onOpenDemoTour={isDemoSession ? () => {
          trackEvent("demo_tour_reopened", { source: "topnav" });
          setDemoTourOpen(true);
        } : undefined}
        metrics={headerMetrics}
        rightView={rightView}
        onChangeView={changeView}
        boardSymbol={boardSymbol}
        onCloseBoard={() => { setBoardSymbol(null); setRightView(prevView); }}
      />

      {connectError && (
        <div style={{
          position: "fixed", top: 60, left: "50%", transform: "translateX(-50%)", zIndex: 9999,
          background: "rgba(239,68,68,0.95)", color: "#fff", padding: "10px 20px", borderRadius: 10,
          fontSize: "0.84rem", fontWeight: 500, maxWidth: 500, textAlign: "center",
          boxShadow: "0 4px 20px rgba(0,0,0,0.3)",
        }}>
          {connectError}
          <button onClick={() => setConnectError(null)} style={{
            marginLeft: 12, background: "var(--bg-inset)", border: "none", color: "#fff",
            borderRadius: 4, padding: "2px 8px", cursor: "pointer", fontSize: "0.78rem",
          }}>✕</button>
        </div>
      )}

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
        {leftRail && (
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
            onOpenDemoTour={isDemoSession ? () => {
              trackEvent("demo_tour_reopened", { source: "rail" });
              setDemoTourOpen(true);
            } : undefined}
          />
        )}
        {/* Mobile content zone — full-screen, single column.
            Hidden on desktop via CSS; shows on ≤768px. */}
        <div className="mobileContentZone">
          {compareSyms ? (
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
                sendMessage(prompt);
                if (!chatDrawerOpen) toggleChatDrawer();
              }}
              onCompare={openCompare}
            />
          ) : (
            <>
              <DemoWelcomeBanner isDemo={isDemoSession && !onboardingConvictionEligible} onOpenTour={() => setDemoTourOpen(true)} />
              {screen === "portfolio" && (
                <PortfolioScreen
                  onOpenResearch={(sym) => openResearch(sym, { source: "holding" })}
                  onOpenHoldingDetail={openHoldingDetail}
                  onUploadCSV={() => setShowCsvModal(true)}
                  onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
                  onConnectBroker={handleConnectBroker}
                  onAnalysisDataReady={handleAnalysisDataReady}
                  /* Positions = the holdings-only variant. On mobile, "positions"
                     is a view (not a screen), so the content zone keys it off
                     rightView, set by the Positions menu item below. */
                  holdingsOnly={rightView === "positions"}
                />
              )}
              {screen === "opportunities" && (
                <OpportunitiesScreen
                  key={refreshKey}
                  initialView={mobileOppView}
                  hideTabs
                  onOpenResearch={(sym) => openResearch(sym, { source: "opportunity" })}
                />
              )}
              {screen === "updates" && (
                <UpdatesScreen onOpenResearch={(sym) => openResearch(sym, { source: "holding" })} />
              )}
              {/* Macro Desk Track B (mobile content zone) — rd-gated like desktop.
                  The chat trigger ("I have $X to deploy") threads its amount
                  through the navigate channel → `deployInitialAmount` → here. */}
              {screen === "deploy" && rd && (
                <DeployScreen initialAmount={deployInitialAmount} />
              )}
              {/* Macro Desk — the "Markets" READ front page (mobile content zone),
                  rd-gated like desktop. */}
              {screen === "markets" && rd && (
                <MarketsScreen onNavigate={navigate} onOpenResearch={(sym) => openResearch(sym, { source: "opportunity" })} />
              )}
            </>
          )}
        </div>

        {/* Terminal (left) — CopilotPanel, adjustable width. Hidden on mobile via CSS. */}
        <div className="desktopCopilotCol" style={{ width: copilotWidth }}>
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
              onCloseBoard={() => { setBoardSymbol(null); setBoardContext(null); setRightView(prevView); setSelectedSymbol(null); }}
            />
          </div>
        </div>

        {/* Resize handle — desktop only */}
        <div className="resizeHandle" onMouseDown={handleResizeStart} />

        {/* View Panel (right half) — like Claude Code's right panel */}
        <div className="desktopViewCol">
          {/* Pinned artifacts strip — persistent above the panel content. */}
          <PinStrip />
          <div style={{ flex: 1, overflow: "auto" }}>
            {/* Single-focus working surface: a conversation-promoted (or
                user-opened) tool artifact takes over the right panel as the
                one thing being worked on. Explicit navigation clears it. */}
            {focusArtifact && (
              <div style={{ padding: "8px 12px" }}>
                {/* No onAskDawo here on purpose — the chat on the left IS the
                    conversation surface; a second input in the panel reads as
                    a confusing second chat. */}
                <CanvasPanel
                  panel={focusArtifact}
                  hideMinimize
                  pinned={pinnedArtifacts.some((p) => p.id === focusArtifact.id)}
                  onPin={() => {
                    if (pinnedArtifacts.some((p) => p.id === focusArtifact.id)) {
                      panelDispatch({ action: "unpin_artifact", id: focusArtifact.id });
                    } else {
                      panelDispatch({ action: "pin_artifact", panel: focusArtifact });
                    }
                  }}
                  onClose={() => panelDispatch({ action: "clear_focus" })}
                  onOpenResearch={openBoard}
                />
              </div>
            )}
            {!focusArtifact && (<>
            {/* Shared sticky title header for the simple views. Today owns its
                own (it needs the refresh action); Portfolio/Positions fold the
                title into their sticky tab bar; board has its own back-bar.
                Under the redesign, the Idea Studio (ideas/sectors/saved) brings
                its own market-pulse header, so suppress the plain title there —
                IPOs keep theirs (still a separate tab in this phase). */}
            {(rightView === "ipo" || rightView === "themes" || rightView === "trackAlong" || (!rd && (rightView === "ideas" || rightView === "sectors" || rightView === "saved"))) && (
              <ViewHeader title={viewTitle(rightView, boardSymbol)} />
            )}
            {/* Themes — comprehension discovery surface (research-not-advice). Its own
                working-surface view; self-contained (catalog → value-chain drill-in). */}
            {rightView === "themes" && (
              <div style={{ padding: "0 16px 16px" }}>
                <ThemesSection onOpenResearch={openBoard} />
              </div>
            )}
            {/* Track-Along — the quant-book verifiability + replication surface
                (research-not-advice). Shared <TrackAlongDashboard/> also renders the
                standalone /track-along page, so both stay identical. */}
            {rightView === "trackAlong" && (
              <div style={{ padding: "0 16px 16px" }}>
                <TrackAlongDashboard />
              </div>
            )}
            {/* Idea Studio (Flow A) — one steerable field replacing the
                Ideas/Saved/Sectors segments under the flag. Reversible: drop
                the `rd &&` guard here and the `!rd &&` guards below to restore. */}
            {rd && (rightView === "ideas" || rightView === "sectors" || rightView === "saved") && (
              <IdeaStudio
                onOpenSymbol={openBoard}
                onAskDawo={(prompt) => { sendMessage(prompt); if (!copilotOpen) setCopilotOpen(true); }}
                initialView={rightView as "ideas" | "sectors" | "saved"}
              />
            )}
            {rightView === "updates" && (
              <UpdatesScreen onOpenResearch={openBoard} />
            )}
            {rightView === "portfolio" && (
              <PortfolioScreen
                onOpenResearch={openBoard}
                onOpenHoldingDetail={openHoldingDetail}
                onUploadCSV={() => setShowCsvModal(true)}
                onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
                onConnectBroker={handleConnectBroker}
                onAnalysisDataReady={handleAnalysisDataReady}
              />
            )}
            {rightView === "ideas" && !rd && (
              <IdeasView onOpenSymbol={openBoard} />
            )}
            {rightView === "board" && boardSymbol && (
              <>
                <ResearchChecklist symbol={boardSymbol} onRunAnalysis={(prompt) => sendMessage(prompt)} />
                <SymbolDetailScreen
                  selection={{ symbol: boardSymbol, returnTo: { screen: "portfolio", scrollY: 0 }, context: boardContext }}
                  onBack={() => { setBoardSymbol(null); setBoardContext(null); setRightView(prevView); }}
                  onRefresh={() => window.dispatchEvent(new Event("portfolio-imported"))}
                  onAskDawo={(prompt) => sendMessage(prompt)}
                />
              </>
            )}
            {rightView === "positions" && (
              <PortfolioScreen
                onOpenResearch={openBoard}
                onOpenHoldingDetail={openHoldingDetail}
                onUploadCSV={() => setShowCsvModal(true)}
                onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
                onConnectBroker={handleConnectBroker}
                onAnalysisDataReady={handleAnalysisDataReady}
                holdingsOnly
              />
            )}
            {rightView === "sectors" && !rd && (
              <div style={{ padding: "12px 16px" }}>
                {selectedSector ? (
                  <SectorDetailPage
                    sector={selectedSector}
                    onBack={() => setSelectedSector(null)}
                    onOpenResearch={openBoard}
                  />
                ) : (
                  <>
                    {/* The "Markets" ViewHeader titles this view. The sector
                        scorecard leads; the macro panel below now pulls the
                        sector reads + portfolio macro exposure up near the top
                        (each self-headed), so no wrapper sub-labels are needed. */}
                    <div style={{ marginBottom: 16 }}>
                      <SectorScorecard onSelectSector={(s) => setSelectedSector(s)} />
                    </div>
                    <MacroResearchPanel />
                  </>
                )}
              </div>
            )}
            {rightView === "ipo" && (
              <IpoPanel onOpenResearch={openBoard} />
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
            {rightView === "markets" && rd && (
              <MarketsScreen onNavigate={navigate} onOpenResearch={openBoard} />
            )}
            {rightView === "saved" && !rd && (
              <SavedView onOpenSymbol={openBoard} />
            )}
            {rightView === "board" && !boardSymbol && (
              <div style={{ padding: 20, color: "var(--muted)", fontSize: "0.82rem", textAlign: "center" }}>
                Click a symbol from Portfolio, Ideas, or the Terminal to open the research Board.
              </div>
            )}
            </>)}
          </div>
        </div>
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
          Lifted to AppLayout so both the one-shot welcome banner and
          the persistent "?" button in TopNav can open the same
          surface. Action dispatch (open research / chat / analysis)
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
        active={onboardingConvictionActive}
        holdings={enrichedHoldings}
        onOpenBrief={(sym) => openResearch(sym, { source: "onboarding" })}
        onImportPortfolio={() => setShowCsvModal(true)}
        onConnectBroker={handleConnectBroker}
      />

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
                  <span className="mobileMenuSheetTag">Research, not advice</span>
                </div>
                <button className="mobileMenuSheetItem" onClick={goChatHome}>
                  <Icon name="newChat" size={18} strokeWidth={1.5} />
                  New chat
                </button>
                <div className="mobileMenuSheetDivider" />
                <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); navigate("updates"); if (chatDrawerOpen) toggleChatDrawer(); }}>
                  <Icon name="today" size={18} strokeWidth={1.5} />
                  Today
                </button>
                <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); navigate("portfolio"); changeView("portfolio"); if (chatDrawerOpen) toggleChatDrawer(); }}>
                  <Icon name="portfolio" size={18} strokeWidth={1.5} />
                  Portfolio
                </button>
                <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); navigate("portfolio"); changeView("positions"); if (chatDrawerOpen) toggleChatDrawer(); }}>
                  <Icon name="positions" size={18} strokeWidth={1.5} />
                  Positions
                </button>
                {/* Macro Desk (rd): Deploy (the activation wedge, lead it) —
                    Markets (the READ front page) is demoted to last (after IPOs,
                    below) to mirror the desktop rail order. Both replace the old
                    Sectors + Market backdrop items (below), which fold into
                    Markets under the redesign. */}
                {rd && (
                  <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); navigate("deploy"); if (chatDrawerOpen) toggleChatDrawer(); }}>
                    <Icon name="deploy" size={18} strokeWidth={1.5} />
                    Deploy
                  </button>
                )}
                <button className="mobileMenuSheetItem" onClick={() => goOpp("ideas")}>
                  <Icon name="ideas" size={18} strokeWidth={1.5} />
                  Ideas
                </button>
                <button className="mobileMenuSheetItem" onClick={() => goOpp("saved")}>
                  <Icon name="saved" size={18} strokeWidth={1.5} />
                  Saved
                </button>
                <button className="mobileMenuSheetItem" onClick={() => goOpp("ipo")}>
                  <Icon name="ipo" size={18} strokeWidth={1.5} />
                  IPOs
                </button>
                {/* Markets — demoted to last (after IPOs), mirrors desktop rail. */}
                {rd && (
                  <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); navigate("markets"); if (chatDrawerOpen) toggleChatDrawer(); }}>
                    <Icon name="markets" size={18} strokeWidth={1.5} />
                    Markets
                  </button>
                )}
                {/* Flag-off only: under the redesign these fold into Markets (above). */}
                {!rd && (
                  <>
                    <button className="mobileMenuSheetItem" onClick={() => goOpp("sectors")}>
                      <Icon name="sectors" size={18} strokeWidth={1.5} />
                      Sectors
                    </button>
                    <button className="mobileMenuSheetItem" onClick={() => goOpp("macro")}>
                      <Icon name="macro" size={18} strokeWidth={1.5} />
                      Market backdrop
                    </button>
                  </>
                )}
                <div className="mobileMenuSheetDivider" />
              </>
            )}
            <button className="mobileMenuSheetItem" onClick={() => { setMobileMoreOpen(false); setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) }); }}>
              <Icon name="goal" size={18} strokeWidth={1.5} />
              Set Goal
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
                {!isDemoSession && (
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

      {/* Mobile (chat-home): persistent "Ask Dawo" dock — the conversational
          front door on every content screen. Under MOBILE_CHAT_HOME the chat is
          the landing and the bottom tab bar is hidden, so content screens have
          no composer; this slim pill restores it (in context) + reopens the
          chat and focuses its composer. Hidden while the chat is open (its own
          composer shows) and during symbol/compare overlays. */}
      {MOBILE_CHAT_HOME && !chatDrawerOpen && !selectedSymbol && !compareSyms && (
        <button
          type="button"
          className="mobileAskDock"
          aria-label="Ask Dawo"
          onClick={() => { toggleChatDrawer(); setTimeout(() => window.dispatchEvent(new Event("dawo-focus-composer")), 70); }}
        >
          <Icon name="dawo" size={18} className="mobileAskDockIcon" />
          <span className="mobileAskDockText">
            {screen === "updates" ? "Ask about today…"
              : screen === "portfolio" ? (rightView === "positions" ? "Ask about your positions…" : "Ask about your portfolio…")
              : screen === "opportunities" ? "Ask about ideas…"
              : screen === "deploy" ? "Ask about deploying…"
              : screen === "markets" ? "Ask about the market…"
              : "Ask Dawo…"}
          </span>
          <span className="mobileAskDockSend" aria-hidden>
            <Icon name="send" size={15} />
          </span>
        </button>
      )}

      {/* Mobile: Bottom Tab Bar — 3 tabs + three-dot */}
      <nav className="mobileBottomBar">
        <button
          className={`mobileTab ${screen === "updates" && !chatDrawerOpen ? "mobileTabActive" : ""}`}
          onClick={() => {
            navigate("updates");
            if (chatDrawerOpen) toggleChatDrawer();
            setMobileActionsOpen(false);
            setMobileMoreOpen(false);
          }}
        >
          <Icon name="today" size={22} />
          <span className="rd-display">Today</span>
        </button>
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
          className={`mobileTab ${screen === "opportunities" && !chatDrawerOpen ? "mobileTabActive" : ""}`}
          onClick={() => {
            setMobileOppView("ideas");
            navigate("opportunities");
            if (chatDrawerOpen) toggleChatDrawer();
            setMobileActionsOpen(false);
            setMobileMoreOpen(false);
          }}
        >
          <Icon name="ideas" size={22} />
          <span className="rd-display">Ideas</span>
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
