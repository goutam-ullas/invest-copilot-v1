"use client";

import { useState, useCallback, useEffect, useRef } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopNav } from "./TopNav";
import { CopilotPanel } from "@/components/chat/CopilotPanel";
import { PortfolioScreen } from "@/components/screens/PortfolioScreen";
import { ResearchScreen } from "@/components/screens/ResearchScreen";
import { UpdatesScreen } from "@/components/screens/UpdatesScreen";
import { OpportunitiesScreen } from "@/components/screens/OpportunitiesScreen";
import { SlideOver } from "@/components/shared/SlideOver";
import { SymbolDetailScreen, type SymbolSelection } from "@/components/symbol/SymbolDetailScreen";
import { GoalFormPanel } from "@/components/strategy/GoalFormPanel";
import type { ResearchContext } from "@/components/opportunities/OpportunityCard";
import CsvUploadModal from "@/app/portfolio/CsvUploadModal";
import { portfolioImportCsv, portfolioReview, portfolioPositions, portfolioXray, portfolioEnrichedHoldings, portfolioAccounts, snaptradeConnectUrl, clearApiCache } from "@/lib/client";
import { useAuth } from "@/providers/AuthProvider";
import { trackEvent } from "@/providers/PostHogProvider";
import { DemoWelcomeBanner } from "@/components/onboarding/DemoWelcomeBanner";
import { DemoTourModal, type DemoIntroAction } from "@/components/onboarding/DemoTourModal";
import { DemoTourStopModal } from "@/components/onboarding/DemoTourStopModal";
import { TOUR_SCRIPTS, type TourPath } from "@/components/onboarding/tourScripts";
import { ActionsPanel } from "@/components/actions/ActionsPanel";
import { FeedbackButton } from "@/components/feedback/FeedbackButton";
import { FetchErrorToast } from "@/components/shared/FetchErrorToast";
import { HealthBeaconBanner } from "@/components/shared/HealthBeaconBanner";
import { DemoFeedbackIntercept } from "@/components/feedback/DemoFeedbackIntercept";
import { TrialBanner } from "@/components/billing/TrialBanner";
import {
  parseHash,
  screenFromHash,
  symbolFromHash,
  buildSymbolHash,
  type Screen as HashScreen,
} from "@/lib/hashRoute";
// BetaWelcomeModal retired — Pro trial now auto-activated during onboarding

export type Screen = HashScreen;
// SlideOver no longer hosts symbol detail — that migrated to the middle-panel
// overlay (see `selectedSymbol` state). SlideOver remains for Goal form only.
export type SlideOverContent =
  | { type: "csv_import" }
  | { type: "goal_form"; onSave?: () => void }
  | null;

