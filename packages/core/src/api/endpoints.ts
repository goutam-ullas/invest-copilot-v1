/**
 * Live-surface API endpoints (Portfolio · Opportunities · Symbol · Watchlist),
 * ported from apps/web/src/lib/client.ts onto the adapter-routed `request()`.
 *
 * Differences from web: no `directBackend` flag (mobile always hits the backend
 * directly via the adapter base URL), and no in-process memo cache (the mobile
 * app caches at the screen layer with TanStack Query).
 */
import { request } from "./http";
import type {
  AnalystLatestResponse,
  AnalystLatestBundleResponse,
  AnalystResearchResponse,
  IdeasTodayResponse,
  PortfolioMetricsResponse,
  PortfolioPositionsResponse,
  PortfolioXrayResponse,
  WatchlistSymbolsResponse,
  WatchlistResponse,
  ForensicSignalsResponse,
  ForwardModelResponse,
  MacroSnapshot,
  EnrichedHolding,
  PortfolioRiskAnalyticsResponse,
  StockPriceHistoryResponse,
  PortfolioPerfResponse,
  FactorExposureResponse,
  SymbolLookupResponse,
  AccountInfo,
  ChatSession,
  MorningBrief,
  InsightsFeedResponse,
  OpportunitiesResponse,
  NlScreenResponse,
  NotificationsResponse,
  NewMoneyResponse,
  InvestmentGoal,
  InvestmentGoalsResponse,
  ConsensusTrendResponse,
  SymbolTrackRecord,
  StockCompsResponse,
  InsiderSignalsResponse,
  ChartNarrativeResponse,
} from "../types";

