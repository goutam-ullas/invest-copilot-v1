/**
 * Guards against the failure mode that has now bitten this file three times:
 * a block removal takes a renderer with it, and *nothing fails*, because the
 * thing left behind still typechecks.
 *
 *   - `<AppRail>` was swallowed by a brace-matched cut; it stayed imported.
 *   - `#markets` kept its route after its screen went; the hash resolved to a
 *     view with no renderer and showed an empty column.
 *   - `rightView === "board" && boardSymbol` was removed; the placeholder
 *     beside it is guarded on `!boardSymbol`, so every symbol deep-link
 *     rendered a blank panel. `canvasDefaultScreen` was left defined and
 *     unreferenced, and `mobileContentZone` was left an empty div — mobile
 *     had no content at all.
 *
 * A render test would be better, but AppLayout pulls in most of the app. This
 * reads the source instead, which is enough to catch a deleted branch — the
 * one thing the compiler will never complain about.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const SRC = readFileSync(
  join(__dirname, "..", "components", "layout", "AppLayout.tsx"),
  "utf8",
);
const TOP_NAV_SRC = readFileSync(
  join(__dirname, "..", "components", "layout", "TopNav.tsx"),
  "utf8",
);
const APP_RAIL_SRC = readFileSync(
  join(__dirname, "..", "components", "layout", "AppRail.tsx"),
  "utf8",
);
const ICON_SRC = readFileSync(
  join(__dirname, "..", "components", "ui", "Icon.tsx"),
  "utf8",
);
const DEMO_PAGE_SRC = readFileSync(
  join(__dirname, "..", "app", "demo", "page.tsx"),
  "utf8",
);
const AUTH_PROVIDER_SRC = readFileSync(
  join(__dirname, "..", "providers", "AuthProvider.tsx"),
  "utf8",
);
const PORTFOLIO_PAGE_SRC = readFileSync(
  join(__dirname, "..", "app", "portfolio", "page.tsx"),
  "utf8",
);
const PORTFOLIO_SCREEN_SRC = readFileSync(
  join(__dirname, "..", "components", "screens", "PortfolioScreen.tsx"),
  "utf8",
);
const ANALYSIS_TERMINAL_SRC = readFileSync(
  join(__dirname, "..", "components", "screens", "AnalysisTerminal.tsx"),
  "utf8",
);
const COVERAGE_TABLE_SRC = readFileSync(
  join(__dirname, "..", "components", "portfolio", "CoverageTable.tsx"),
  "utf8",
);
const PLAN_SCREEN_SRC = readFileSync(
  join(__dirname, "..", "components", "screens", "PlanScreen.tsx"),
  "utf8",
);
const PLAN_ADAPTIVE_GUIDE_SRC = readFileSync(
  join(__dirname, "..", "components", "plan", "PlanAdaptiveGuide.tsx"),
  "utf8",
);
const DECISION_IMPACT_PANEL_SRC = readFileSync(
  join(__dirname, "..", "components", "plan", "DecisionImpactPanel.tsx"),
  "utf8",
);
const LAB_STAGE_SRC = readFileSync(
  join(__dirname, "..", "components", "plan", "LabStage.tsx"),
  "utf8",
);
const POLICY_STAGE_SRC = readFileSync(
  join(__dirname, "..", "components", "plan", "PolicyStage.tsx"),
  "utf8",
);
const POLICY_DOCUMENT_SRC = readFileSync(
  join(__dirname, "..", "components", "plan", "PolicyDocument.tsx"),
  "utf8",
);
const PATH_STAGE_SRC = readFileSync(
  join(__dirname, "..", "components", "plan", "PathStage.tsx"),
  "utf8",
);
const TRACKING_STAGE_SRC = readFileSync(
  join(__dirname, "..", "components", "plan", "TrackingStage.tsx"),
  "utf8",
);
const STAGE_RAIL_SRC = readFileSync(
  join(__dirname, "..", "components", "plan", "StageRail.tsx"),
  "utf8",
);
const OPPORTUNITIES_SCREEN_SRC = readFileSync(
  join(__dirname, "..", "components", "screens", "OpportunitiesScreen.tsx"),
  "utf8",
);
const COST_TO_REDUCE_SRC = readFileSync(
  join(__dirname, "..", "components", "plan", "CostToReduce.tsx"),
  "utf8",
);
const EXPECTATIONS_SRC = readFileSync(
  join(__dirname, "..", "components", "symbol", "consult", "expectations.tsx"),
  "utf8",
);
const EMPTY_STATE_SRC = readFileSync(
  join(__dirname, "..", "components", "chat", "EmptyState.tsx"),
  "utf8",
);
const COPILOT_PANEL_SRC = readFileSync(
  join(__dirname, "..", "components", "chat", "CopilotPanel.tsx"),
  "utf8",
);
const CONTEXTUAL_SUGGESTIONS_SRC = readFileSync(
  join(__dirname, "..", "components", "chat", "contextualSuggestions.ts"),
  "utf8",
);
const CHAT_PROVIDER_SRC = readFileSync(
  join(__dirname, "..", "providers", "ChatProvider.tsx"),
  "utf8",
);
const WELCOME_CARD_SRC = readFileSync(
  join(__dirname, "..", "components", "onboarding", "WelcomeCard.tsx"),
  "utf8",
);
const HEALTH_BEACON_SRC = readFileSync(
  join(__dirname, "..", "components", "shared", "HealthBeaconBanner.tsx"),
  "utf8",
);
const AUTH_LOADER_SRC = readFileSync(
  join(__dirname, "..", "components", "AuthenticatedAppLoader.tsx"),
  "utf8",
);
const AUTH_APP_SRC = readFileSync(
  join(__dirname, "..", "components", "AuthenticatedApp.tsx"),
  "utf8",
);
const AUTH_SCREEN_SRC = readFileSync(
  join(__dirname, "..", "components", "auth", "AuthScreen.tsx"),
  "utf8",
);
const CLIENT_SRC = readFileSync(
  join(__dirname, "..", "lib", "client.ts"),
  "utf8",
);
const LEGAL_NAV_SRC = readFileSync(
  join(__dirname, "..", "components", "legal", "LegalNav.tsx"),
  "utf8",
);
const ROOT_LAYOUT_SRC = readFileSync(
  join(__dirname, "..", "app", "layout.tsx"),
  "utf8",
);
const PAGE_SRC = readFileSync(
  join(__dirname, "..", "app", "page.tsx"),
  "utf8",
);
const GLOBALS_SRC = readFileSync(
  join(__dirname, "..", "app", "globals.css"),
  "utf8",
);
const APP_CSS_SRC = readFileSync(
  join(__dirname, "..", "app", "app.css"),
  "utf8",
);

/** Right-panel views the app can actually reach (rail, hash, or navigate). */
const REACHABLE_VIEWS = [
  "plan", "updates", "portfolio", "positions", "ideas", "saved", "ipo", "board",
] as const;

/** Screens the mobile content zone is keyed on. */
const MOBILE_SCREENS = ["strategy", "portfolio", "opportunities", "updates"] as const;