export function AppLayout() {
  const [screen, setScreen] = useState<Screen>(screenFromHash);

  // 2026-05-18 — landing rule: on first mount, if the user has unviewed
  // insights AND no explicit hash is set, route to #updates instead of
  // the portfolio default. Best-effort; failures fall back to the
  // current default.
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (window.location.hash) return;          // honor explicit hash
    if (screen !== "portfolio") return;        // already non-default
    let cancelled = false;
    (async () => {
      try {
        const { getInsightsUnreadCount } = await import("@/lib/client");
        const res = await getInsightsUnreadCount();
        if (!cancelled && res && (res.count || 0) > 0) {
          window.location.hash = "updates";
        }
      } catch { /* ignore — keep portfolio default */ }
    })();
    return () => { cancelled = true; };
    // Empty dep array — runs once at mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
  const contentZoneRef = useRef<HTMLElement | null>(null);
  // Guard: hash updates from in-app actions also fire hashchange. Without this,
  // the listener would clobber `selectedSymbol` with a fresh stub (losing
  // holdingData + context) every time we open a symbol.
  const suppressHashSyncRef = useRef<boolean>(false);
  const { chatDrawerOpen, toggleChatDrawer, sendMessage } = useChat();
  const { planTier, isDemoSession, endDemoSession } = useAuth();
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
  const [showCsvModal, setShowCsvModal] = useState(false);
  const [connectError, setConnectError] = useState<string | null>(null);
  const [headerCollapsed, setHeaderCollapsed] = useState(false);
  const [mobileMoreOpen, setMobileMoreOpen] = useState(false);
  const [mobileActionsOpen, setMobileActionsOpen] = useState(false);
  // 2026-05-18 — Updates unread badge for the mobile bottom-bar tab.
  // Polls /advisor/insights/unread-count every 60s; also listens for
  // the `dawo:insight-viewed` event so the badge decrements optimistically
  // when the user scrolls a card into view.
  const [mobileUnreadCount, setMobileUnreadCount] = useState<number>(0);
  useEffect(() => {
    if (typeof window === "undefined") return;
    let cancelled = false;
    const tick = async () => {
      try {
        const { getInsightsUnreadCount } = await import("@/lib/client");
        const r = await getInsightsUnreadCount();
        if (!cancelled && r) setMobileUnreadCount(r.count || 0);
      } catch { /* best-effort */ }
    };
    tick();
    const t = setInterval(tick, 60_000);
    const onViewed = () => setMobileUnreadCount((c) => Math.max(0, c - 1));
    window.addEventListener("dawo:insight-viewed", onViewed);
    return () => {
      cancelled = true;
      clearInterval(t);
      window.removeEventListener("dawo:insight-viewed", onViewed);
    };
  }, []);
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
  const [enrichedHoldings, setEnrichedHoldings] = useState<any[]>([]);
  const [headerLoading, setHeaderLoading] = useState(true);
  const [copilotWidth, setCopilotWidth] = useState(() => {
    // Phase D7 (2026-05-15) — server-safe lazy default. Real default
    // computed in the useEffect below (window.innerWidth * 0.4)
    // because that requires browser dimensions. The 400 here is just
    // the initial SSR-safe value that prevents a hydration mismatch
    // before the effect runs.
    if (typeof window !== "undefined") {
      const saved = localStorage.getItem("dawo_copilot_width");
      return saved ? parseInt(saved) : 400;
    }
    return 400;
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
      // Phase D7 — bumped upper bound 700 → 900 so users on large
      // displays can drag wider if they want. The 40%-of-viewport
      // default already exceeds 700 on screens wider than 1750px,
      // and the resize clamp needs to allow at least that much.
      const newW = Math.max(280, Math.min(900, startW + (ev.clientX - startX)));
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

  // Sync hash → state on popstate (browser back/forward) + on in-app hash pushes.
  // Symbol hashes (#symbol/AAPL) drive selectedSymbol; screen hashes drive screen.
  useEffect(() => {
    const onHash = () => {
      if (suppressHashSyncRef.current) {
        suppressHashSyncRef.current = false;
        return;
      }
      const { screen: s, symbol: sym } = parseHash();
      // Phase 7.32 — unknown hash (e.g. `#cite-3-ADBE` from a citation
      // footnote click, or any other in-page anchor): `parseHash`
      // signals unroutable via `screen:null + symbol:null`. Do nothing —
      // the user's current screen / symbol-detail state stays intact
      // and the browser's native scroll-to-id behaviour handles the
      // anchor. Prior behaviour fell through to portfolio and closed
      // the symbol overlay on every citation click.
      if (s === null && sym === null) return;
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

  const pushSymbolHash = useCallback((symbol: string) => {
    // Push so browser Back pops us out of the detail view. Suppress the
    // hashchange listener for this single event (we've already updated state).
    const target = `#${buildSymbolHash(symbol)}`;
    if (window.location.hash === target) return;
    suppressHashSyncRef.current = true;
    window.location.hash = target;
  }, []);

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

  const openHoldingDetail = useCallback((symbol: string, holdingData?: any) => {
    const scrollY = contentZoneRef.current?.scrollTop ?? 0;
    setSelectedSymbol({
      symbol,
      holdingData: holdingData ?? null,
      context: null,
      returnTo: { screen, scrollY },
    });
    pushSymbolHash(symbol);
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

  const navigate = useCallback((s: Screen) => {
    // Phase Q-PostHog (2026-05-15) — screen_changed lets us measure
    // session depth + which tabs users actually use vs ignore.
    if (s !== screen) {
      trackEvent("screen_changed", { to: s, from: screen, is_demo: isDemoSession });
    }
    setScreen(s);
    setSlideOver(null);
    setSelectedSymbol(null);
    if (s === "portfolio") {
      history.replaceState(null, "", window.location.pathname);
    } else {
      suppressHashSyncRef.current = true;
      window.location.hash = s;
    }
  }, [screen, isDemoSession]);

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

  return (
    <div className="appLayout">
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
        onOpenDemoTour={isDemoSession ? () => {
          trackEvent("demo_tour_reopened", { source: "topnav" });
          setDemoTourOpen(true);
        } : undefined}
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
            marginLeft: 12, background: "rgba(255,255,255,0.2)", border: "none", color: "#fff",
            borderRadius: 4, padding: "2px 8px", cursor: "pointer", fontSize: "0.78rem",
          }}>✕</button>
        </div>
      )}

      {isDemoSession && (
        <div className="demoBanner">
          <span className="demoBannerText">
            You&apos;re exploring sample data&ensp;·&ensp;Sign up to analyze your real portfolio (Esc to exit)
          </span>
          <a href="/login" onClick={() => endDemoSession()} className="demoBannerBtn">Sign up free</a>
          <a href="/login?plan=pro" onClick={() => endDemoSession()} className="demoBannerBtnPro">Start 30-day Pro trial</a>
          {/* 2026-05-15 — demo users had the LEAST obvious feedback path
              (icon-only FAB tucked in the corner) while signed-in beta
              users got an explicit "Send feedback →" link. Mirror that
              affordance here. */}
          <a
            href="/contact"
            onClick={() => trackEvent("feedback_link_clicked", { source: "demo_banner", is_demo: true })}
            className="demoBannerLink"
          >
            Send feedback →
          </a>
          <button onClick={() => { endDemoSession(); window.location.href = "/"; }} className="demoBannerExit">✕ Exit demo</button>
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
        {/* Ask Dawo Panel — LEFT side on all tabs */}
        {copilotOpen ? (
          <>
            <aside className="copilotZone" data-tour="copilot" style={copilotExpanded ? { flex: 1 } : { width: copilotWidth }}>
              <CopilotPanel
                screen={screen}
                onOpenResearch={openResearch}
                onNavigate={navigate}
                onClose={() => { setCopilotOpen(false); setShowAllConvos(false); setCopilotExpanded(false); }}
                initialShowSessions={showAllConvos}
                expanded={copilotExpanded}
                onToggleExpand={() => setCopilotExpanded((p) => !p)}
                onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
                onImportCsv={() => setShowCsvModal(true)}
              />
            </aside>
            {!copilotExpanded && <div className="resizeHandle" onMouseDown={handleResizeStart} />}
          </>
        ) : (
          <div className="copilotCollapsed">
            <button className="copilotCollapsedBtn" onClick={() => { setShowAllConvos(false); setCopilotOpen(true); }} title="Open Ask Dawo">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polyline points="9 18 15 12 9 6" /></svg>
            </button>
            <button className="copilotCollapsedBtn" onClick={() => { setShowAllConvos(true); setCopilotOpen(true); }} title="All conversations">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><line x1="9" y1="10" x2="15" y2="10"/></svg>
            </button>
            <button className="copilotCollapsedBtn" onClick={() => { setCopilotOpen(true); }} title="New conversation">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
            </button>
          </div>
        )}

        {/* Content Zone */}
        <main
          className={`contentZone${selectedSymbol ? " contentZoneSymbol" : ""}`}
          ref={contentZoneRef}
          style={copilotExpanded ? { display: "none" } : undefined}
        >
          {selectedSymbol ? (
            <SymbolDetailScreen
              selection={selectedSymbol}
              onBack={handleSymbolBack}
              onRefresh={() => window.dispatchEvent(new Event("portfolio-imported"))}
              onAskDawo={(prompt) => {
                sendMessage(prompt);
                if (!copilotOpen) setCopilotOpen(true);
              }}
            />
          ) : (
            <>
          {/* Phase D1 (2026-05-15) — demo welcome banner. Renders only
              on a fresh demo session (no `dawo_demo_welcomed` flag).
              Iteration 6: banner only opens the shared tour modal;
              the modal itself + its action dispatch live below at
              AppLayout level so the TopNav "?" button can reuse the
              same surface. */}
          <DemoWelcomeBanner
            isDemo={isDemoSession}
            onOpenTour={() => setDemoTourOpen(true)}
          />

          {/* Persistent header metrics — inside content zone only */}
          {(() => {
            const tv = analysisData.totalValue || enrichedHoldings.reduce((s: number, h: any) => s + (h.mkt_value || 0), 0);
            const dp = enrichedHoldings.reduce((s: number, h: any) => {
              const price = h.price || h.mkt_price || 0;
              const pct = h.day_change_pct || 0;
              const prev = pct !== 0 ? price / (1 + pct / 100) : price;
              return s + (price - prev) * (h.qty || 0);
            }, 0);
            const dpPct = tv > 0 ? (dp / (tv - dp)) * 100 : 0;
            const pnl = enrichedHoldings.reduce((s: number, h: any) => s + (h.unrealized_pnl || 0), 0);
            const pnlPct = tv > Math.abs(pnl) ? (pnl / (tv - pnl)) * 100 : 0;
            const cnt = enrichedHoldings.length || analysisData.positions.length || 0;
            return (
              <div className={`persistentHeader ${headerCollapsed ? "persistentHeaderCollapsed" : ""}`}>
                {headerCollapsed ? (
                  <div className="headerCollapsedRow">
                    <span className="headerCollapsedValue">{headerLoading ? "—" : tv > 0 ? `$${tv.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : "—"}</span>
                    <span className={dp >= 0 ? "positive" : "negative"} style={{ fontSize: "0.82rem" }}>
                      {/* Phase 7.52 — match fmtPct dynamic precision: bump to 2
                          decimals when |pct| < 0.1 so a meaningful loss like
                          -$98M on $276B doesn't read as "-0.0%". */}
                      {headerLoading ? "" : <>{dp >= 0 ? "+" : ""}{dp.toLocaleString(undefined, { maximumFractionDigits: 0 })} ({dpPct >= 0 ? "+" : ""}{dpPct.toFixed(dpPct !== 0 && Math.abs(dpPct) < 0.1 ? 2 : 1)}%)</>}
                    </span>
                  </div>
                ) : (
                  <div className="holdingsMetrics">
                    <div className="holdingsMetric">
                      <span className="holdingsMetricLabel">Total Value</span>
                      <span className="holdingsMetricValue">{headerLoading ? "—" : tv > 0 ? `$${tv.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : "—"}</span>
                    </div>
                    <div className="holdingsMetric">
                      <span className="holdingsMetricLabel">Day Change</span>
                      <span className={`holdingsMetricValue ${dp >= 0 ? "positive" : "negative"}`}>
                        {/* Phase 7.52 — see precision comment in collapsed view above. */}
                        {headerLoading ? "—" : <>{dp >= 0 ? "+" : ""}{dp.toLocaleString(undefined, { maximumFractionDigits: 0 })} ({dpPct >= 0 ? "+" : ""}{dpPct.toFixed(dpPct !== 0 && Math.abs(dpPct) < 0.1 ? 2 : 1)}%)</>}
                      </span>
                    </div>
                    <div className="holdingsMetric">
                      <span className="holdingsMetricLabel">Unrealized P&L</span>
                      <span className={`holdingsMetricValue ${pnl >= 0 ? "positive" : "negative"}`}>
                        {headerLoading ? "—" : <>{pnl >= 0 ? "+$" : "-$"}{Math.abs(pnl).toLocaleString(undefined, { maximumFractionDigits: 0 })} ({pnlPct >= 0 ? "+" : ""}{pnlPct.toFixed(1)}%)</>}
                      </span>
                    </div>
                    <div className="holdingsMetric">
                      <span className="holdingsMetricLabel">Positions</span>
                      <span className="holdingsMetricValue">{headerLoading ? "—" : cnt || "—"}</span>
                    </div>
                  </div>
                )}
                <button className="headerCollapseBtn" onClick={() => setHeaderCollapsed(p => !p)} title={headerCollapsed ? "Expand metrics" : "Collapse metrics"}>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    {headerCollapsed ? <polyline points="6 9 12 15 18 9" /> : <polyline points="18 15 12 9 6 15" />}
                  </svg>
                </button>
              </div>
            );
          })()}
          {screen === "updates" && (
            <UpdatesScreen onOpenResearch={openResearch} />
          )}
          {screen === "portfolio" && (
            <PortfolioScreen
              key={refreshKey}
              onOpenResearch={openResearch}
              onOpenHoldingDetail={openHoldingDetail}
              onUploadCSV={() => setShowCsvModal(true)}
              onSetGoal={() => setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) })}
              onConnectBroker={handleConnectBroker}
              // 2026-05-19 — Portfolio + Analysis merged. Portfolio now
              // mounts AnalysisTerminal embedded internally and threads
              // this callback through to it, so ActionsPanel's data feed
              // (positions / totalValue / attentionItems / missingSectors)
              // still flows through the same contract.
              onAnalysisDataReady={handleAnalysisDataReady}
            />
          )}
          {screen === "research" && (
            <ResearchScreen key={refreshKey} onOpenResearch={openResearch} />
          )}
          {screen === "opportunities" && (
            <OpportunitiesScreen key={refreshKey} onOpenResearch={openResearch} />
          )}
            </>
          )}
        </main>

        {/* Actions Panel — RIGHT side, all tabs (collapsed by default).
            Advisor-tier only: the panel is the home for action-verb /
            personalized-recommendation surfaces. Center content widens to
            fill the slot when hidden. */}
        {!copilotExpanded && isAdvisor && (
          <>
            {actionsOpen && <div className="resizeHandle" onMouseDown={handleActionsResizeStart} />}
            <div style={actionsOpen ? { width: actionsWidth, flexShrink: 0 } : undefined}>
              <ActionsPanel
                positions={analysisData.positions}
                totalValue={analysisData.totalValue}
                attentionItems={analysisData.attentionItems}
                missingSectors={analysisData.missingSectors}
                collapsed={!actionsOpen}
                onToggle={() => setActionsOpen((p) => !p)}
                dataLoaded={actionsDataLoaded}
                focusedSymbol={selectedSymbol?.symbol ?? null}
              />
            </div>
          </>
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

      {/* Feedback Button (bottom-right) */}
      <FeedbackButton />
      {/* Demo-only pulse-check intercept — fires once, ~90s into the
          session. Self-renders nothing for signed-in users. */}
      <DemoFeedbackIntercept />

      {/* Mobile: Chat Drawer Overlay
          Phase 13 P2 — the floating FAB that previously lived above this
          comment has been removed. Chat is now a first-class tab in the
          mobile bottom bar (see below). The drawer's mount logic is
          unchanged; only the trigger surface moved. */}
      {chatDrawerOpen && (
        <div className="mobileChatOverlay" onClick={(e) => { if (e.target === e.currentTarget) toggleChatDrawer(); }}>
          <div className="mobileChatDrawer">
            <CopilotPanel
              screen={screen}
              onOpenResearch={openResearch}
              onNavigate={(s) => { navigate(s); toggleChatDrawer(); }}
              onClose={toggleChatDrawer}
            />
          </div>
        </div>
      )}

      {/* Mobile: Actions Drawer Overlay — Advisor-tier only (see desktop note). */}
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

      {/* Mobile: Bottom Tab Bar */}
      <nav className="mobileBottomBar">
        {/* 2026-05-18 — Updates as the first mobile tab, matching the
            desktop top-nav order. Unread badge mirrors the desktop one. */}
        <button
          className={`mobileTab ${screen === "updates" && !chatDrawerOpen ? "mobileTabActive" : ""}`}
          onClick={() => {
            navigate("updates");
            if (chatDrawerOpen) toggleChatDrawer();
            setMobileActionsOpen(false);
            setMobileMoreOpen(false);
          }}
          style={{ position: "relative" }}
        >
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
            <polyline points="14 2 14 8 20 8" />
            <line x1="16" y1="13" x2="8" y2="13" />
            <line x1="16" y1="17" x2="8" y2="17" />
          </svg>
          <span>Updates</span>
          {mobileUnreadCount > 0 && (
            <span
              aria-label={`${mobileUnreadCount} unread updates`}
              style={{
                position: "absolute",
                top: 4,
                right: "50%",
                marginRight: -22,
                minWidth: 16,
                height: 16,
                padding: "0 4px",
                fontSize: "0.6rem",
                fontWeight: 700,
                color: "#fff",
                background: "rgba(239,68,68,0.95)",
                borderRadius: 8,
                lineHeight: 1.45,
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            >
              {mobileUnreadCount > 99 ? "99+" : mobileUnreadCount}
            </span>
          )}
        </button>
        {(["portfolio", "opportunities", "research"] as Screen[]).map((s) => (
          <button
            key={s}
            className={`mobileTab ${screen === s && !chatDrawerOpen ? "mobileTabActive" : ""}`}
            onClick={() => {
              navigate(s);
              // Close chat / actions / more sheets when switching screens so
              // the tap actually takes the user to the screen they picked.
              if (chatDrawerOpen) toggleChatDrawer();
              setMobileActionsOpen(false);
              setMobileMoreOpen(false);
            }}
          >
            {s === "portfolio" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
            )}
            {s === "analysis" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 20V10"/><path d="M18 20V4"/><path d="M6 20v-4"/></svg>
            )}
            {s === "research" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
            )}
            {s === "opportunities" && (
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
            )}
            <span>{s === "analysis" ? "Analysis" : s.charAt(0).toUpperCase() + s.slice(1)}</span>
          </button>
        ))}
        {/* Phase 13 P2 — Chat is now a first-class bottom-bar tab.
            Replaces the floating FAB. Highlights while drawer is open
            so users have a clear "you're in chat" affordance. Actions
            moved to the More sheet (one tap deeper). */}
        <button
          className={`mobileTab ${chatDrawerOpen ? "mobileTabActive" : ""}`}
          onClick={() => { toggleChatDrawer(); setMobileActionsOpen(false); setMobileMoreOpen(false); }}
          aria-label={chatDrawerOpen ? "Close chat" : "Ask Dawo"}
        >
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
          </svg>
          <span>Chat</span>
        </button>
        <button className="mobileTab" onClick={() => { setMobileMoreOpen(!mobileMoreOpen); setMobileActionsOpen(false); }}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/></svg>
          <span>More</span>
        </button>
        {mobileMoreOpen && (
          <div className="mobileMoreSheet" onClick={() => setMobileMoreOpen(false)}>
            {/* Phase 13 P2 — Actions moved from primary tab into More so
                Chat could take the primary slot. Recommendations and
                simulations are secondary tools — one tap deeper is fine.
                Path C (2026-05-18) — Advisor-tier only entry point. */}
            {isAdvisor && (
              <button className="mobileMoreBtn" onClick={() => { setMobileMoreOpen(false); setMobileActionsOpen(true); chatDrawerOpen && toggleChatDrawer(); }}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
                Actions
              </button>
            )}
            <button className="mobileMoreBtn" onClick={() => { setMobileMoreOpen(false); setSlideOver({ type: "goal_form", onSave: () => setRefreshKey(k => k + 1) }); }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 20V10"/><path d="M18 20V4"/><path d="M6 20v-4"/></svg>
              Set Goal
            </button>
            <button className="mobileMoreBtn" onClick={() => { setMobileMoreOpen(false); setShowCsvModal(true); }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
              Import CSV
            </button>
            <button className="mobileMoreBtn" onClick={() => { setMobileMoreOpen(false); handleConnectBroker(); }}>
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M10 13a5 5 0 007.54.54l3-3a5 5 0 00-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 00-7.54-.54l-3 3a5 5 0 007.07 7.07l1.71-1.71"/></svg>
              Connect Broker
            </button>
          </div>
        )}
      </nav>
    </div>
  );
}