/** Build a `?a=b&c=d` suffix, dropping null/undefined values. */
function qs(params: Record<string, string | number | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== null && v !== undefined && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

/* ── Today / morning brief ─────────────────────────────────────────── */
export function getMorningBrief() {
  return request<MorningBrief>(`/advisor/brief/morning`);
}

/** Mark the morning brief read (streaks are disabled in prod — fire-and-forget). */
export function markBriefRead() {
  return request<{
    ok: boolean;
    streak?: { current: number; longest: number; frost_available?: boolean };
    already_read?: boolean;
    skipped?: string;
  }>(`/advisor/brief/morning/read`, { method: "POST", body: {} });
}

/* ── Insights "what changed" feed (Today change-feed) ──────────────── */
export function getInsightsFeed(sinceDays = 7, limit = 50) {
  return request<InsightsFeedResponse>(
    `/advisor/insights/feed${qs({ since_days: sinceDays, limit })}`,
  );
}
export function getInsightsUnreadCount() {
  return request<{ ok: boolean; count: number }>(`/advisor/insights/unread-count`);
}
export function viewInsight(id: number) {
  return request<{ ok: boolean }>(`/advisor/insights/${id}/view`, { method: "POST" });
}
export function actOnInsight(id: number) {
  return request<{ ok: boolean }>(`/advisor/insights/${id}/act`, { method: "POST" });
}
export function reactToInsight(id: number, reaction: "useful" | "not_useful") {
  return request<{ ok: boolean; reaction: string }>(
    `/advisor/insights/${id}/react`,
    { method: "POST", body: { reaction } },
  );
}
export function dismissAdvisorInsight(id: number) {
  return request<{ ok: boolean }>(`/advisor/insights/${id}/dismiss`, { method: "POST" });
}

/* ── Unified opportunities (channel-bucketed; carries channel + held) ── */
export function opportunities(limit = 20, region?: string | null) {
  return request<OpportunitiesResponse>(
    `/engines/opportunities${qs({ limit, region })}`,
  );
}

/* ── Notifications (engagement bell) ──────────────────────────────── */
export function getNotifications(limit = 50, onlyUnread = false) {
  return request<NotificationsResponse>(
    `/engines/notifications${qs({ limit, only_unread: onlyUnread ? "true" : undefined })}`,
  );
}
export function markNotificationRead(id: number) {
  return request<{ ok: boolean; updated?: boolean }>(`/engines/notifications/${id}/read`, { method: "POST" });
}
export function dismissNotification(id: number) {
  return request<{ ok: boolean; updated?: boolean }>(`/engines/notifications/${id}/dismiss`, { method: "POST" });
}

/* ── New-money allocator (Pro) ────────────────────────────────────── */
export function newMoneyAllocation(amount: number, accountId?: string | null, region = "us") {
  return request<NewMoneyResponse>(
    `/portfolio/new-money${qs({ amount, account_id: accountId, region })}`,
  );
}

/* ── Analyst (verdict research) ────────────────────────────────────── */
export function analystLatest(limit = 20, region?: string | null) {
  return request<AnalystLatestResponse>(`/engines/analyst/latest${qs({ limit, region })}`);
}
export function analystLatestBundle(limit = 20, ideasLimit = 10, region?: string | null) {
  return request<AnalystLatestBundleResponse>(
    `/engines/analyst/latest-bundle${qs({ limit, ideas_limit: ideasLimit, region })}`,
  );
}
export function analystResearch(symbol: string, region?: string | null) {
  return request<AnalystResearchResponse>(
    `/engines/analyst/research${qs({ symbol, region })}`,
  );
}

/* ── Opportunities / ideas ─────────────────────────────────────────── */
export function ideasToday(limit = 10, region?: string | null) {
  return request<IdeasTodayResponse>(`/engines/ideas/today${qs({ limit, region })}`);
}

/* ── Portfolio ─────────────────────────────────────────────────────── */
export function portfolioMetrics(
  window: PortfolioMetricsResponse["window"] = "year",
  accountId?: string | null,
  region?: string | null,
) {
  return request<PortfolioMetricsResponse>(
    `/portfolio/metrics${qs({ window, account_id: accountId, region })}`,
    { timeoutMs: 45_000 },
  );
}
export function portfolioPositions(accountId?: string | null, region?: string | null) {
  return request<PortfolioPositionsResponse>(
    `/portfolio/positions${qs({ account_id: accountId, region })}`,
  );
}
export function portfolioXray(accountId?: string, region?: string, displayCurrency?: string) {
  return request<PortfolioXrayResponse>(
    `/portfolio/xray${qs({ account_id: accountId, region, display_currency: displayCurrency })}`,
    { timeoutMs: 45_000 },
  );
}

/* ── Watchlist ─────────────────────────────────────────────────────── */
export function watchlistGetSymbols(region?: string | null) {
  return request<WatchlistSymbolsResponse>(`/portfolio/watchlist/symbols${qs({ region })}`);
}
export function watchlistGet(region?: string | null) {
  return request<WatchlistResponse>(`/portfolio/watchlist${qs({ region })}`);
}
export function watchlistAdd(symbol: string, notes?: string | null, region?: string | null) {
  return request<{ ok: boolean; symbol: string; already_exists: boolean }>(
    "/portfolio/watchlist",
    { method: "POST", body: { symbol, notes: notes ?? null, region: region ?? "us" } },
  );
}
export function watchlistRemove(symbol: string, region?: string | null) {
  return request<{ ok: boolean; deleted: boolean }>(
    `/portfolio/watchlist/${encodeURIComponent(symbol)}${qs({ region })}`,
    { method: "DELETE" },
  );
}

/* ── Account ── */
/** Permanently delete the user's account + all data. `confirmation` must equal "DELETE". */
export function deleteAccount(confirmation: string) {
  return request<{ ok: boolean; tables_cleaned?: number }>(
    "/auth/delete-account",
    { method: "POST", body: { confirmation } },
  );
}

/* ── Symbol deep-dive enrichment (financials / valuation / risk tabs) ── */
export function stockForensic(symbol: string) {
  return request<ForensicSignalsResponse>(`/engines/forensic/${symbol.toUpperCase()}`);
}
export function stockForwardModel(symbol: string, region = "us") {
  return request<ForwardModelResponse>(`/engines/forward-model/${symbol.toUpperCase()}${qs({ region })}`);
}
export function fetchEarningsHistory(symbol: string) {
  return request<unknown>(`/engines/earnings/${encodeURIComponent(symbol)}/history`);
}
export function fetchFilingRisks(symbol: string) {
  return request<unknown>(`/engines/analyst/filing-risks${qs({ symbol })}`);
}
export function fetchGuidanceTrajectory(symbol: string, n = 4) {
  return request<unknown>(`/engines/analyst/guidance-trajectory${qs({ symbol, n })}`);
}
export function fetchSegments(symbol: string, n = 4) {
  return request<unknown>(`/engines/analyst/segments${qs({ symbol, n })}`);
}
export function fetchFinancialsHistory(symbol: string, years = 8) {
  return request<unknown>(`/engines/analyst/financials-history${qs({ symbol, years })}`);
}
/** Sell-side consensus (analyst ratings + price targets + estimate trends). */
export function consensusTrend(symbol: string) {
  return request<ConsensusTrendResponse>(`/engines/consensus-trend/${symbol.toUpperCase()}`);
}
/** Per-symbol track record ("Dawo's calls: X of Y right"). Public route. */
export function symbolTrackRecord(symbol: string, horizon = "12mo") {
  return request<SymbolTrackRecord>(
    `/track-record/${encodeURIComponent(symbol)}${qs({ horizon })}`,
  );
}
/** Peer comps — target vs peer-median valuation multiples. */
export function stockComps(symbol: string, region?: string | null) {
  return request<StockCompsResponse>(`/engines/stock/comps${qs({ symbol, region })}`);
}
/** Insider activity (exec/director net buys). Pro-gated on the backend. */
export function stockInsider(symbol: string, region = "us") {
  return request<InsiderSignalsResponse>(`/engines/insider/${symbol.toUpperCase()}${qs({ region })}`);
}
/** Chart narrative — market-adjusted move attribution + a plain-English summary. */
export function stockChartNarrative(symbol: string, window = "year", region?: string | null) {
  return request<ChartNarrativeResponse>(
    `/engines/stock/chart-narrative${qs({ symbol, window, region })}`,
  );
}
export function stockPriceHistory(symbol: string, window = "year", region?: string | null) {
  return request<StockPriceHistoryResponse>(
    `/engines/stock/price-history${qs({ symbol, window, region })}`,
  );
}

/* ── Macro ────────────────────────────────────────────────────────── */
export function fetchMacroSnapshot(region = "US") {
  return request<MacroSnapshot>(`/engines/macro/snapshot${qs({ region })}`);
}

/* ── Portfolio enrichment ─────────────────────────────────────────── */
export function enrichedHoldings(region = "us", accountId?: string | null) {
  return request<{ ok: boolean; holdings: EnrichedHolding[] }>(
    `/portfolio/enriched-holdings${qs({ region, account_id: accountId })}`,
    { timeoutMs: 90_000 },
  );
}
export function portfolioRiskAnalytics(accountId?: string | null) {
  return request<PortfolioRiskAnalyticsResponse>(
    `/portfolio/risk-analytics${qs({ account_id: accountId })}`,
    { timeoutMs: 45_000 },
  );
}

/* ── Portfolio performance ───────────────────────────────────────── */
export function portfolioPerformance(
  window = "year",
  accountId?: string | null,
  region?: string | null,
  benchmarks: string[] = ["SPY"],
  opts: { includeSummary?: boolean } = {},
) {
  const params: Record<string, string | number | null | undefined> = {
    window,
    account_id: accountId,
    region,
  };
  if (benchmarks.length) params.benchmarks = benchmarks.join(",");
  if (!opts.includeSummary) params.include_summary = "false";
  return request<PortfolioPerfResponse>(
    `/portfolio/performance${qs(params)}`,
    { timeoutMs: 30_000 },
  );
}

/* ── Portfolio factor exposure ───────────────────────────────────── */
export function portfolioFactorExposure(accountId?: string | null) {
  return request<FactorExposureResponse>(
    `/portfolio/factor-exposure${qs({ account_id: accountId })}`,
    { timeoutMs: 60_000 },
  );
}

/* ── Portfolio accounts ──────────────────────────────────────────── */
export function portfolioAccounts() {
  return request<{ ok: boolean; accounts: AccountInfo[] }>("/portfolio/accounts");
}

/* ── Position management ─────────────────────────────────────────── */
export function addPosition(symbol: string, qty: number, avgCost: number, accountId?: string | null) {
  return request<{ ok: boolean; symbol: string }>(
    `/portfolio/positions${qs({ account_id: accountId })}`,
    { method: "POST", body: { symbol, qty, avg_cost: avgCost } },
  );
}

/* ── Symbol lookup ───────────────────────────────────────────────── */
export function symbolLookup(q: string, region?: string | null, limit = 8) {
  return request<SymbolLookupResponse>(
    `/engines/symbol-lookup${qs({ q, limit, region })}`,
  );
}

/* ── Sector research ─────────────────────────────────────────────── */
export function sectorResearch() {
  return request<any>("/engines/sector-research");
}
export function sectorDetail(sector: string) {
  return request<any>(`/engines/sector-research/${encodeURIComponent(sector)}`);
}

/* ── NL Screener ─────────────────────────────────────────────────── */
export function nlScreen(query: string, region = "us") {
  return request<NlScreenResponse>(
    `/portfolio/nl-screen${qs({ region })}`,
    { method: "POST", body: { query } },
  );
}

/* ── Action plan ────────────────────────────────────────────────── */
export function portfolioActionPlan(accountId?: string | null, region = "us") {
  return request<any>(
    `/portfolio/action-plan${qs({ account_id: accountId, region })}`,
    { timeoutMs: 30_000 },
  );
}

/* ── IPO ─────────────────────────────────────────────────────────── */
export function ipoCalendar() {
  return request<any>("/engines/ipo/calendar");
}
export function ipoResearch(symbol: string) {
  return request<any>(`/engines/ipo/research/${symbol.toUpperCase()}`);
}
export function ipoInfo(symbol: string) {
  return request<any>(`/engines/ipo/info/${symbol.toUpperCase()}`);
}

/* ── Tax ─────────────────────────────────────────────────────────── */
export function getTaxUnrealized(accountId?: string | null) {
  return request<any>(
    `/portfolio/tax/unrealized${qs({ account_id: accountId })}`,
  );
}
export function getTaxHarvestCandidates(accountId?: string | null) {
  return request<any>(
    `/portfolio/tax/harvest-candidates${qs({ account_id: accountId })}`,
  );
}
export function getTaxLiability(accountId?: string | null) {
  return request<any>(
    `/portfolio/tax/liability${qs({ account_id: accountId })}`,
  );
}

/* ── Broker connect ──────────────────────────────────────────────── */
export function snaptradeConnectUrl(accountId?: string | null) {
  return request<{ redirect_url: string; state: string }>(
    `/portfolio/brokers/snaptrade/connect-url${qs({ account_id: accountId })}`,
    { method: "POST" },
  );
}
export function snaptradeCallback(authorizationId: string) {
  return request<{ ok: boolean; connections_created: number }>(
    "/portfolio/brokers/snaptrade/callback",
    { method: "POST", body: { authorization_id: authorizationId } },
  );
}
export function snaptradeResolvePending() {
  return request<{ ok: boolean; connections_created: number; status: string }>(
    "/portfolio/brokers/snaptrade/resolve-pending",
    { method: "POST" },
  );
}

/* ── Feedback ────────────────────────────────────────────────────── */
export function sendFeedback(body: { category: string; message: string; page?: string }) {
  return request<{ ok: boolean }>("/feedback", { method: "POST", body });
}

/* ── Goals ────────────────────────────────────────────────────────── */
export function fetchGoals() {
  return request<InvestmentGoalsResponse>("/portfolio/goals");
}
export function upsertGoal(data: {
  name: string;
  goal_type?: string;
  target_amount: number;
  timeline_years: number;
  monthly_contribution?: number;
  current_value?: number;
  priority?: number;
  risk_tolerance?: string;
}) {
  return request<{ ok: boolean; goal?: InvestmentGoal; id?: number; error?: string }>(
    "/portfolio/goals",
    { method: "POST", body: data },
  );
}
export function deleteGoal(goalId: number) {
  return request<{ ok: boolean; error?: string }>(
    `/portfolio/goals/${goalId}`,
    { method: "DELETE" },
  );
}

/* ── Chat sessions ─────────────────────────────────────────────── */
export function listChatSessions() {
  return request<{ sessions: ChatSession[] }>("/advisor/chat/sessions");
}
export function upsertChatSession(
  sessionId: string,
  data: { title?: string; last_message?: string; updated_at?: number },
) {
  return request<{ ok: boolean }>(
    `/advisor/chat/sessions/${sessionId}`,
    { method: "PUT", body: data },
  );
}
export function deleteChatSession(sessionId: string) {
  return request<{ ok: boolean }>(
    `/advisor/chat/sessions/${sessionId}`,
    { method: "DELETE" },
  );
}
export function getChatMessages(sessionId: string) {
  return request<{ messages: any[] }>(
    `/advisor/chat/sessions/${sessionId}/messages`,
  );
}
export function upsertChatMessages(sessionId: string, messages: any[]) {
  return request<{ ok: boolean }>(
    `/advisor/chat/sessions/${sessionId}/messages`,
    { method: "PUT", body: { messages } },
  );
}

// ─── User / preferences ───────────────────────────────────────────────────
export type NotifyCadence = "daily" | "weekly" | "off";
export type NotifyDepth = "concise" | "detailed";

export type MeResponse = {
  user_id: string;
  email: string | null;
  country_code?: string;
  display_currency?: string;
  locale?: string;
  onboarding_done?: boolean;
  notify_cadence?: NotifyCadence;
  notify_depth?: NotifyDepth;
  email_optout?: boolean;
} | null;

export type UserPreferencesPatch = {
  country_code?: string;
  display_currency?: string;
  locale?: string;
  onboarding_done?: boolean;
  notify_cadence?: NotifyCadence;
  notify_depth?: NotifyDepth;
  email_optout?: boolean;
};

export function getMe() {
  return request<MeResponse>("/auth/me");
}

export function updatePreferences(prefs: UserPreferencesPatch) {
  return request<{
    country_code?: string; display_currency?: string; locale?: string; onboarding_done?: boolean;
    notify_cadence?: NotifyCadence; notify_depth?: NotifyDepth; email_optout?: boolean;
  }>("/auth/preferences", { method: "PATCH", body: prefs });
}