describe("AppLayout keeps a renderer for everything it can route to", () => {
  it.each(REACHABLE_VIEWS)("renders something for rightView %s", (view) => {
    expect(SRC).toContain(`rightView === "${view}"`);
  });

  it("renders the brief when a board symbol is open", () => {
    // The exact hole: the placeholder is guarded on `!boardSymbol`, so its
    // presence alone proves nothing about the case that matters.
    expect(SRC).toContain('rightView === "board" && boardSymbol &&');
    const openBranch = SRC.slice(SRC.indexOf('rightView === "board" && boardSymbol &&'));
    expect(openBranch.slice(0, 400)).toContain("<SymbolDetailScreen");
  });

  it.each(MOBILE_SCREENS)("renders something for screen %s on mobile", (screen) => {
    expect(SRC).toContain(`screen === "${screen}" &&`);
  });

  it("does not leave the mobile content zone empty", () => {
    const zone = SRC.match(
      /<div\s+className="mobileContentZone"[\s\S]*?>([\s\S]*?)<\/div>/,
    );
    expect(zone, "mobileContentZone div not found").toBeTruthy();
    expect(zone![1].trim().length).toBeGreaterThan(0);
  });

  it("does not mount hidden duplicate desktop/mobile product surfaces", () => {
    const mobileZone = SRC.slice(SRC.indexOf('className="mobileContentZone"'), SRC.indexOf('{isMobileViewport ? canvasDefaultScreen'));
    expect(mobileZone).toContain("aria-hidden={!isMobileViewport}");
    expect(mobileZone).toContain("inert={!isMobileViewport ? true : undefined}");
    expect(mobileZone).toContain('data-active-surface={isMobileViewport ? "mobile" : undefined}');
    expect(SRC).toContain("{isMobileViewport ? canvasDefaultScreen : null}");

    const desktopZone = SRC.slice(SRC.lastIndexOf("{!isMobileViewport && (", SRC.indexOf('className="desktopViewCol"')), SRC.indexOf('{!focusArtifact'));
    expect(desktopZone).toContain("{!isMobileViewport && (");
    expect(desktopZone).toContain('data-active-surface="desktop"');
  });

  it("actually renders canvasDefaultScreen, not just define it", () => {
    // An unreferenced const is valid TypeScript and dead UI.
    const uses = SRC.match(/canvasDefaultScreen/g) ?? [];
    expect(uses.length).toBeGreaterThanOrEqual(2);
  });

  it("keeps the desktop chat/right-panel boundary user-resizable", () => {
    expect(SRC).toContain('style={{ width: copilotWidth }}');
    expect(SRC).toContain('className="resizeHandle"');
    expect(SRC).toContain("onMouseDown={handleResizeStart}");
    expect(SRC).toContain('localStorage.setItem("dawo_copilot_width", String(finalW))');
    expect(SRC).not.toContain("effectiveCopilotWidth");
    expect(SRC).not.toContain("Math.min(copilotWidth, 420)");
    expect(SRC).not.toContain("Math.min(copilotWidth, 380)");
    expect(GLOBALS_SRC).toContain(".resizeHandle");
    expect(GLOBALS_SRC).toContain("cursor: col-resize");
  });

  it("keeps the chat/right-panel resize target visually quiet at rest", () => {
    const resizeHandleCss = GLOBALS_SRC.slice(
      GLOBALS_SRC.indexOf(".resizeHandle {"),
      GLOBALS_SRC.indexOf("/* ── Copilot Panel"),
    );
    expect(resizeHandleCss).toMatch(/\.resizeHandle\s*\{[\s\S]*?background:\s*transparent/);
    expect(resizeHandleCss).toMatch(/\.resizeHandle::after\s*\{[\s\S]*?background:\s*transparent/);
    expect(resizeHandleCss).toMatch(/\.resizeHandle:hover::after,[\s\S]*?background:\s*var\(--accent\)/);

    const redesignedResizeHandleCss = APP_CSS_SRC.slice(
      APP_CSS_SRC.indexOf('[data-rd="1"] .resizeHandle {'),
      APP_CSS_SRC.indexOf('[data-rd="1"] .copilotPanel'),
    );
    expect(redesignedResizeHandleCss).toMatch(/\.resizeHandle::after\s*\{[\s\S]*?background:\s*transparent/);
    expect(redesignedResizeHandleCss).toMatch(/\.resizeHandle:hover::after,[\s\S]*?background:\s*var\(--accent\)/);
  });

  it("exits demo by clearing cached demo auth and unmounting the demo shell", () => {
    expect(AUTH_PROVIDER_SRC).toContain("clearDemoAuth();");
    expect(CLIENT_SRC).toContain('sessionStorage.removeItem("dawo_demo_active")');
    expect(CLIENT_SRC).toContain('sessionStorage.removeItem("dawo_demo_landed_on_portfolio")');
    expect(CLIENT_SRC).toContain('sessionStorage.removeItem("dawo_demo_landed_on_read")');
    expect(CLIENT_SRC).toContain('sessionStorage.removeItem("dawo_demo_you")');
    expect(CLIENT_SRC).toContain('localStorage.removeItem("dawo_decision_workspace_v1")');
    expect(CLIENT_SRC).toContain('sessionStorage.removeItem("dawo_focus_tax_cost_map")');
    expect(CLIENT_SRC).toContain('sessionStorage.removeItem("dawo_plan_decision_intent")');
    expect(AUTH_PROVIDER_SRC).toContain('window.history.replaceState(null, "", "/")');
    expect(AUTH_PROVIDER_SRC).toContain('window.dispatchEvent(new Event("dawo-demo-ended"))');
    expect(AUTH_LOADER_SRC).toContain('window.addEventListener("dawo-demo-ended", refreshAuthSignal)');
    expect(SRC).toContain(">Exit demo</button>");
    expect(SRC).not.toContain('window.location.replace("/")');
    expect(TOP_NAV_SRC).not.toContain('window.location.replace("/")');
    expect(APP_RAIL_SRC).not.toContain('window.location.replace("/")');
    expect(SRC).toContain("leftRail && !isMobileViewport");
  });

  it("does not remount demo from a stale token without the active-tab flag", () => {
    expect(AUTH_LOADER_SRC).toContain('sessionStorage.getItem("dawo_demo_active") && localStorage.getItem("dawo_demo_token")');
    expect(AUTH_LOADER_SRC).not.toContain('if (localStorage.getItem("dawo_demo_token")) return true');
    expect(AUTH_LOADER_SRC).not.toContain("NEXT_PUBLIC_DEV_AUTO_DEMO");
    expect(AUTH_LOADER_SRC).not.toContain('window.location.href = "/demo"');
    expect(LEGAL_NAV_SRC).toContain('sessionStorage.getItem("dawo_demo_active")');
    expect(LEGAL_NAV_SRC).toContain('localStorage.getItem("dawo_demo_token")');
    expect(ROOT_LAYOUT_SRC).toContain('sessionStorage.getItem("dawo_demo_active")&&localStorage.getItem("dawo_demo_token")');
    expect(AUTH_PROVIDER_SRC).not.toContain('window.location.replace("/demo")');
    expect(AUTH_PROVIDER_SRC).toContain('window.location.replace("/")');
  });

  it("keeps the legacy /portfolio page route pointed at the app portfolio surface", () => {
    expect(PORTFOLIO_PAGE_SRC).toContain('redirect("/#portfolio")');
    expect(PORTFOLIO_PAGE_SRC).not.toContain("apiFetch");
    expect(PORTFOLIO_PAGE_SRC).not.toContain("Import Holdings");
  });

  it("defaults successful auth to the portfolio surface, while preserving explicit next paths", () => {
    expect(AUTH_SCREEN_SRC).toContain('const DEFAULT_AUTH_DESTINATION = "/#portfolio"');
    expect(AUTH_SCREEN_SRC).toContain('const DEFAULT_OAUTH_DESTINATION = "/?auth_destination=portfolio"');
    expect(AUTH_SCREEN_SRC).toContain("router.replace(nextPath() ?? DEFAULT_AUTH_DESTINATION)");
    expect(AUTH_SCREEN_SRC).toContain("window.location.assign(DEFAULT_AUTH_DESTINATION)");
    expect(AUTH_SCREEN_SRC).toContain("nextPath() ?? DEFAULT_AUTH_DESTINATION");
    expect(AUTH_SCREEN_SRC).toContain("nextPath() ?? DEFAULT_OAUTH_DESTINATION");
    expect(SRC).toContain('get("auth_destination") === "portfolio"');
    expect(SRC).toContain('url.searchParams.delete("auth_destination")');
    expect(SRC).toContain('url.hash = "portfolio"');
  });

  it("routes the portfolio quick-check tax-cost CTA to the actual map, not the generic plan tab", () => {
    expect(SRC).toContain("const openTaxCostMap = useCallback");
    expect(SRC).toContain('navigate("strategy")');
    expect(SRC).toContain('changeView("plan")');
    expect(SRC).toContain("TAX_COST_MAP_HASH");
    expect(SRC).toContain('window.history.replaceState(null, "", `#${TAX_COST_MAP_HASH}`)');
    expect(SRC).toContain("focusTaxCostMap");
    expect(SRC).toContain("const openTaxCostMap = useCallback((symbol?: string, currentWeight?: number)");
    const taxMapOpenBlock = SRC.slice(SRC.indexOf("const openTaxCostMap"), SRC.indexOf("const openDecisionPath"));
    expect(taxMapOpenBlock).toContain("requestPlanDecisionFocus({");
    expect(taxMapOpenBlock).toContain('action: "trim"');
    expect(PLAN_SCREEN_SRC).toContain("taxMapUsefulReady");
    expect(PLAN_SCREEN_SRC).toContain("onTaxMapReady");
    expect(PLAN_SCREEN_SRC).toContain("(!taxMapFirstMode || taxMapUsefulReady)");
    expect(PORTFOLIO_SCREEN_SRC).toContain("onOpenTaxCostMap={holdings.length > 0 ? onOpenTaxCostMap : undefined}");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("portfolio_decision_header_open_tax_cost_map");
    expect(PLAN_SCREEN_SRC).toContain("hasTaxCostMapFocus()");
    expect(PLAN_SCREEN_SRC).toContain("isTaxCostMapHash()");
    expect(PLAN_SCREEN_SRC).toContain("taxMapOnly");
    expect(PLAN_SCREEN_SRC).toContain("clearTaxCostMapFocus()");
    expect(PLAN_SCREEN_SRC).toContain("TAX_COST_MAP_FOCUS_EVENT");
    expect(PLAN_SCREEN_SRC).toContain('setStage(shouldFocusTaxCostMap ? "lab"');
    expect(PLAN_SCREEN_SRC).toContain("TAX_COST_MAP_SELECTOR");
    expect(PLAN_SCREEN_SRC).toContain('root!.querySelector<HTMLElement>(TAX_COST_MAP_SELECTOR)');
    expect(PLAN_SCREEN_SRC).toContain("rootVisible");
    expect(PLAN_SCREEN_SRC).toContain("target.scrollIntoView");
    expect(COST_TO_REDUCE_SRC).toContain("data-tax-cost-map");
    expect(COST_TO_REDUCE_SRC).toContain("data-tax-cost-map-ready");
    expect(COST_TO_REDUCE_SRC).toContain("onReady?.()");
  });

  it("preserves /demo#tax-cost-map through demo session creation", () => {
    expect(DEMO_PAGE_SRC).toContain("window.location.hash.replace");
    expect(DEMO_PAGE_SRC).toContain('requestedHash === "opportunities" || requestedHash === "research"');
    expect(DEMO_PAGE_SRC).toContain(' ? "research/stocks"');
    expect(DEMO_PAGE_SRC).toContain("parseHash(normalizedHash)");
    expect(DEMO_PAGE_SRC).toContain("normalizedHash === TAX_COST_MAP_HASH");
    expect(DEMO_PAGE_SRC).toContain("requestTaxCostMapFocus();");
    expect(DEMO_PAGE_SRC).toContain("route = `/#${TAX_COST_MAP_HASH}`");
    expect(DEMO_PAGE_SRC).toContain("parsedHash?.screen || parsedHash?.compare");
    expect(DEMO_PAGE_SRC).toContain("route = `/#${normalizedHash}`");
  });

  it("renders portfolio holdings before slow analysis enrichment finishes", () => {
    expect(PORTFOLIO_SCREEN_SRC).toContain("const secondaryPromise = Promise.allSettled");
    expect(PORTFOLIO_SCREEN_SRC).toContain("portfolioXray(acct).catch(() => null)");
    expect(PORTFOLIO_SCREEN_SRC).toContain("if (enriched.length > 0) setLoading(false)");
    expect(PORTFOLIO_SCREEN_SRC).toContain("positionsPromise");
    expect(PORTFOLIO_SCREEN_SRC).toContain("if (loading && !metricsReady)");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("if (loading && (!metricsReady || !xray))");
  });

  it("checks backend health through the same API path and suppresses false alerts after successful API calls", () => {
    expect(HEALTH_BEACON_SRC).toContain('return "/api/health"');
    expect(HEALTH_BEACON_SRC).not.toContain("http://localhost:8080");
    expect(HEALTH_BEACON_SRC).toContain('window.addEventListener("dawo:api-ok", onApiOk)');
    expect(HEALTH_BEACON_SRC).toContain("coreApiRecentlyWorked");
    expect(CLIENT_SRC).toContain("notifyApiOk(path)");
    expect(CLIENT_SRC).toContain('new CustomEvent("dawo:api-ok"');
  });

  it("gives the lot-level tax map enough time to finish real computation", () => {
    const taxMapCall = CLIENT_SRC.slice(CLIENT_SRC.indexOf("export async function getTaxCostMap"));
    expect(taxMapCall.slice(0, 1000)).toContain("timeoutMs: 45_000");
    expect(CLIENT_SRC).toContain("_taxCostMapInflight");
    expect(CLIENT_SRC).toContain("preloadTaxCostMap");
  });

  it("keeps the public landing inert when the app shell is active", () => {
    expect(PAGE_SRC).toContain('id="dawo-public-landing-root"');
    expect(AUTH_LOADER_SRC).toContain('landing.setAttribute("aria-hidden", "true")');
    expect(AUTH_LOADER_SRC).toContain('landing.setAttribute("inert", "")');
  });

  it("keeps one decision-first portfolio workspace without the legacy featured-read header", () => {
    expect(PORTFOLIO_SCREEN_SRC).toContain("function PortfolioDecisionInbox");
    expect(PORTFOLIO_SCREEN_SRC).toContain("applyDecisionPreferences(rawDecisionCandidates, preferences)");
    expect(PORTFOLIO_SCREEN_SRC).toContain("selectDecisionCandidate(candidate.id)");
    expect(PORTFOLIO_SCREEN_SRC).toContain('window.location.hash = "strategy"');
    expect(PORTFOLIO_SCREEN_SRC).toContain("The insights most likely to change a decision");
    expect(PORTFOLIO_SCREEN_SRC).toContain("Ranked by capital affected, decision leverage, and the evidence available now.");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("Decisions and Research adapt around the question it raises.");
    expect(PORTFOLIO_SCREEN_SRC).toContain("{priorityCandidates.length} ranked");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("InsightFeedback");
    expect(GLOBALS_SRC).toContain(".portfolioDecisionInbox");
    expect(PORTFOLIO_SCREEN_SRC).toContain('aria-label="Top portfolio insights"');
    expect(PLAN_SCREEN_SRC).toContain('aria-label="Switch decision priority"');
    expect(PLAN_SCREEN_SRC).toContain('aria-label="Choose a portfolio decision"');
    expect(PLAN_SCREEN_SRC).toContain('className="planDecisionSwitcherTrack"');
    expect(PLAN_SCREEN_SRC).toContain("planDecisionSwitcherCardActive");
    expect(PLAN_SCREEN_SRC).not.toContain("planDecisionSwitcherSelect");
    expect(PORTFOLIO_SCREEN_SRC).toContain("priorityCandidates = candidates.slice(0, 3)");
    expect(PLAN_SCREEN_SRC).not.toContain("priorityCandidates = candidates.slice(0, 3)");
    expect(PLAN_SCREEN_SRC).not.toContain("Decision queue");
    expect(GLOBALS_SRC).toContain("grid-template-columns: repeat(3, minmax(0, 1fr))");
    expect(PORTFOLIO_SCREEN_SRC).toContain("PortfolioActiveDecisionLens");
    expect(PORTFOLIO_SCREEN_SRC).toContain("Priority {rank} of {totalPriorities}");
    expect(PORTFOLIO_SCREEN_SRC).toContain('id="portfolio-priority-workspace"');
    expect(PORTFOLIO_SCREEN_SRC).toContain('detail?: ReactNode');
    expect(PORTFOLIO_SCREEN_SRC).toContain('Examine');
    expect(PORTFOLIO_SCREEN_SRC).toContain('data-candidate-id={candidate.id}');
    expect(PORTFOLIO_SCREEN_SRC).toContain('activeCard.offsetLeft - carousel.offsetLeft');
    expect(PORTFOLIO_SCREEN_SRC).toContain('How the names relate');
    expect(PORTFOLIO_SCREEN_SRC).toContain('Why Dawo prioritised it');
    expect(PORTFOLIO_SCREEN_SRC).toContain('onOpenTaxCostMap={() => openDecisionCandidateTaxMap(activeDecisionCandidate)}');
    expect(PORTFOLIO_SCREEN_SRC).toContain("onOpenTaxCostMap(lotSymbol ?? undefined, currentWeight)");
    expect(PORTFOLIO_SCREEN_SRC).toContain('decision: {');
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("Active decision lens");
    const exploreBlock = PORTFOLIO_SCREEN_SRC.slice(
      PORTFOLIO_SCREEN_SRC.indexOf("const exploreDecisionCandidate"),
      PORTFOLIO_SCREEN_SRC.indexOf("const openDecisionCandidateInPlan"),
    );
    expect(exploreBlock).toContain("rememberPortfolioDecisionCandidate(candidate)");
    expect(exploreBlock).not.toContain('window.location.hash = "strategy"');
    const actBlock = PORTFOLIO_SCREEN_SRC.slice(
      PORTFOLIO_SCREEN_SRC.indexOf("const openDecisionCandidateInPlan"),
      PORTFOLIO_SCREEN_SRC.indexOf("const askDecisionCandidate"),
    );
    expect(actBlock).toContain('window.location.hash = "strategy"');
    expect(PORTFOLIO_SCREEN_SRC).toContain("portfolio_active_decision_lens");
    expect(PORTFOLIO_SCREEN_SRC).toContain("portfolio_active_decision_opened_in_plan");
    expect(GLOBALS_SRC).toContain(".portfolioActiveDecisionLens");
    expect(GLOBALS_SRC).toContain("grid-template-columns: none !important");
    expect(PORTFOLIO_SCREEN_SRC).toContain("const hasPortfolioForDecisionWorkspace = holdings.length > 0");
    expect(PORTFOLIO_SCREEN_SRC).toContain("const hasRealPortfolio = !sampleActive && !isSampleHoldings(holdings) && hasPortfolioForDecisionWorkspace");
    expect(PORTFOLIO_SCREEN_SRC).toContain("const showDecisionWorkspace = !holdingsOnly && (isDemoSession || hasPortfolioForDecisionWorkspace)");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("PortfolioDecisionHeader");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("Start with the portfolio, then drill into the name that matters.");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("Featured read");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("portfolio_decision_header_");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("See it live");
    expect(PORTFOLIO_SCREEN_SRC).not.toContain("Portfolio first");
    expect(PORTFOLIO_SCREEN_SRC).toContain('holdingsCount={holdings.length}');
    expect(PORTFOLIO_SCREEN_SRC).toContain("Your portfolio update is preparing from the latest holdings.");
    expect(PORTFOLIO_SCREEN_SRC).toContain("Add to next review");
  });

  it("keeps the portfolio page in investor workflow language", () => {
    expect(PORTFOLIO_SCREEN_SRC).toContain('label: "Priorities"');
    expect(PORTFOLIO_SCREEN_SRC).toContain('label: "Activity"');
    expect(PORTFOLIO_SCREEN_SRC).toContain('label: "Holdings"');
    expect(PORTFOLIO_SCREEN_SRC).toContain('label: "Risk"');
    expect(PORTFOLIO_SCREEN_SRC).not.toContain('label: "What matters"');
    expect(PORTFOLIO_SCREEN_SRC).not.toContain('label: "Open questions"');
    expect(PORTFOLIO_SCREEN_SRC).not.toContain('portfolioDecisionInboxKicker">Portfolio priorities');
    expect(PORTFOLIO_SCREEN_SRC).toContain(">Activity</h2>");
    expect(PORTFOLIO_SCREEN_SRC).toContain(">Holdings</h2>");
    expect(ANALYSIS_TERMINAL_SRC).toContain('embedded ? "Exposure map"');
    expect(ANALYSIS_TERMINAL_SRC).toContain('embedded ? "Stress & risk"');
    const embeddedBlock = ANALYSIS_TERMINAL_SRC.slice(
      ANALYSIS_TERMINAL_SRC.indexOf("if (embedded)"),
      ANALYSIS_TERMINAL_SRC.indexOf('<div className="anRoot">'),
    );
    expect(embeddedBlock).not.toContain("renderFindings()");
    expect(COVERAGE_TABLE_SRC).toContain("coverageEvidenceFlag");
  });

  it("keeps the daily brief inside Activity instead of crowding the priorities workspace", () => {
    const portfolioBody = PORTFOLIO_SCREEN_SRC.slice(PORTFOLIO_SCREEN_SRC.indexOf(">Activity</h2>"));
    expect(portfolioBody.indexOf("<PortfolioDailyBriefPreview")).toBeGreaterThan(portfolioBody.indexOf("<WhatMovedYou"));
    expect(portfolioBody.indexOf("<PortfolioDailyBriefPreview")).toBeLessThan(portfolioBody.indexOf(">Holdings</h2>"));
  });

  it("keeps the move timeline on the performance chart's selected period", () => {
    expect(PORTFOLIO_SCREEN_SRC).toContain('const [performanceWindow, setPerformanceWindow] = useState("ytd")');
    expect(PORTFOLIO_SCREEN_SRC).toContain("onWindowChange={setPerformanceWindow}");
    expect(PORTFOLIO_SCREEN_SRC).toContain("<WhatMovedYou window={performanceWindow} />");
  });

  it("keeps the portfolio scroll-spy in the same order as the section menu", () => {
    const sectionEls = PORTFOLIO_SCREEN_SRC.slice(
      PORTFOLIO_SCREEN_SRC.indexOf("const sectionEls"),
      PORTFOLIO_SCREEN_SRC.indexOf("const getScrollParents"),
    );
    const order = ["priorities", "overview", "holdings", "exposure", "risk"]
      .map((id) => sectionEls.indexOf(`id: "${id}"`));
    expect(order.every((idx) => idx >= 0)).toBe(true);
    expect(order).toEqual([...order].sort((a, b) => a - b));
  });

  it("carries the landing hero product-proof visual language into portfolio surfaces", () => {
    expect(APP_CSS_SRC).toContain("Portfolio product-proof visual language");
    expect(APP_CSS_SRC).toContain(".portfolioActiveDecisionLens");
    expect(APP_CSS_SRC).toContain(".portfolioScreen .perfChartContainer");
    expect(APP_CSS_SRC).toContain(".portfolioScreen .coverageTableFrame");
    expect(APP_CSS_SRC).toContain("color-mix(in srgb, var(--card) 96%, var(--accent) 4%)");
  });

  it("keeps mobile portfolio performance chart controls compact", () => {
    expect(GLOBALS_SRC.indexOf("Mobile performance chart compact rail")).toBeGreaterThan(
      GLOBALS_SRC.indexOf(".perfChartControls { display: flex; flex-direction: column;"),
    );
    expect(GLOBALS_SRC).toContain(".perfChartControlRow");
    expect(GLOBALS_SRC).toContain("overflow-x: auto");
    expect(GLOBALS_SRC).toContain("flex-direction: row");
    expect(GLOBALS_SRC).toContain("flex-wrap: nowrap");
    expect(GLOBALS_SRC).toContain("min-height: 22px");
    expect(GLOBALS_SRC).toContain(".perfChartControls .jargonHelpBtn");
    expect(GLOBALS_SRC).toContain("display: none !important");
    expect(GLOBALS_SRC).not.toContain("perfChartWindowBtn,\n  .returnModeBtn {\n    min-height: 40px");
  });

  it("keeps the Research stocks tab anchored on portfolio-name cards before the idea feed", () => {
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("function PortfolioResearchStarter");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("portfolioEnrichedHoldings");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("portfolioPositions");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain('<PortfolioResearchStarter onOpenResearch={onOpenResearch} />');
    expect(OPPORTUNITIES_SCREEN_SRC.indexOf("<PortfolioResearchStarter")).toBeLessThan(
      OPPORTUNITIES_SCREEN_SRC.indexOf("<ScreenedCandidatesSection"),
    );
    expect(OPPORTUNITIES_SCREEN_SRC.indexOf("<PortfolioResearchStarter")).toBeLessThan(
      OPPORTUNITIES_SCREEN_SRC.indexOf("<ResearchSearchBar"),
    );
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("ActiveResearchDecisionPanel");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("applyDecisionPreferences(workspace.decisions.candidates, preferences)");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("selectDecisionCandidate(activeDecisionCandidate.id)");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain('channel: "research_active_decision"');
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("activeDecisionReadCue(activeDecisionCandidate, holding.symbol)");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain('channel: activeDecisionCue ? "research_active_decision_card" : undefined');
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("portfolio_tags: activeDecisionCue");
    expect(GLOBALS_SRC).toContain(".portfolioSymbolDecisionCue");
    expect(GLOBALS_SRC).toContain(".activeResearchDecision");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("Portfolio names");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain('source: "holding"');
    expect(OPPORTUNITIES_SCREEN_SRC).toContain('["portfolio-name", "research-tab"]');
    expect(GLOBALS_SRC).toContain(".portfolioResearchCardGrid");
    expect(GLOBALS_SRC).toContain(".portfolioSymbolCard");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("Browse portfolio names");
  });

  it("keeps the research-candidate engine connected to the Research stocks tab", () => {
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("function ScreenedCandidatesSection");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("function IdeaCandidateCard");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("ideasDiscover(18)");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("promoteIdea(symbol");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("recordIdeaFeedback");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain('source: "idea_candidate"');
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("onCountChange={setScreenedCandidateCount}");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("ideaCandidateFacts");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain('action: "saved"');
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("isWatched={isWatched(symbolForIdea(idea))}");
    expect(CLIENT_SRC).toContain("/engines/ideas/discover");
    expect(CLIENT_SRC).toContain("/engines/ideas/feedback");
    expect(CLIENT_SRC).toContain("/promote");
    expect(GLOBALS_SRC).toContain(".ideaCandidateGrid");
    expect(GLOBALS_SRC).toContain(".ideaCandidateCard");
    expect(GLOBALS_SRC).toContain(".ideaCandidateFacts");
    expect(GLOBALS_SRC).toContain(".ideaCandidateSave");
  });

  it("keeps discovery secondary and Monitor centered on durable decisions", () => {
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("Explore beyond this decision");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("discoveryOpen &&");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain('title="Watching"');
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("decisionOnly");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("Watched company views");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("Still holds");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("Revise decision");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("Retire record");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain("decisionRecordTimeline");
    expect(PLAN_SCREEN_SRC).toContain("DecisionRecordsSurface");
    expect(PLAN_SCREEN_SRC).toContain("if (monitorActive)");
    expect(PLAN_SCREEN_SRC).toContain("onMonitor={openDecisionMonitor}");
    expect(CLIENT_SRC).toContain("updateDecisionRecordStatus");
    expect(CLIENT_SRC).toContain("decision_id?: number");
  });

  it("keeps stale market reads and unrelated conviction refreshes from leaking into Research", () => {
    expect(CLIENT_SRC).toContain("shouldSuppressFetchFailureToast");
    expect(CLIENT_SRC).toContain("/\\/engines\\/thesis\\/examined-conviction\\//");
    expect(CLIENT_SRC).toContain("/\\/portfolio\\/(xray|risk-analytics|factor-exposure|performance|enriched-holdings)\\b/");
    expect(CLIENT_SRC).toContain("/\\/transition\\/(lab|position\\/tax-cost-map|plans\\/[^/]+\\/ips)\\b/");
    expect(OPPORTUNITIES_SCREEN_SRC).toContain('view === "macro"');
  });

  it("keeps the mobile drawer on the current product spine", () => {
    const drawer = SRC.slice(SRC.indexOf('className="mobileMenuSheetBrand"'));
    expect(drawer).toContain('railNavigate("portfolio")');
    expect(drawer).toContain('railNavigate("strategy")');
    expect(drawer).toContain('railNavigate("opportunities")');
    expect(drawer).toMatch(/VIEW_TITLES\.plan/);
    expect(drawer).toMatch(/VIEW_TITLES\.ideas/);
    expect(drawer).not.toMatch(/VIEW_TITLES\.saved/);
    expect(drawer).not.toContain('railNavigate("updates")');
    expect(drawer).not.toContain('railNavigate("deploy")');
    expect(drawer).not.toMatch(/>\s*Today\s*<\/button>/);
    expect(drawer).not.toMatch(/>\s*Deploy\s*<\/button>/);
    expect(drawer).not.toContain(">Opportunities</button>");
    expect(drawer).toContain("Navigate");
    expect(drawer).toContain("Workspace");
    expect(drawer).toContain("Tools");
    expect(drawer).toContain("Set target");
    expect(drawer).not.toContain("Set Goal");
    expect(drawer).toContain("mobileMenuSheetItemActive");
    expect(drawer).toContain('aria-current={rightView === "plan" ? "page" : undefined}');
    expect(drawer.indexOf("Navigate")).toBeLessThan(drawer.indexOf("Workspace"));
    expect(drawer.indexOf("Workspace")).toBeLessThan(drawer.indexOf("Tools"));
    expect(SRC).toContain("Ask about research…");
    expect(SRC).not.toContain("Ask about ideas…");
  });

  it("keeps desktop rail product-first before chat workspace controls", () => {
    expect(APP_RAIL_SRC.indexOf("{railItems.map")).toBeGreaterThan(-1);
    expect(APP_RAIL_SRC.indexOf("navRailWorkspaceGroup")).toBeGreaterThan(APP_RAIL_SRC.indexOf("{railItems.map"));
    expect(APP_RAIL_SRC).toContain("Portfolio · Review · Research");
    expect(APP_RAIL_SRC).toContain("Monitoring is the final");
  });

  it("uses the Dawo wordmark instead of the retired rail image", () => {
    expect(APP_RAIL_SRC).toContain('<span className="navRailWordmark rd-display">Dawo</span>');
    expect(APP_RAIL_SRC).not.toContain("logo-mark.png");
    expect(APP_RAIL_SRC).not.toContain('from "next/image"');
  });

  it("keeps sticky tab menus opaque without a lower divider", () => {
    const stickyHeader = GLOBALS_SRC.slice(
      GLOBALS_SRC.indexOf(".tabStickyHeader {"),
      GLOBALS_SRC.indexOf(".tabMenusHidden .tabStickyHeader"),
    );
    expect(stickyHeader).toContain("background: var(--bg)");
    expect(stickyHeader).not.toContain("background: transparent");

    const sectionNav = GLOBALS_SRC.slice(
      GLOBALS_SRC.indexOf(".sectionNav {"),
      GLOBALS_SRC.indexOf(".sectionNavContext"),
    );
    expect(sectionNav).not.toContain("border-bottom");

    const portfolioRow = GLOBALS_SRC.slice(
      GLOBALS_SRC.indexOf(".portfolioTabRow {"),
      GLOBALS_SRC.indexOf(".portfolioTabRow .accountFilter"),
    );
    expect(portfolioRow).toContain("border-bottom: 0");

    const portfolioThemeOverride = APP_CSS_SRC.slice(
      APP_CSS_SRC.indexOf('[data-rd="1"] .portfolioStickyHeader {'),
      APP_CSS_SRC.indexOf('[data-rd="1"] .portfolioScreen .strategySectionTitle'),
    );
    expect(portfolioThemeOverride).toContain("background: var(--bg)");
    expect(portfolioThemeOverride).toContain("border-bottom: 0");
    expect(portfolioThemeOverride).not.toContain("rgba(var(--card-rgb)");

    const sharedThemeHeader = APP_CSS_SRC.slice(
      APP_CSS_SRC.indexOf('[data-rd="1"] .tabStickyHeader,'),
      APP_CSS_SRC.indexOf('[data-rd="1"] .portfolioSectionTab'),
    );
    expect(sharedThemeHeader).toContain("border-bottom: 0 !important");
    expect(sharedThemeHeader).not.toContain("border-bottom: 1px");
  });

  it("fades scrolled content beneath the sticky tab menu instead of hard-clipping it", () => {
    expect(SRC).toContain('pane.classList.toggle("tabContentScrolled", nextY > 8)');
    expect(SRC).toContain('pane.classList.remove("tabContentScrolled")');
    expect(GLOBALS_SRC).toContain(".tabStickyHeader::after");
    expect(GLOBALS_SRC).toContain(".tabContentScrolled .tabStickyHeader::after { opacity: 1; }");
    expect(GLOBALS_SRC).toContain(".tabMenusHidden .tabStickyHeader::after { opacity: 0; }");
  });

  it("keeps the desktop rail icons specific to the investment decision workflow", () => {
    expect(ICON_SRC).toContain("portfolio: ChartNoAxesCombined");
    expect(ICON_SRC).toContain("ideas: ScanSearch");
    expect(ICON_SRC).toContain("plan: Waypoints");
    expect(ICON_SRC).toContain("watch: Activity");
    expect(ICON_SRC).toContain("saved: Library");
    expect(ICON_SRC).toContain("goal: Target");
    expect(APP_RAIL_SRC).toContain('plan: "plan"');
    expect(APP_RAIL_SRC).not.toContain('plan: "goal"');
  });

  it("does not expose Today as primary chrome after the portfolio-first nav cleanup", () => {
    const mobileBottom = SRC.slice(SRC.indexOf('className="mobileBottomBar"'));
    expect(mobileBottom).not.toContain('navigate("updates")');
    expect(mobileBottom).not.toMatch(/>\s*Today\s*</);
    expect(APP_RAIL_SRC).not.toContain("VIEW_TITLES.updates");
  });

  it("removes stale demo-mode copy from primary and mobile chrome", () => {
    expect(TOP_NAV_SRC).not.toContain("onOpenDemoTour");
    expect(APP_RAIL_SRC).not.toContain("onOpenDemoTour");
    expect(TOP_NAV_SRC).not.toContain("Show demo tour");
    expect(APP_RAIL_SRC).not.toContain("Tour / Sign-up / Exit");
    const drawer = SRC.slice(SRC.indexOf('className="mobileMenuSheetBrand"'));
    expect(drawer).not.toContain('demo_tour_reopened", { source: "mobile_menu"');
    expect(drawer).not.toMatch(/>\s*Help\s*<\/button>/);
    expect(EMPTY_STATE_SRC).toContain("Sample portfolio mode");
    expect(CHAT_PROVIDER_SRC).toContain("Sample portfolio mode.");
    expect(WELCOME_CARD_SRC).toContain("Start with rough values or import your holdings.");
    expect(EMPTY_STATE_SRC).not.toContain("You're exploring");
    expect(CHAT_PROVIDER_SRC).not.toContain("You're exploring");
    expect(WELCOME_CARD_SRC).not.toContain("You're exploring");
  });

  it("does not mount the retired demo popup", () => {
    expect(SRC).not.toContain("DemoWelcomeBanner");
  });

  it("hides the server-rendered landing page while the authenticated app is active", () => {
    expect(AUTH_LOADER_SRC).not.toContain('document.body.classList.add("dawo-app-active")');
    expect(AUTH_APP_SRC).toContain('document.body.classList.add("dawo-app-active")');
    expect(AUTH_APP_SRC).toContain('document.body.classList.remove("dawo-app-active")');
    expect(AUTH_APP_SRC).toContain("if (!showApp) return;");
    expect(GLOBALS_SRC).toContain("body.dawo-app-active .landing");
    expect(GLOBALS_SRC).toContain("display: none !important");
  });

  it("does not let portfolio routing clobber an open symbol board", () => {
    expect(SRC).toContain('screen === "portfolio" && !selectedSymbol && !boardSymbol && !compareSyms');
    expect(SRC).toContain("[screen, selectedSymbol, boardSymbol, compareSyms, panelDispatch, rd]");
  });

  it("keeps the mobile ask dock available on symbol and compare reads", () => {
    const dock = SRC.slice(SRC.indexOf("mobileAskDock"));
    expect(SRC).toContain('selectedSymbol ? `Ask about ${selectedSymbol.symbol}…`');
    expect(SRC).toContain('compareSyms ? `Ask about ${compareSyms.join(" vs. ")}…`');
    expect(dock).toContain("mobileAskDockExpanded");
    expect(dock).toContain("mobileAskDockInput");
    expect(SRC).toContain("sendMessage(text");
    expect(SRC).not.toContain("!selectedSymbol && !compareSyms && (");
  });

  it("does not let persisted mobile chat cover explicit content deep links", () => {
    expect(CHAT_PROVIDER_SRC).toContain("explicitContentRoute");
    expect(CHAT_PROVIDER_SRC).toContain('window.location.hash !== "#"');
    expect(CHAT_PROVIDER_SRC).toContain('localStorage.setItem("dawo_chat_drawer", "0")');
    expect(CHAT_PROVIDER_SRC).toContain("setChatDrawerOpen(false)");
  });

  it("keeps public read copy free of internal model-version language", () => {
    expect(EXPECTATIONS_SRC).not.toContain("earlier days measured a different line");
    expect(EXPECTATIONS_SRC).not.toContain("m.rederived.from_version");
    expect(EXPECTATIONS_SRC).not.toMatch(/v\d+\s*→\s*v\d+/);
    expect(EXPECTATIONS_SRC).toContain("The model was refreshed on");
  });

  it("uses one desktop canvas without changing the saved chat width", () => {
    expect(SRC).toContain('style={{ width: copilotWidth }}');
    expect(SRC).not.toContain("Math.min(copilotWidth, 380)");
    expect(SRC).not.toContain("effectiveCopilotWidth");
    expect(SRC).not.toContain("proofFirstDemoPortfolio");
    const desktopSurfaces = APP_CSS_SRC.slice(
      APP_CSS_SRC.indexOf('[data-rd="1"] .desktopCopilotCol'),
      APP_CSS_SRC.indexOf('[data-rd="1"] .resizeHandle'),
    );
    expect(desktopSurfaces.match(/background:\s*var\(--workspace-canvas\)/g)).toHaveLength(2);
    expect(desktopSurfaces).not.toContain("background: var(--workspace-panel)");
  });

  it("keeps Plan as a guided workspace beside stage-aware chat", () => {
    expect(SRC).toContain("const [planAssistantContext");
    expect(SRC).toContain("onAssistantContextChange={setPlanAssistantContext}");
    expect(SRC).toContain("planAssistantContext={activePlanAssistantContext}");
    expect(SRC).not.toContain("Math.min(copilotWidth, 420)");
    expect(PLAN_SCREEN_SRC).toContain("onAssistantContextChange?.");
    expect(PLAN_SCREEN_SRC).not.toContain("PlanWorkflowHeader");
    expect(PLAN_SCREEN_SRC).toContain("PlanAdaptiveGuide");
    expect(PLAN_SCREEN_SRC).toContain("jumpToTargetBuilder");
    expect(PLAN_SCREEN_SRC).toContain("getTrueConcentration");
    expect(PLAN_SCREEN_SRC).toContain("getTransitionPath");
    expect(PLAN_SCREEN_SRC).toContain("DecisionFocusWorkspace");
    expect(PLAN_SCREEN_SRC).toContain("Understanding priority");
    expect(PLAN_SCREEN_SRC).toContain("How strong is the evidence?");
    expect(PLAN_SCREEN_SRC).toContain("Examine the evidence or act when ready");
    expect(PLAN_SCREEN_SRC).toContain("data-active-plan-decision");
    expect(PLAN_ADAPTIVE_GUIDE_SRC).not.toContain("Portfolio-aware workflow");
    expect(PLAN_ADAPTIVE_GUIDE_SRC).toContain("data-plan-guide-primary");
    expect(PLAN_ADAPTIVE_GUIDE_SRC).toContain("Decide how much of that is intentional");
    expect(PLAN_ADAPTIVE_GUIDE_SRC).toContain("Tax data");
    expect(EMPTY_STATE_SRC).toContain("planAssistantContext");
    expect(COPILOT_PANEL_SRC).toContain('rightView === "plan" ? "strategy"');
    expect(COPILOT_PANEL_SRC).toContain("planPlaceholder(planAssistantContext)");
    expect(COPILOT_PANEL_SRC).toContain("data-ask-dawo-context");
    expect(COPILOT_PANEL_SRC).not.toContain("Active decision attached");
    expect(CONTEXTUAL_SUGGESTIONS_SRC).not.toContain("attached decision context");
    expect(CONTEXTUAL_SUGGESTIONS_SRC).not.toContain("attached evidence");
    expect(CONTEXTUAL_SUGGESTIONS_SRC).not.toContain("attached research");
    expect(CONTEXTUAL_SUGGESTIONS_SRC).not.toContain("attached lot timing");
    expect(CONTEXTUAL_SUGGESTIONS_SRC).toContain("planChips(holdings, ctx.planAssistantContext)");
  });

  it("keeps Plan gates actionable instead of dead-ending", () => {
    expect(STAGE_RAIL_SRC).toContain('label: "Prepare"');
    expect(STAGE_RAIL_SRC).toContain('label: "Examine"');
    expect(STAGE_RAIL_SRC).toContain('label: "Decide"');
    expect(STAGE_RAIL_SRC).toContain('label: "Follow-up"');
    expect(STAGE_RAIL_SRC).toContain("DecisionActionStepper");
    expect(STAGE_RAIL_SRC).toContain("Choose a target before comparing routes.");
    expect(STAGE_RAIL_SRC).toContain("Choose a route before recording the decision.");
    expect(STAGE_RAIL_SRC).not.toContain("notice={lockedNotice}");
    expect(STAGE_RAIL_SRC).not.toContain("Choose a target before Compare can price it or Record & watch can save it.");
    expect(POLICY_STAGE_SRC).toContain("const needsRevisit = revisit.length === 0");
    expect(POLICY_STAGE_SRC).toContain("Use 10% as a single-company limit");
    expect(POLICY_STAGE_SRC).toContain("Build target mix");
    expect(POLICY_STAGE_SRC).toContain("Keep current mix and price this limit");
    expect(POLICY_STAGE_SRC).toContain("accepted_route");
    expect(LAB_STAGE_SRC).toContain("Shape the target Dawo should price");
    expect(LAB_STAGE_SRC).toContain("What should this portfolio hold on purpose?");
    expect(LAB_STAGE_SRC).toContain("Keep the current mix");
    expect(LAB_STAGE_SRC).toContain("Start from a researched mix");
    expect(LAB_STAGE_SRC).toContain("Build a custom target");
    expect(LAB_STAGE_SRC).toContain('className="targetAnalysisDisclosure"');
    expect(CLIENT_SRC).toContain("account_id=");
    expect(PATH_STAGE_SRC).toContain("No transition under this target");
    expect(PATH_STAGE_SRC).toContain("onBackToPolicy");
    expect(PATH_STAGE_SRC).toContain("Adjust target");
    expect(POLICY_DOCUMENT_SRC).toContain("Investment Decision Record");
    expect(POLICY_DOCUMENT_SRC).toContain("decision_record_exported");
    expect(PLAN_SCREEN_SRC).toContain("decision_personal_insight_viewed");
    expect(PLAN_SCREEN_SRC).toContain("decision_consequence_viewed");
    expect(POLICY_STAGE_SRC).toContain("decision_record_saved");
  });

  it("keeps Plan route copy, empty-policy reads, and mobile containment from regressing", () => {
    expect(PATH_STAGE_SRC).toContain("routeNarrativeFor");
    expect(PATH_STAGE_SRC).toContain("RouteDecisionSummary");
    expect(PATH_STAGE_SRC).toContain("Binding trade-off");
    expect(PATH_STAGE_SRC).toContain("onRouteSelected");
    expect(PATH_STAGE_SRC).toContain("data-selected-route");
    expect(PATH_STAGE_SRC).toContain("Choose a route first");
    expect(TRACKING_STAGE_SRC).toContain("Accepted route");
    expect(PATH_STAGE_SRC).toContain("fastest route is also the lowest explicit cost");
    expect(PATH_STAGE_SRC).not.toContain("They differ only in how fast you take the tax");
    expect(PATH_STAGE_SRC).toContain("isGenericRouteTradeoffNote");
    expect(CLIENT_SRC).toContain("soft404: true");
    expect(POLICY_STAGE_SRC).toContain("if (cancelled) return");
    expect(POLICY_STAGE_SRC).toContain("setIps(null)");
    expect(POLICY_STAGE_SRC).toContain("PolicyContextCard");
    expect(POLICY_STAGE_SRC).toContain("Inputs to this target");
    expect(POLICY_STAGE_SRC).toContain("DecisionRecordPreview");
    expect(POLICY_STAGE_SRC).toContain("Decision record");
    expect(POLICY_STAGE_SRC).toContain("Review record details");
    expect(DECISION_IMPACT_PANEL_SRC).toContain("What Dawo found");
    expect(DECISION_IMPACT_PANEL_SRC).toContain("decisionDeltaInsight");
    expect(DECISION_IMPACT_PANEL_SRC).toContain("InsightFeedback");
    expect(DECISION_IMPACT_PANEL_SRC).toContain("decisionChecklist");
    expect(DECISION_IMPACT_PANEL_SRC).toContain("Decision readout");
    expect(DECISION_IMPACT_PANEL_SRC).toContain("What Dawo can trust, and what still needs a choice.");
    expect(DECISION_IMPACT_PANEL_SRC).toContain("nextActionFromChecklist");
    expect(POLICY_STAGE_SRC).toContain('aria-label="Decision rationale"');
    expect(TRACKING_STAGE_SRC).toContain('plan.target?.risk_point?.trim() || "Target mix"');
    expect(TRACKING_STAGE_SRC).toContain("DecisionMonitoringSummary");
    expect(TRACKING_STAGE_SRC).toContain("What Dawo will watch");
    expect(TRACKING_STAGE_SRC).toContain("The record is now a set of monitoring jobs, not a note.");
    expect(PLAN_SCREEN_SRC).toContain("decisionImpact={hasConcentrationDecision ? decisionImpact : null}");
    expect(TRACKING_STAGE_SRC).toContain("Written into this plan");
    expect(TRACKING_STAGE_SRC).toContain("From this portfolio and route");
    expect(POLICY_STAGE_SRC).toContain("route?.lots_approaching_long_term?.length");
    expect(TRACKING_STAGE_SRC).toContain("route?.lots_approaching_long_term?.length");
    expect(COST_TO_REDUCE_SRC).toContain("onMapLoaded?.(loaded)");
    expect(TRACKING_STAGE_SRC).not.toContain('plan.target?.risk_point ?? "—"');
    expect(PLAN_SCREEN_SRC).toContain("Reset sample decision");
    expect(GLOBALS_SRC).toContain(".mobileContentZone [data-plan-screen]");
    expect(GLOBALS_SRC).toContain("overflow-x: hidden");
  });

  it("keeps the manual big-position check inside authenticated onboarding", () => {
    expect(PORTFOLIO_SCREEN_SRC).toContain("ManualConcentrationCheck");
    expect(PORTFOLIO_SCREEN_SRC).toContain("Run quick check");
    expect(PORTFOLIO_SCREEN_SRC).toContain("onOpenQuickCheck");
    expect(PORTFOLIO_SCREEN_SRC).toContain('variant="app"');
    expect(WELCOME_CARD_SRC).toContain("Run an optional big-position check");
    expect(WELCOME_CARD_SRC).toContain("MANUAL_CHECK_COMPLETED_EVENT");
    expect(WELCOME_CARD_SRC).toContain("Build your first review brief");
    expect(WELCOME_CARD_SRC).toContain("Add your next wealth review");
    expect(WELCOME_CARD_SRC).not.toContain("Set your investment goal");
  });

  it("explicit screen navigation clears stale symbol boards", () => {
    const hashHandler = SRC.slice(SRC.indexOf("const onHash = () =>"), SRC.indexOf('window.addEventListener("hashchange"'));
    expect(hashHandler).toContain("setBoardSymbol(null);");
    expect(hashHandler).toContain("setBoardContext(null);");
    expect(hashHandler).toContain("rightViewForHashState(parsed)");

    const navigateBlock = SRC.slice(SRC.indexOf("const navigate = useCallback"), SRC.indexOf("// C1"));
    expect(navigateBlock).toContain("setBoardSymbol(null);");
    expect(navigateBlock).toContain("setBoardContext(null);");
    expect(navigateBlock).toContain('panelDispatch({ action: "clear_focus" })');
  });

  it("mounts only the active responsive surface and checkpoints decisions before research", () => {
    expect(SRC).toContain("{isMobileViewport ? canvasDefaultScreen : null}");
    expect(SRC).toContain("{!isMobileViewport && (");
    const researchOpen = PLAN_SCREEN_SRC.slice(
      PLAN_SCREEN_SRC.indexOf("const openDecisionResearch"),
      PLAN_SCREEN_SRC.indexOf("React.useEffect(() =>", PLAN_SCREEN_SRC.indexOf("const openDecisionResearch")),
    );
    expect(researchOpen).toContain("if (decisionWorkspaceSnapshot) rememberDecisionWorkspace(decisionWorkspaceSnapshot);");
    expect(researchOpen.indexOf("rememberDecisionWorkspace(decisionWorkspaceSnapshot)")).toBeLessThan(
      researchOpen.indexOf("onOpenResearch(symbol"),
    );
    const closeBoard = SRC.slice(SRC.indexOf("const closeBoard"), SRC.indexOf("const changeView"));
    expect(closeBoard).toContain("rememberDecisionWorkspace");
    expect(closeBoard).toContain('const returnView = decision ? "plan"');
    expect(closeBoard).toContain('? { screen: "strategy" as Screen, hash: "strategy" }');
  });

  it("explains a selected decision when it differs from Dawo's top rank", () => {
    expect(PLAN_SCREEN_SRC).toContain("const rankIndex = candidates.findIndex");
    expect(PLAN_SCREEN_SRC).toContain("Understanding priority {rank}");
    expect(PLAN_SCREEN_SRC).toContain("Portfolio priority");
    expect(PLAN_SCREEN_SRC).toContain('aria-pressed={candidate.id === activeCandidate.id}');
    expect(PLAN_SCREEN_SRC).not.toContain("Dawo would start with ${lead.title}");
  });

  it("keeps a compact decision switcher in Understand so later stages stay focused", () => {
    expect(PLAN_SCREEN_SRC).toContain('{stage === "lab" && rawDecisionCandidates.length > 0 && !decisionIntent && !taxMapFirstMode && (');
    expect(PLAN_SCREEN_SRC).toContain("<DecisionPrioritySwitcher");
    expect(PLAN_SCREEN_SRC).not.toContain("<DecisionQueue");
    expect(PLAN_SCREEN_SRC).toContain("Change decision");
  });

  it("lets an explicit tax-map deep link take priority over ranked decisions", () => {
    expect(PLAN_SCREEN_SRC).toContain('(taxMapFirstMode || decisionCandidates.length === 0)');
    expect(PLAN_SCREEN_SRC).toContain('activeDecisionCandidate && !decisionIntent && !taxMapFirstMode');
    expect(PLAN_SCREEN_SRC).toContain('!decisionIntent && !taxMapFirstMode && hasConcentrationDecision');
  });
});
