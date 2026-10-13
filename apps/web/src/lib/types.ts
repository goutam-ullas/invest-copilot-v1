// apps/web/src/lib/types.ts
import type { PriceDistribution } from "./symbolTypes";

export type RiskBand = "low" | "medium" | "high" | string;
export type ScreenerMode = "market_leaders" | "category_winners" | string;

// ── Debate agent types ──────────────────────────────────────────────────────

export type DebateSide = {
  narrative: string;
  conviction_score: number;
  key_arguments?: string[];
  key_risks?: string[];
  key_risks_acknowledged?: string[];
  target_upside_pct?: number;
  downside_target_pct?: number;
  bull_arguments_rebutted?: string[];
};

export type DebateAdjudication = {
  // v2 fields (adversarial pipeline)
  view?: string;
  thesis?: string;
  bull_cases?: Array<{ title?: string; body?: string }>;
  bear_cases?: Array<{ title?: string; body?: string }>;
  base_cases?: Array<{ title?: string; body?: string }>;
  // Legacy fields (backward compat)
  net_view?: string;
  net_thesis?: string;
  why_bull_wins?: string | null;
  why_bear_wins?: string | null;
  action?: string;
  // Shared fields
  conviction?: number;
  probability_bull?: number;
  key_disagreements?: string[];
  target_upside_pct?: number;
  primary_risk?: string;
};

export type DebateOutput = {
  bull: DebateSide;
  bear: DebateSide;
  adjudication: DebateAdjudication;
  probability_bull: number;
};

export type ScreenerConfig = {
  [k: string]: any; // allow id, updated_at, etc.

  region?: string | null;
  mode: ScreenerMode;
  mode_label?: string | null;

  w_growth: number;
  w_mom: number;
  w_value: number;
  w_quality: number;
  w_risk: number;

  rationale: string;
};

export type ScreenerConfigResponse = {
  config: ScreenerConfig;
};

export type ScreenerLatestMeta = {
  run_ts: string;
  universe_run_ts?: string | null;
  discovery_run_ts?: string | null;
  mode: string;
  mode_label?: string | null;
  region?: string | null;
  rationale?: string | null;

  w_growth?: number | null;
  w_mom?: number | null;
  w_value?: number | null;
  w_quality?: number | null;
  w_risk?: number | null;

  rows_written?: number | null;
  top_symbol?: string | null;
  top_name?: string | null;
  top_score?: number | null;
  top_risk_band?: string | null;
};

export type ScreenerLatestMetaResponse = {
  meta: ScreenerLatestMeta | null;
};

export type ScreenerRow = {
  symbol: string;
  name?: string | null;
  sector?: string | null;

  risk_band?: RiskBand | null;
  score_total?: number | null;

  mode?: string | null;
  mode_label?: string | null;
  rationale?: string | null;

  w_growth?: number | null;
  w_mom?: number | null;
  w_value?: number | null;
  w_quality?: number | null;
  w_risk?: number | null;
};

export type ScreenerLatestResponse = {
  count: number;
  results: ScreenerRow[];
};

export type AdvisorCandidate = {
  symbol: string;
  name?: string | null;
  risk_band?: RiskBand | null;
  score_total?: number | null;
  rationale?: string | null;
};

export type AdvisorResponse = {
  insight: string;
  key_points?: string[];
  candidates: AdvisorCandidate[];
  mode?: "llm" | "rules";
  style?: "conversational" | "structured" | string;
  session_id?: string | null;
};

export type SetScreenerResponse = {
  ok: boolean;
  config: ScreenerConfig;
  explanation: string;
  next_step: string;
  saved?: boolean;
  confidence?: number;
  followup?: string | null;
};

export type EngineRunResponse = {
  ok: boolean;
  message?: string;
  mode?: string | null;
  run_ts?: string;
  rows?: number;
  error?: string;
};

export type AnalystChecklist = {
  min_evidence?: boolean;
  evidence_chunk_count?: number;

  revenue_trend?: boolean;
  profitability_or_fcf?: boolean;
  balance_sheet_risk?: boolean;
  guidance_outlook?: boolean;

  [k: string]: any;
};

export type PriceSnapshot = {
  price?: number | null;
  currency?: string | null;
  asof_ts?: string | null;
  source?: string | null;
  beta?: number | null;
  "52w_high"?: number | null;
  "52w_low"?: number | null;
  div_yield?: number | null;
  market_cap?: number | null;
};

export type TargetRange = {
  available?: boolean;
  target_low?: number | null;
  target_base?: number | null;
  target_high?: number | null;
  method?: string | null;
  confidence?: number | null;
  notes?: string[] | null;
};

export type SellSideConsensus = {
  source?: string | null;
  rating?: "BUY" | "HOLD" | "SELL" | string | null;
  counts?: {
    strong_buy?: number | null;
    buy?: number | null;
    hold?: number | null;
    sell?: number | null;
    strong_sell?: number | null;
  } | null;
  target_mean?: number | null;
  target_low?: number | null;
  target_high?: number | null;
  target_median?: number | null;
  last_updated?: string | null;
};

export type ConsensusComparison = {
  model_view?: string | null;
  street_view?: string | null;
  agreement?: "agree" | "disagree" | "unknown" | string | null;
};

export type AnalystRankingRow = {
  run_ts?: string;
  screener_run_ts?: string;

  symbol: string;
  name?: string | null;
  sector?: string | null;

  view?: "POSITIVE" | "NEUTRAL" | "NEGATIVE" | string;
  conviction?: number | null;

  score?: number | null;

  rationale?: string | null;
  explanation_short?: string | null;
  rank?: number | null;

  checklist_json?: AnalystChecklist | null;
  price_snapshot?: PriceSnapshot | null;
  target_range?: TargetRange | null;
  upside_pct?: number | null;
  why_now?: string | null;
  what_changed?: {
    status?: "new" | "changed" | "unchanged" | string;
    summary?: string | null;
    rank_delta?: number | null;
    score_delta?: number | null;
    upside_delta?: number | null;
  } | null;
  confidence?: {
    overall?: number | null;
    grade?: string | null;
    target?: number | null;
    signals?: number | null;
  } | null;
  scenario?: {
    base?: number | null;
    bull?: number | null;
    bear?: number | null;
    available?: boolean | null;
    reason?: string | null;
  } | null;
  data_quality_v1?: {
    score?: number | null;
    label?: "high" | "medium" | "low" | string;
    freshness?: "fresh" | "aging" | "stale" | "unknown" | string;
    price_sanity?: string | null;
    reason_codes?: string[];
    provider_errors_count?: number | null;
    evidence_count?: number | null;
  } | null;
  disclosure?: string | null;
};

export type AnalystLatestResponse = {
  count: number;
  results: AnalystRankingRow[];
  disclosure?: string | null;
};

export type AnalystRunIdeasResponse = {
  ok: boolean;
  run?: EngineRunResponse | null;
  ideas?: IdeasTodayResponse | null;
  region?: string | null;
  disclosure?: string | null;
};

export type AnalystPipelineResponse = {
  ok: boolean;
  message?: string | null;
  region?: string | null;
  doc_limit?: number | null;
  top_n?: number | null;
  ideas_limit?: number | null;
};

export type AnalystLatestBundleResponse = {
  meta: AnalystLatestMeta | null;
  rankings: AnalystLatestResponse;
  ideas: IdeasTodayResponse;
  region?: string | null;
  disclosure?: string | null;
};

export type AnalystLatestMeta = {
  run_ts: string;
  screener_run_ts?: string | null;
  rows_written?: number | null;
  mode?: string | null;
  mode_label?: string | null;

  top_symbol?: string | null;
  top_name?: string | null;
  top_score?: number | null;
  top_view?: string | null;
  top_conviction?: number | null;
};

export type AnalystLatestMetaResponse = {
  meta: AnalystLatestMeta | null;
};

export type AnalystConfig = {
  min_evidence_docs: number;
  evidence_max_docs: number;
  evidence_excerpt_chars: number;
  facts_enabled: boolean;
  facts_max_periods: number;
  facts_min_points: number;
  facts_target_unit: string;
  facts_require_unit: boolean;
  llm_disabled: boolean;
};

export type AnalystConfigResponse = {
  config: AnalystConfig;
};

export type AnalystResearch = {
  run_ts?: string;
  screener_run_ts?: string;

  symbol: string;
  name?: string | null;
  sector?: string | null;

  view?: string | null;
  conviction?: number | null;

  thesis?: string | null;
  risks?: string | null;

  checklist_json?: AnalystChecklist | null;
  evidence_ids_json?: any[] | null;
  price_snapshot?: PriceSnapshot | null;
  target_range?: TargetRange | null;
  upside_pct?: number | null;
  why_now?: string | null;
  disclosure?: string | null;

  created_at?: string | null;

  [k: string]: any;
};

export type AnalystResearchResponse = {
  research: AnalystResearch | null;
  facts?: {
    availability?: Record<string, unknown> | null;
    signals_facts?: Record<string, unknown> | null;
    signals_merged?: Record<string, unknown> | null;
    series?: Record<string, unknown> | null;
  } | null;
  narrative?: {
    summary?: string | null;
    thesis?: string | null;
    risks?: string | null;
    quotes?: Array<{ doc_id?: number; quote?: string; why_it_matters?: string }> | null;
    catalysts?: string[] | null;
    red_flags?: string[] | null;
    bull_cases?: Array<{ title?: string; body?: string }> | null;
    bear_cases?: Array<{ title?: string; body?: string }> | null;
    base_cases?: Array<{ title?: string; body?: string }> | null;
  } | null;
  signals?: Record<string, unknown> | null;
  price_snapshot?: PriceSnapshot | null;
  /** Monte Carlo price distribution (KDE + quantiles), lifted from
   *  checklist_json by the /analyst/research shaper. Pro-gated. */
  price_distribution?: PriceDistribution | null;
  target_range?: TargetRange | null;
  upside_pct?: number | null;
  why_now?: string | null;
  scenarios?: {
    bear?: { price?: number; triggers?: string[] };
    base?: { price?: number; triggers?: string[] };
    bull?: { price?: number; triggers?: string[] };
  } | null;
  monitoring?: Record<string, unknown> | null;
  scorecard?: Record<string, number | string | null> | null;
  forensic?: Record<string, unknown> | null;
  valuation?: Record<string, unknown> | null;
  debate?: Record<string, unknown> | null;
  disclosure?: string | null;
};

export type AnalystIdea = {
  symbol: string;
  name?: string | null;
  sector?: string | null;
  view?: string | null;
  score?: number | null;
  conviction?: number | null;
  summary?: string | null;
  why_now?: string | null;
  key_risks?: string[] | null;
  falsifier?: string | null;
  evidence_ids?: number[] | null;
  evidence_quotes?: Array<{
    doc_id?: number | null;
    quote?: string | null;
    why_it_matters?: string | null;
  }>;
  signals?: Record<string, any> | null;
  price_signals?: Record<string, any> | null;
  price_sanity?: string | null;
  valuation_gap?: Record<string, any> | null;
  margin_of_safety?: number | null;
  sell_side_consensus?: SellSideConsensus | null;
  consensus_comparison?: ConsensusComparison | null;
  price_snapshot?: PriceSnapshot | null;
  target_range?: TargetRange | null;
  upside_pct?: number | null;
  model_version?: string | null;
  last_updated?: string | null;
  source_list?: string[] | null;
  disclosure?: string | null;
  fit_tags?: string[] | null;
  personalization_score?: number | null;
  methodology?: string | null;
  // Debate-enriched fields (adversarial pipeline)
  probability_bull?: number | null;
  primary_risk?: string | null;
  key_disagreements?: string[] | null;
  bull_cases?: Array<{ title?: string; body?: string }> | null;
  bear_cases?: Array<{ title?: string; body?: string }> | null;
  base_cases?: Array<{ title?: string; body?: string }> | null;
  debate_used?: boolean;
};

export type IdeasTodayResponse = {
  ok: boolean;
  run_ts?: string | null;
  ideas?: AnalystIdea[];
  error?: string | null;
  disclosure?: string | null;
};

// ── Unified Opportunities ────────────────────────────────────────────────

// Phase 7.23g taxonomy: highest_upside / portfolio_fit / goal_alignment /
// contrarian. high_conviction + momentum retained only as legacy aliases
// so old response payloads don't crash the UI during rollout.
export type OpportunityChannel =
  | "highest_upside"
  | "portfolio_fit"
  | "goal_alignment"
  | "contrarian"
  | "ipo_upcoming"      // IPO expected soon
  | "ipo_new"           // recently IPO'd (first 7 days)
  | "ipo_tracking"      // post-IPO tracking window
  | "high_conviction"   // legacy alias for highest_upside
  | "momentum";         // retired bucket

export type ScenarioProbabilities = {
  bull: number;  // 0.0-1.0 fraction
  base: number;
  bear: number;
};

// Macro Research Desk — Track A1 scenario-tilt provenance. Records how the
// current macro regime moved the bull/base/bear odds (e.g. shifted the bear
// scenario +5pp because the sector faces a regime headwind in this cycle).
// Persisted into thesis_json.checklist.macro_tilt. Present only when the tilt
// flag is on AND a tilt was applied. An EXPLANATION of the odds the analyst
// already published (they include the adjustment) — never advice. The richer
// scenario-page consumer type lives in symbolTypes.ts (MacroTilt).
export type MacroTiltProvenance = {
  delta_bear_pp?: number | null;
  rationale?: string | null;
  signals?: string[] | null;
};

export type PerScenarioBlendedPrices = {
  bull: number;  // dollar target for bull scenario
  base: number;
  bear: number;
};

export type GoalAlignment = {
  score: number;
  aligned: boolean;
  rationale: string;
};

// Cached company profile for the "what is this company" hover explainer.
export type CompanyProfile = {
  symbol: string;
  region?: string;
  name?: string | null;
  description?: string | null;
  sector?: string | null;
  industry?: string | null;
  ceo?: string | null;
  website?: string | null;
  country?: string | null;
  employees?: number | null;
  market_cap?: number | null;
  image_url?: string | null;
};

export type UnifiedOpportunity = AnalystIdea & {
  opportunity_score: number;
  name?: string | null;        // company name (from universe_us), when available
  channel: OpportunityChannel;
  channel_reason: string;
  data_depth: "deep" | "enriched" | "quant";
  portfolio_tags: string[];
  portfolio_fit_score: number;
  methodology_alignment?: number;
  held: boolean;
  source: "analyst_pipeline" | "universe_scorer" | "lead_analyst" | "ipo_analyst";
  industry?: string | null;
  market_cap?: number | null;
  forensic_flags?: string[] | null;
  // Phase 7.23l — per-scenario fields for the card's ScenarioBar widget.
  // Both must be present for the bar to render; otherwise suppressed.
  scenario_probabilities?: ScenarioProbabilities | null;
  per_scenario_blended_prices?: PerScenarioBlendedPrices | null;
  // Monte-Carlo KDE — lets the card plot the same density curve as the
  // Valuation tab (falls back to the 3-point scenario curve when absent).
  price_distribution?: PriceDistribution | null;
  // Phase 7.23g — goal alignment rationale (only present when channel
  // is goal_alignment).
  goal_alignment?: GoalAlignment;
  // Phase 7.23l — surfaced narrative fields.
  variant_perception?: string | null;
  thesis?: string | null;
  // Phase Q (2026-05) — Opportunities engine refreshes upside_pct
  // against the live close price on each request. `upside_pct_at_analysis`
  // preserves the snapshot at LA-time; `live_price` is the close used
  // for the refresh. Both null when the live-price refresh didn't fire
  // (sparse market_price_daily row, ETF without daily close, etc.).
  upside_pct_at_analysis?: number | null;
  live_price?: number | null;
};

export type OpportunitiesResponse = {
  ok: boolean;
  opportunities?: UnifiedOpportunity[];
  channels?: Record<OpportunityChannel, string[]>;
  meta?: {
    deep_analyzed_count?: number;
    universe_count?: number;
    user_methodology?: string;
    has_portfolio?: boolean;
  };
  count?: number;
  gated?: boolean;
  upgrade_feature?: string;
  disclosure?: string | null;
  error?: string | null;
};

export type IdeaCandidateReason = {
  code: string;
  label: string;
  score?: number | null;
  value?: string | number | null;
};

export type IdeaCandidate = {
  rank?: number | null;
  symbol: string;
  name?: string | null;
  sector?: string | null;
  industry?: string | null;
  channel: string;
  channel_label?: string | null;
  idea_score: number;
  score_breakdown?: Record<string, number>;
  reason_codes?: IdeaCandidateReason[];
  why_surfaced?: string | null;
  caveat?: string | null;
  freshness?: {
    source?: string | null;
    source_run_ts?: string | null;
    age_days?: number | null;
  };
  feature_snapshot?: Record<string, unknown>;
  gate_status?: "pass" | "degraded" | "blocked" | string;
  gate_reasons?: string[];
  has_full_read?: boolean;
  held?: boolean;
  source?: "cheap_ideas_engine" | string;
  data_depth?: "candidate" | string;
};

export type IdeaDiscoveryResponse = {
  ok: boolean;
  cached?: boolean;
  run_id?: string | null;
  generated_at?: string | null;
  source_screener_run_ts?: string | null;
  ideas?: IdeaCandidate[];
  channels?: Record<string, string[]>;
  meta?: {
    model_version?: string;
    universe_count?: number;
    candidate_pool_count?: number;
    suppressed_by_integrity_gate?: number;
    degraded_count?: number;
    cheap?: boolean;
    llm_calls?: number;
    reason?: string;
  };
  disclosure?: string | null;
  skipped?: boolean;
  reason?: string | null;
  error?: string | null;
};

// ── Themes: comprehension discovery surface (research-not-advice) ──────────
// A durable secular theme mapped to its value chain: exposed pure-plays, NON-OBVIOUS
// second-order "picks & shovels", the crowded/priced-in DOWN-rank, mechanism + falsifiers,
// behind a verification gate (symbol-resolution + mechanism fact-check). Companies to
// EXAMINE — never recommendations to buy.
export type ThemeCompany = {
  ticker?: string | null;        // original ticker as named by the scorer (pre-resolution)
  input_ticker?: string;
  resolved_ticker: string | null;
  ticker_corrected?: boolean;
  name?: string | null;
  sector?: string | null;
  industry?: string | null;
  marketcap_m?: number | null;
  revenue_m?: number | null;
  revenue_exposure_pct?: number | null; // pure_play — honest % of revenue levered to the theme
  purity_band?: string | null;          // pure_play — PURE|HIGH|MODERATE|TANGENTIAL
  hop?: string | null;                   // second_order — supplier|enabler|infrastructure|landlord|adjacent_demand
  mechanism?: string | null;             // pure_play
  causal_chain?: string | null;          // second_order — X needs Y; Y wins if theme scales
  why_non_obvious?: string | null;       // second_order — why the crowd overlooks this name
  mechanism_verdict?: "OK" | "WRONG" | "UNSURE" | string;
  mechanism_note?: string | null;
  surfaced?: boolean;                    // false => hidden by the gate (unresolved or WRONG mechanism)
  verification?: {
    resolved?: boolean;
    resolution?: string | null;
    mechanism_verdict?: string;
    reason?: string;
  };
};

export type ThemeCrowded = {
  ticker: string;
  name?: string | null;
  sector?: string | null;
  industry?: string | null;
};

export type ThemeVerification = {
  checked: number;
  surfaced: number;
  dropped_unresolved: number;
  mechanism_wrong: number;
  hallucination_rate: number;
  mechanism_wrong_rate: number;
  gate?: string;
  dropped?: Array<{ ticker?: string; name?: string; reason?: string }>;
};

export type ThemeCatalogItem = {
  slug: string;
  theme: string;
  description: string;
  cached?: boolean;
  as_of?: string;
  last_run?: string;
};

export type ThemesResponse = {
  ok: boolean;
  themes?: ThemeCatalogItem[];
  disclaimer?: string;
  skipped?: boolean;
  error?: string | null;
};

export type ThemeDetail = {
  ok: boolean;
  slug?: string;
  theme?: string;
  description?: string;
  one_line_thesis?: string | null;
  pure_play?: ThemeCompany[];
  second_order?: ThemeCompany[];
  second_order_total?: number; // total surfaced second-order names (when Starter-gated to a preview)
  already_crowded?: ThemeCrowded[];
  falsifiers?: string[];
  verification?: ThemeVerification;
  disclaimer?: string;
  gated?: boolean;
  upgrade_feature?: string;
  model?: string;
  cached?: boolean;
  as_of?: string;
  error?: string | null;
};

// Doc Loader
export type DocLoaderLatestMeta = {
  run_ts?: string | null;
  target_run_ts?: string | null;
  ingestion_enabled?: boolean | null;

  status: "running" | "complete" | "failed" | string;
  symbols_processed?: number | null;
  inserted_total?: number | null;
  error?: string | null;

  ingest_version?: string | null;

  coverage?: {
    symbols_with_docs?: number | null;
    chunks_total?: number | null;
  } | null;

  coverage_all_versions?: {
    symbols_with_docs?: number | null;
    chunks_total?: number | null;
  } | null;
};

export type DocLoaderLatestMetaResponse = {
  meta: DocLoaderLatestMeta | null;
};

export type DocLoaderConfig = {
  enabled: boolean;
};

export type DocCoverageRow = {
  symbol: string;
  name?: string | null;
  chunks: number;
  latest_published_at?: string | null;
  doc_types?: string[];
  has_docs: boolean;
};

export type DocCoverageResponse = {
  ok: boolean;
  target_run_ts: string;
  limit: number;
  rows: DocCoverageRow[];
  summary: {
    symbols: number;
    with_docs: number;
    pct: number;
  };
};

// Portfolio
export type PortfolioMetricsResponse = {
  ok: boolean;
  as_of: string;
  window: "month" | "year" | "3y" | "5y" | "all";
  account_id: string;

  total_value: number;
  total_cost: number | null;
  total_pnl: number | null;
  total_pnl_pct: number | null;

  money_weighted_return: number | null;
  time_weighted_return: number | null;
  cost_basis_complete: boolean;
  cost_basis_positions_total: number;
  cost_basis_positions_known: number;
  cost_basis_missing_symbols: string[];

  notes: string[];
};

export type PortfolioPositionRow = {
  symbol: string;
  qty: number;
  avg_cost: number;
  cost_basis_known?: boolean;
  mkt_price: number;
  mkt_value: number;
  currency?: string | null;
  updated_at?: string | null;
};

export type PortfolioPositionsResponse = {
  ok: boolean;
  account_id?: string;
  count: number;
  positions?: PortfolioPositionRow[];
  items?: (PortfolioPositionRow & { price?: number | null; day_change_pct?: number | null; analyst_view?: string | null; conviction?: number | null })[];
};

export type PortfolioLot = {
  lot_id: string;
  user_id: string;
  account_id: string;
  symbol: string;
  action: "buy" | "sell";
  qty: number;
  price: number;
  trade_date: string;
  notes?: string | null;
  source?: string | null;
};

export type PortfolioLotsResponse = {
  ok: boolean;
  account_id: string;
  count: number;
  lots: PortfolioLot[];
};

export type PortfolioPerfMetrics = {
  total_return: number | null;
  annualized_return: number | null;
  sharpe_ratio: number | null;
  sortino_ratio: number | null;
  max_drawdown: number | null;
  volatility: number | null;
  beta: number | null;
  alpha: number | null;
  mwr: number | null;
  twr: number | null;
};

export type PortfolioPerfResponse = {
  ok: boolean;
  window: string;
  account_id: string;
  dates: string[];
  portfolio_nav: number[];
  portfolio_return_series: number[];
  benchmarks: Record<string, number[]>;
  metrics: PortfolioPerfMetrics;
  benchmark_symbols_found: string[];
  plain_english: string;
  data_start?: string | null;
  data_limited?: boolean;
};

export type PortfolioChatResponse = {
  ok: boolean;
  metric_focus: string;
  explanation: string;
  data_note: string;
  actions?: {
    window?: string;
    benchmarks?: string[];
    focus?: "allocation" | "gainers" | "losers" | "risk";
    chart_metric?: "return" | "nav";
  };
};

export type StockPriceHistoryResponse = {
  ok: boolean;
  symbol: string;
  window: string;
  dates: string[];
  price_series: number[];
  return_series: number[];
  spy_return_series: (number | null)[];
  /** Daily volume per date. Null when the source row had no volume column
   *  (e.g. thin international tickers). Optional for backward-compat with
   *  cached responses that pre-date the field. */
  volume_series?: (number | null)[];
  current_price?: number | null;
  price_change_1d_pct?: number | null;
  total_return_pct?: number | null;
};

/** A single dated annotation for the price chart (earnings, rating change,
 *  SEC filing, material news, regulatory). Sourced only from persisted data
 *  by the /engines/stock/events endpoint — never fabricated. */
export type SymbolEvent = {
  date: string; // "YYYY-MM-DD"
  type: "earnings" | "rating" | "filing" | "news" | "regulatory" | string;
  title: string;
  description?: string | null;
  impact_direction: "up" | "down" | "neutral" | "unknown";
  source: string;
  /** Source article URL (news events only) — for chart popover click-through. */
  url?: string | null;
};

export type SymbolEventsResponse = {
  ok: boolean;
  symbol: string;
  window?: string | null;
  count: number;
  events: SymbolEvent[];
  skipped?: boolean;
};

// Market-adjusted move attribution overlay for the price chart.
export type ChartEventAnnotation = {
  type?: string | null;
  title?: string | null;
  impact_direction?: string | null;
  reaction_pct: number;                     // market-adjusted price reaction (%)
  reaction_class: "drove" | "muted" | "modest";
  explanation: string;
};
export type ChartMoveAnnotation = {
  date: string;
  move_pct: number;                         // raw price move (%)
  idio_pct: number;                         // market-adjusted component (%)
  market_driven: boolean;
  explanation: string;
  // Run-stitching + attribution (backend may omit on older rows).
  start_date?: string | null;
  end_date?: string | null;
  n_days?: number | null;
  explained_by?: string | null;             // driving event title, when attributed
  explained_date?: string | null;
};
// A multi-week directional leg (ZigZag swing) — the slow trends the per-day
// spike detector misses.
export type ChartTrendAnnotation = {
  start_date: string;
  end_date: string;
  n_days: number;
  move_pct: number;       // cumulative price move over the leg (%)
  idio_pct: number;       // market-adjusted component (%)
  direction: "up" | "down";
  in_progress: boolean;   // the final, still-running leg
  explanation: string;
};
export type ChartNarrativeResponse = {
  ok: boolean;
  symbol: string;
  region?: string | null;
  window?: string | null;
  event_annotations: Record<string, ChartEventAnnotation>;   // keyed by "YYYY-MM-DD"
  move_annotations: ChartMoveAnnotation[];
  trend_annotations?: ChartTrendAnnotation[];
  summary?: string | null;
  skipped?: boolean;
};

export type StockChatResponse = {
  ok: boolean;
  explanation: string;
  actions?: { window?: string };
};

export type BrokerConnection = {
  connection_id: string;
  broker: "plaid" | "schwab" | "snaptrade" | string;
  display_name?: string | null;
  account_id: string;
  plaid_institution_name?: string | null;
  status: "active" | "error" | "disconnected" | "pending" | string;
  last_sync_at?: string | null;
  last_error?: string | null;
  created_at?: string;
};

export type BrokerConnectionsResponse = {
  ok: boolean;
  connections: BrokerConnection[];
};

export type UserStrategyResponse = {
  strategy: {
    user_id?: string;
    region?: string;
    goals_json?: Record<string, any> | null;
    constraints_json?: Record<string, any> | null;
    risk_profile?: string | null;
    horizon_years?: number | null;
    liquidity_need?: string | null;
    tax_profile?: string | null;
    ips_json?: Record<string, any> | null;
    updated_at?: string | null;
    created_at?: string | null;
    source?: string | null;
  } | null;
};

export type UserRecommendationRow = {
  recommendation_id?: string | null;
  run_id?: string | null;
  symbol: string;
  action?: string | null;
  confidence?: number | null;
  position_size_pct?: number | null;
  target_json?: Record<string, any> | null;
  risk_json?: Record<string, any> | null;
  thesis?: string | null;
  why_now?: string | null;
  industry_context_json?: Record<string, any> | null;
  management_context_json?: Record<string, any> | null;
  key_risks_json?: string[] | null;
  falsifiers_json?: Array<Record<string, any>> | null;
  triggers_json?: Array<Record<string, any> | string> | null;
  evidence_refs_json?: Array<Record<string, any> | string> | null;
  data_quality_score?: number | null;
  freshness_score?: number | null;
  status?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
};

export type UserRecommendationsResponse = {
  count: number;
  run_id: string | null;
  requested_run_id?: string | null;
  results: UserRecommendationRow[];
  user_id?: string | null;
  region?: string | null;
};

export type UserCandidateRow = {
  candidate_id?: string | null;
  run_id?: string | null;
  symbol: string;
  fit_score?: number | null;
  fit_reasons_json?: string[] | null;
  excluded_reasons_json?: string[] | null;
  created_at?: string | null;
};

export type UserCandidatesResponse = {
  count: number;
  run_id: string | null;
  results: UserCandidateRow[];
  user_id?: string | null;
  region?: string | null;
};

export type RecommendationFeedbackRow = {
  feedback_id: string;
  run_id?: string | null;
  recommendation_id?: string | null;
  symbol?: string | null;
  verdict: "agree" | "disagree" | "not_sure" | string;
  reason_tags_json?: string[] | null;
  note?: string | null;
  context_json?: Record<string, any> | null;
  created_at?: string | null;
};

export type RecommendationFeedbackResponse = {
  ok: boolean;
  feedback: RecommendationFeedbackRow;
};

export type RecommendationFeedbackLatestResponse = {
  count: number;
  results: RecommendationFeedbackRow[];
  summary?: {
    verdict_counts?: Record<string, number>;
    top_reason_tags?: Array<{ tag: string; count: number }>;
  };
  user_id?: string | null;
  region?: string | null;
  run_id?: string | null;
};

export type WatchlistItem = {
  watchlist_id: string;
  symbol: string;
  region: string;
  notes?: string | null;
  price?: number | null;
  day_change_pct?: number | null;
  analyst_view?: string | null;
  analyst_score?: number | null;
  conviction?: number | null;
  created_at?: string | null;
};

export type WatchlistResponse = { ok: boolean; items: WatchlistItem[]; count: number };
export type WatchlistSymbolsResponse = { ok: boolean; symbols: string[] };

export type StockCompsResponse = {
  ok: boolean;
  symbol: string;
  comps: {
    target: { symbol: string; pe_fwd?: number | null; ps_fwd?: number | null; ev_ebitda?: number | null; ebitda_margin?: number | null };
    peers: { symbol: string; pe_fwd?: number | null; ps_fwd?: number | null; ev_ebitda?: number | null; ebitda_margin?: number | null; market_cap?: number | null }[];
    percentiles: Record<string, number | null>;
    medians: Record<string, number | null>;
    peer_count: number;
  } | null;
};

export type MonitoringItem = {
  symbol: string;
  analyst_view: string;
  conviction: number | null;
  upside_pct: number | null;
  monitoring_triggers: string[];
  falsifier: string | null;
};

// ── New engine types (Phases 1–7) ───────────────────────────────────────────

// Forensic Signals (Phase 1B + Phase N3 extension)
export type ForensicSignalsResponse = {
  symbol: string; beneish_m?: number|null; beneish_flag?: boolean|null;
  beneish_watch?: boolean|null; beneish_band?: string|null;
  beneish_inputs?: Record<string,number|null>|null;
  beneish_coverage?: Record<string,unknown>|null;
  piotroski_f?: number|null;
  piotroski_signals?: Record<string,unknown>|null;
  piotroski_coverage?: Record<string,unknown>|null;
  accruals_ratio?: number|null; cash_accruals_ratio?: number|null;
  sloan_ratio?: number|null; interpretation?: string|null; run_ts?: string|null;
  forensic_formula_version?: string|null; fact_provenance?: Record<string,unknown>|null;
  // Phase N3 — extended fields (already populated in forensic_signals
  // table, surfaced via fetch_forensic_signals SELECT extension)
  cash_conversion_ratio?: number|null;
  receivables_vs_revenue_growth?: number|null;
  inventory_days?: number|null;
  inventory_trend?: string|null;
  goodwill_pct_assets?: number|null;
  share_dilution_1y?: number|null;
  deferred_revenue_growth?: number|null;
  buyback_yield?: number|null;
  dividend_sustainability?: string|null;
  capex_intensity?: number|null;
  capex_trend?: string|null;
  roic?: number|null;
  effective_tax_rate?: number|null;
  reinvestment_rate?: number|null;
  shareholder_yield?: number|null;
  fcf_conversion?: number|null;
  rd_intensity?: number|null;
  dso?: number|null;
  dio?: number|null;
  dpo?: number|null;
  cash_conversion_cycle?: number|null;
  earnings_sustainability?: string|null;
  rd_intensity_trend?: string|null;
  // Field used by ForensicsGrid; computed/stored under several names
  fcf_quality?: number|null;
  fcf_to_ni?: number|null;
  altman_z?: number|null;
  altman_applicability?: Record<string,unknown>|null;
  altman?: number|null;
};
// Insider Signals (Phase 1C)
export type InsiderSignalsResponse = {
  symbol: string; net_buy_90d_usd?: number|null; net_buy_180d_usd?: number|null;
  exec_buy_count?: number|null; exec_sell_count?: number|null;
  director_buy_count?: number|null; run_ts?: string|null;
};
// Forward Model / DCF (Phase 3A)
export type ForwardModelResponse = {
  symbol: string; wacc?: number|null; beta?: number|null;
  scenario_json?: { bear?: Record<string,unknown>; base?: Record<string,unknown>; bull?: Record<string,unknown> }|null;
  intrinsic_value_json?: { bear_iv?: number|null; base_iv?: number|null; bull_iv?: number|null; current_price?: number|null }|null;
  run_ts?: string|null;
};
// Thesis (Phase 3B)
export type ThesisCaseDetail = {
  summary?: string|null; probability?: number|null;
  key_catalysts?: string[]|null; key_risks?: string[]|null;
};
export type ThesisResponse = {
  symbol: string; view?: string|null; conviction?: number|null; entry_price?: number|null;
  version_number?: number|null; status?: string|null;
  thesis_json?: {
    bull_case?: ThesisCaseDetail|null; base_case?: ThesisCaseDetail|null;
    bear_case?: ThesisCaseDetail|null; thesis_statement?: string|null;
    monitoring_signals?: string[]|null; thesis_breakers?: string[]|null;
  }|null;
  created_at?: string|null; updated_at?: string|null;
};
// Knowledge Base (Phase 7B)
export type KnowledgeEntry = {
  id?: number|null; symbol: string; knowledge_type: string; content: string;
  confidence?: number|null; superseded?: boolean|null; updated_at?: string|null;
};
// Catalysts (Phase 5A)
export type CatalystItem = {
  symbol: string; event_type?: string|null; expected_date?: string|null;
  date_confidence?: string|null; description?: string|null;
  thesis_relevance?: string|null; relevance_reason?: string|null;
};
// Earnings Preview (Phase 4A)
export type EarningsPreviewResponse = {
  symbol?: string|null; report_date?: string|null;
  preview_json?: {
    consensus_eps?: number|null; key_metrics_to_watch?: string[]|null;
    setup_narrative?: string|null;
  }|null;
};
// Factor Exposure (Phase 6A)
export type FactorExposureResponse = {
  ok?: boolean; account_id?: string|null; run_ts?: string|null;
  tilts_json?: Record<string,number|null>|null; active_risk?: number|null;
};
// Attribution (Phase 6C)
export type AttributionResponse = {
  ok?: boolean; period_days?: number|null;
  allocation_effect_total?: number|null; selection_effect_total?: number|null;
  interaction_effect_total?: number|null; factor_alpha_pct?: number|null;
  brinson_json?: { sectors?: unknown[]; total_allocation_effect?: number; total_selection_effect?: number }|null;
  factor_attribution_json?: Record<string,number>|null;
};
// Market Events (Phase 5B)
export type MarketEvent = {
  symbol?: string|null; event_type?: string|null; severity?: string|null;
  title?: string|null; description?: string|null; created_at?: string|null;
};
// Earnings Calendar (Phase 4A)
export type EarningsCalendarItem = {
  symbol?: string|null; report_date?: string|null;
  period_type?: string|null; is_confirmed?: boolean|null;
};
// Warning Flags (Phase 7C — inverted screener)
export type ShortCandidate = {
  symbol: string; short_score?: number|null; sector?: string|null;
  market_cap?: number|null; beneish_flag?: boolean|null; piotroski_f?: number|null;
};
export type MonitoringSummaryResponse = { ok: boolean; items: MonitoringItem[] };

// User screener rankings (personalized symbol shortlist)
export type UserScreenerRanking = {
  symbol: string;
  user_rank?: number | null;
  global_rank?: number | null;
  user_score?: number | null;
  methodology?: string | null;
  score_growth?: number | null;
  score_value?: number | null;
  score_quality?: number | null;
  score_momentum?: number | null;
  score_risk?: number | null;
  w_growth?: number | null;
  w_value?: number | null;
  w_quality?: number | null;
  w_mom?: number | null;
  w_risk?: number | null;
  run_ts?: string | null;
};
export type MyRankingsResponse = { rankings: UserScreenerRanking[]; count: number };


// Portfolio intelligence types (Phase 6D)
export type EnrichedHolding = {
  symbol: string;
  qty?: number | null;
  avg_cost?: number | null;
  mkt_price?: number | null;
  mkt_value?: number | null;
  account_id?: string | null;
  /** Percentage points from enriched holdings (`0.97` means 0.97%). */
  current_weight?: number | null;
  analyst_action?: string | null;
  analyst_confidence?: number | null;
  analyst_target_weight?: number | null;
  delta_weight?: number | null;
  forensic_flag?: boolean;
  forensic_detail?: string | null;
  thesis?: string | null;
  why_now?: string | null;
  sector?: string | null;
  industry?: string | null;
  conviction?: number | null;
  analyst_view_raw?: string | null;
  upside_pct?: number | null;
  unrealized_pnl?: number | null;
  unrealized_pnl_pct?: number | null;
  covered?: boolean;
  coverage_tier?: "active_coverage" | "watching" | "discovery" | null;
  asset_class?: "Equities" | "Fixed Income" | "Cash" | "Alternatives" | string | null;
  // Merged from positions endpoint at runtime
  day_change_pct?: number | null;
  price?: number | null;
};

export type CoverageSummaryResponse = {
  ok: boolean;
  coverage: { symbol: string; tier: string; added_at?: string; coverage_notes?: string | null }[];
  slots_used: number;
  slots_max: number;
  plan_tier: string;
};

export type CoverageUpdateResponse = {
  ok: boolean;
  action?: string;
  tier?: string;
  error?: string;
  slots_used?: number;
  slots_max?: number;
  plan_tier?: string;
};

export type RebalanceTrade = {
  symbol: string;
  trade_action: string;
  analyst_action?: string | null;
  current_weight?: number | null;
  target_weight?: number | null;
  delta_weight?: number | null;
  est_dollars?: number | null;
  rationale?: string | null;
  priority?: number;
  forensic_flag?: boolean;
};
export type RebalancePlan = {
  ok?: boolean;
  portfolio_value?: number | null;
  alignment_pct?: number | null;
  coverage_pct?: number | null;
  trades?: RebalanceTrade[];
  forensic_flags?: { symbol: string; detail: string }[];
  top_priority_count?: number;
};
export type PortfolioHealth = {
  ok?: boolean;
  alignment_pct?: number | null;
  aligned_count?: number;
  misaligned_count?: number;
  uncovered_count?: number;
  forensic_flags?: number;
  portfolio_value?: number | null;
  holdings_count?: number;
};

export type PortfolioXrayResponse = {
  ok: boolean;
  xray: {
    concentration: {
      hhi: number;
      hhi_label: string;
      top_5_weight: number;
      top_10_weight: number;
      max_single: { symbol: string; weight: number };
      position_count: number;
    };
    sector_weights: { sector: string; weight: number }[];
    missing_sectors: string[];
    market_cap_distribution: { mega: number; large: number; mid: number; small: number };
    valuation: { pe: number | null; ev_ebitda: number | null; ps: number | null };
    quality: { roe: number | null; ebitda_margin: number | null };
    income: { div_yield: number | null };
    style: { growth: number | null; value: number | null; momentum: number | null; quality_score: number | null };
    growth_metrics: { rev_cagr_3y: number | null; mom_12m: number | null };
    risk_profile: { vol_1y: number | null; drawdown_1y: number | null };
    benchmarks: Record<string, number>;
    risk_flags: { level: "red" | "yellow" | "green"; category: string; message: string }[];
    coverage_pct: number;
    asset_class_weights?: { asset_class: string; weight_pct: number }[];
    geography_weights?: { country: string; weight_pct: number }[];
    theme_weights?: { theme: string; weight_pct: number; top_holdings: string[] }[];
  } | null;
};

// ─── Portfolio Review ─────────────────────────────────────────────────────────

export type PortfolioReviewAttentionItem = {
  severity: "high" | "medium" | "low";
  type: string;
  title: string;
  explanation: string;
  symbol?: string;
  data?: Record<string, unknown>;
  if_act?: string;
  if_ignore?: string;
  assumptions?: string;
  uncertainty?: "low" | "medium" | "high";
  urgency?: "act_now" | "monitor" | "when_convenient";
};

export type PortfolioReviewAction = {
  priority: number;
  action: string;
  action_category?: "contribution" | "sell" | "review" | "hold";
  symbol?: string;
  description: string;
  tradeoff: string;
  if_act?: string;
  if_ignore?: string;
  assumptions?: string;
  estimated_tax_impact?: number | string;
  current_weight_pct?: number;
  target_weight_pct?: number;
};

// ─── New Money Allocator ────────────────────────────────────────────────────

export type NewMoneyAllocation = {
  category: string;
  suggested_vehicle: string;
  amount: number;
  pct_of_new_money: number;
  rationale: string;
  impact: string;
  tradeoff: string;
  assumption: string;
};

export type NewMoneyResponse = {
  ok: boolean;
  allocations?: NewMoneyAllocation[];
  summary?: {
    total_value: number;
    new_money: number;
    hhi_before: number;
    hhi_after: number;
    top_sector_before: string;
    top_sector_weight_before: number;
    top_sector_weight_after: number;
    concentration_change: string;
  };
  error?: string;
};

export type PortfolioReviewResponse = {
  ok: boolean;
  review?: {
    generated_at: string;
    summary: {
      total_value: number;
      account_count: number;
      position_count: number;
      top_holdings: { symbol: string; weight_pct: number; value: number }[];
      sector_concentration: { sector: string; weight_pct: number }[];
    };
    attention_items: PortfolioReviewAttentionItem[];
    actions: PortfolioReviewAction[];
    strategic_insights?: Array<{
      type: string;
      title: string;
      explanation: string;
      suggestion?: string;
    }>;
    all_clear_count: number;
    overall_status: "all_clear" | "attention_needed" | "optimizations_available";
  };
  error?: string;
};

// ── Investment Goals ────────────────────────────────────────────────────────

export type InvestmentGoal = {
  id: number;
  name: string;
  goal_type: string;
  target_amount: number;
  timeline_years: number;
  monthly_contribution: number;
  current_value: number;
  priority: number;
  pct_progress?: number;
  on_track?: boolean;
  monthly_needed?: number;
  shortfall_pct?: number;
  created_at?: string;
  updated_at?: string;
};

export type InvestmentGoalsResponse = {
  ok: boolean;
  goals: InvestmentGoal[];
  count: number;
};

// ── Action Items ─────────────────────────────────────────────────────────────

export type ActionItem = {
  action_id: string;
  user_id: string;
  source: string;
  source_hash: string | null;
  action_type: string;
  symbol: string | null;
  description: string;
  action_data: Record<string, any>;
  urgency: "act_now" | "monitor" | "when_convenient";
  status: "pending" | "completed" | "skipped" | "auto_detected" | "expired";
  completed_at: string | null;
  skipped_at: string | null;
  skip_reason: string | null;
  lot_id: string | null;
  price_at_creation: number | null;
  price_at_action: number | null;
  outcome_pct: number | null;
  created_at: string;
};

export type ActionItemsResponse = {
  ok: boolean;
  items: ActionItem[];
};

// Filing sentiment (NLP from SEC filings)
export type FilingSentimentResponse = {
  management_tone: "confident" | "cautious" | "defensive" | "neutral" | null;
  guidance_direction: "raised" | "maintained" | "lowered" | "not_given" | null;
  forward_language_score: number | null;
  risk_language_score: number | null;
  key_themes: string[];
  sentiment_score: number | null;
  confidence: number | null;
  reasoning: string | null;
  doc_type: string | null;
  analyzed_at: string | null;
};

// ETF Analysis
export type EtfAnalysisResponse = {
  symbol: string;
  asset_class: string;
  category: string;
  expense_ratio: number | null;
  expense_ratio_category_avg: number | null;
  dividend_yield: number | null;
  aum: number | null;
  holdings_count: number;
  top10_weight: number;
  holdings_hhi: number;
  sector_weights_json: { sector: string; weight_pct: number }[];
  country_weights_json: { country: string; weight_pct: number }[];
  top_holdings_json: { symbol: string; name?: string; weight_pct: number }[];
  return_1m: number | null;
  return_3m: number | null;
  return_1y: number | null;
  return_3y_ann: number | null;
  volatility_1y: number | null;
  max_drawdown_1y: number | null;
  tracking_error: number | null;
  sharpe_ratio: number | null;
  avg_quality_score: number | null;
  avg_growth_score: number | null;
  avg_value_score: number | null;
  avg_momentum_score: number | null;
  pct_holdings_scored: number | null;
  etf_score: number;
  etf_rating: string;
  flags_json: { level: string; message: string }[];
  // Bond-specific (only for fixed_income ETFs)
  effective_duration?: number | null;
  avg_maturity_years?: number | null;
  yield_to_maturity?: number | null;
  avg_coupon?: number | null;
  credit_quality?: string | null;
  credit_quality_json?: Record<string, number> | null;
  maturity_profile_json?: { bucket: string; weight_pct: number }[] | null;
  bond_sub_type?: string | null;
  rate_sensitivity_json?: { rate_change_bps: number; price_impact_pct: number; price_impact_dollar: number }[] | null;
  yield_spread_bps?: number | null;
  bond_risk_narrative?: string | null;
};

// Portfolio risk analytics
export type PortfolioRiskAnalyticsResponse = {
  available: boolean;
  reason?: string;
  portfolio_var_95: number | null;
  portfolio_cvar_95: number | null;
  diversification_ratio: number | null;
  concentration_hhi: number | null;
  max_correlated_pair: {
    pair: [string, string];
    correlation: number;
  } | null;
  correlation_matrix: Record<string, Record<string, number | null>> | null;
  symbols_analyzed: number;
  days_used: number;
};

// ── Tax Intelligence ──

export type TaxConfig = {
  jurisdiction: string;
  filing_status: string;
  federal_bracket: number | null;
  state_rate: number;
  stcg_rate: number | null;
  ltcg_rate: number;
  niit_applies: boolean;
  uk_basic_rate: number;
  uk_higher_rate: number;
  uk_annual_exempt: number;
  state: string | null;
  income_bracket: string;
  tax_aware_enabled: boolean;
};

export type UnrealizedGainEntry = {
  lot_id: string;
  account_id: string;
  symbol: string;
  qty: number;
  buy_price: number;
  mkt_price: number;
  gain_per_share: number;
  total_gain: number;
  holding_days: number;
  term: "short" | "long";
  days_to_long_term: number;
  buy_date: string;
};

export type UnrealizedGainsSummary = {
  total_unrealized: number;
  short_term: number;
  long_term: number;
  short_term_gains: number;
  short_term_losses: number;
  long_term_gains: number;
  long_term_losses: number;
};

export type UnrealizedGainsResponse = {
  ok: boolean;
  positions: UnrealizedGainEntry[];
  summary: UnrealizedGainsSummary;
};

export type RealizedGainEntry = {
  symbol: string;
  term: string;
  total_gl: number;
  total_qty: number;
  match_count: number;
  wash_sale_adj: number;
};

export type RealizedGainsResponse = {
  ok: boolean;
  year: number;
  entries: RealizedGainEntry[];
  summary: {
    short_term: number;
    long_term: number;
    total: number;
    wash_sale_adjustment: number;
  };
};

export type TaxLiabilityResponse = {
  ok: boolean;
  jurisdiction: string;
  short_term_gains?: number;
  long_term_gains?: number;
  estimated_st_tax?: number;
  estimated_lt_tax?: number;
  estimated_total_tax?: number;
  net_loss_deduction_benefit?: number;
  rates_used?: { stcg: number; ltcg: number };
  // UK fields
  total_gains?: number;
  annual_exempt_amount?: number;
  taxable_gains?: number;
  estimated_tax?: number;
  rate_used?: number;
};

export type HarvestCandidate = {
  symbol: string;
  unrealized_loss: number;
  estimated_tax_savings: number;
  lot_count: number;
  has_short_term: boolean;
  has_long_term: boolean;
  mkt_price: number;
};

export type HarvestCandidatesResponse = {
  ok: boolean;
  candidates: HarvestCandidate[];
  count: number;
};

export type WashSaleEntry = {
  realized_gain_id: number;
  symbol: string;
  sell_date: string;
  disallowed_loss: number;
  replacement_buy_date: string;
  replacement_lot_id: string;
};

export type WashSalesResponse = {
  ok: boolean;
  wash_sales: WashSaleEntry[];
  count: number;
};

// UK CGT types
export type UkCgtDisposal = {
  symbol: string;
  qty: number;
  sell_price: number;
  sell_date: string;
  pool_avg_cost: number;
  proceeds: number;
  cost_basis: number;
  gain_loss: number;
};

export type UkCgtResponse = {
  ok: boolean;
  jurisdiction: string;
  tax_year: string;
  tax_year_start: string;
  tax_year_end: string;
  disposals: UkCgtDisposal[];
  disposal_count: number;
  total_gains: number;
  total_losses: number;
  net_gains: number;
  annual_exempt_amount: number;
  taxable_gains: number;
  estimated_tax: number;
  rates: { basic: number; higher: number };
  bed_and_breakfast_warnings: { symbol: string; sell_date: string; repurchase_date: string; message: string }[];
  section_104_pools: Record<string, { qty: number; pool_cost: number; avg_cost: number }>;
};

export type Section104PoolsResponse = {
  ok: boolean;
  pools: Record<string, { qty: number; pool_cost: number; avg_cost: number }>;
};

// ── Macro tab (#research/macro) ─────────────────────────────────────

export type MacroIndicatorTrend = {
  direction: "rising" | "falling" | "stable" | null;
  change: number | null;
  change_pct: number | null;
};

export type MacroSparklinePoint = {
  date: string;
  value: number | null;
};

export type MacroIndicator = {
  indicator: string;
  label: string;
  category: string;
  value: number | null;
  value_fmt: string;
  unit: string;
  description: string;
  asof_date: string;
  trend_30d: MacroIndicatorTrend | null;
  trend_90d: MacroIndicatorTrend | null;
  sparkline: MacroSparklinePoint[];
};

export type MacroRegime = {
  asof_date?: string;
  regime: string;
  recession_prob: number | null;
  expansion_score: number | null;
  rate_trend: string | null;
  active_signals: string[];
};

export type MacroGeopolitics = {
  asof_date?: string;
  stress_score: number | null;
  gpr_index: number | null;
  active_themes: Array<{ theme: string; severity: string; regions?: string[] } | string>;
};

export type MacroSectorImplications = {
  regime_used: string;
  by_sector: Record<string, string>;
  elasticity: Record<string, number>;
};

// Macro Research Desk — Track A3: per-symbol "macro fit" regime read.
// A research-framed one-liner on the Brief about how the current regime sits
// against a given stock. Returned by GET /engines/macro-fit/{symbol}; null when
// there's no resolvable sector / no macro substrate (frontend renders nothing).
export type MacroFit = {
  label: "tailwind" | "headwind" | "neutral";
  headline: string;
  detail: string;
  regime: string | null;
  sector: string;
  signals: string[];
};

// GET /engines/macro-view — the desk's HOUSE macro view (Macro Desk Track B).
// ONE shared read per region (region-level, NOT per-user). The signature field
// is `variant_view` — where Dawo differs from the Fed/SPF/CBO consensus.
// Forward sector demand — the real-economy depth program's symbol-level read
// (GET /engines/forward-demand/{symbol}). The headline industry demand
// DECOMPOSED into named end-markets, plus the demand/supply balance + variant.
export type DemandComponent = {
  name: string;
  share_pct?: number | null;
  growth?: number | null; // decimal fraction (0.30 = +30%)
  trend?: string | null;
  consensus_gap?: string | null;
};
export type DemandComposition = {
  headline_growth?: number | null;
  components: DemandComponent[];
  swing_factor?: string | null;
};
export type MarginBridgeLeg = {
  driver: string;
  contribution_bps?: number | null;
  direction?: string | null; // tailwind | headwind | neutral
  mechanism?: string | null;
  competitive_basis?: string | null; // where competition enters (price leg)
};
export type MarginComposition = {
  bridge: MarginBridgeLeg[];
  pricing_power_basis?: string | null;
  variant_vs_consensus?: string | null;
};
export type ForwardDemand = {
  ok?: boolean;
  symbol?: string;
  industry?: string | null;
  sector?: string | null;
  forward_demand_drivers?: Array<{
    indicator: string;
    value?: number | null;
    change_pct?: number | null;
    trend?: string | null;
    mechanism?: string | null;
  }>;
  industry_demand_supply?: {
    cycle_position?: string | null;
    demand_growth_12m?: number | null;
    demand_supply_balance?: number | null;
    supply_response?: string | null;
    pricing_power?: string | null;
    margin_direction?: string | null;
    variant_vs_consensus?: { has_variant?: boolean; claim?: string; evidence?: string } | null;
    demand_composition?: DemandComposition | null;
    margin_composition?: MarginComposition | null;
  } | null;
  value_chain_themes?: Array<{
    theme_name?: string;
    position?: string;
    mechanism?: string;
    magnitude?: string;
  }>;
};

export type MacroView = {
  region: string;
  asof_date?: string | null;
  regime: string | null;
  headline: string;
  thesis: string;
  variant_view: string;
  confidence: "low" | "med" | "high";
  key_catalysts: string[];
  key_risks: string[];
  favored_exposures: { lean_into: string[]; avoid: string[] };
  positioning_summary: string;
  model_version: string;
  // Read-time enrichment (GET /engines/macro-view) — surfaced on the Deploy
  // Macro View read as dedicated, legible elements. Both optional/nullable: a
  // missing engine just comes back null and the block is omitted.
  froth?: {
    froth_score: number | null;
    band: "calm" | "elevated" | "extreme" | null;
    // Each driver is one composite dimension (valuation / complacency / …).
    // `dimension` is the machine name; `detail` is the human read; `contribution`
    // is its weighted share of the composite. (`name`/`label`/`percentile` kept
    // optional for forward-compat with a future flatter shape.)
    drivers?: {
      dimension?: string;
      name?: string;
      label?: string;
      detail?: string;
      score?: number;
      percentile?: number;
      contribution?: number;
    }[];
    deferred?: string[];
  } | null;
  tail_risk?: {
    regime?: string | null;
    current?: {
      p05_return?: number | null;
      p01_return?: number | null;
      expected_shortfall?: number | null;
      max_drawdown?: number | null;
      lookback_years?: number | null;
    } | null;
    all_history?: {
      max_drawdown?: number | null;
      p01_return?: number | null;
      p05_return?: number | null;
      lookback_years?: number | null;
    } | null;
  } | null;
};

// GET /engines/macro-regime-outcomes — regime-conditional forward outcomes (the
// base-rate layer). For a given regime, what each bucket (sector / region /
// factor) historically returned over the next N months, with realized vol +
// sample_n. Region-level (NOT per-user). Returns are decimal (0.05 == +5%).
export type RegimeOutcomeRow = {
  regime: string;
  region: string;
  dimension: "sector" | "region" | "factor";
  bucket: string;
  horizon_months: number;
  fwd_return_mean: number | null;
  fwd_return_median: number | null;
  fwd_vol: number | null;
  sample_n: number | null;
};

export type RegimeOutcomes = {
  regime: string;
  region: string;
  dimension: "sector" | "region" | "factor";
  outcomes: RegimeOutcomeRow[];
};

// POST /engines/examined-conviction/allocation — capture a top-down "deploy new
// capital" allocation as ONE authoring act across N names (Macro Desk Track B).
// The N rows share a batch_id and each count toward ACC. `reason` (the
// "because →") and a non-empty `items` are required.
export type AllocationConvictionBody = {
  items: { symbol: string; pct: number }[];
  reason: string;
  conviction?: number;
  revisit_condition?: string;
  revisit_by?: string;
  amount_usd?: number;
  region?: string;
};

export type MacroSnapshot = {
  asof: {
    panel_date: string | null;
    regime_date: string | null;
    geopolitics_date: string | null;
  };
  regime: MacroRegime | null;
  indicators: MacroIndicator[];
  geopolitics: MacroGeopolitics | null;
  sector_implications: MacroSectorImplications | null;
};

export type MacroIndicatorDetail = {
  indicator: string;
  label: string;
  category: string;
  unit: string;
  description: string;
  history: MacroSparklinePoint[];
  current: {
    value: number;
    value_fmt: string;
    asof_date: string;
    trend_30d: MacroIndicatorTrend | null;
    trend_90d: MacroIndicatorTrend | null;
    percentile_5y: number;
  } | null;
  recent_extremes?: {
    high_5y: MacroSparklinePoint | null;
    low_5y: MacroSparklinePoint | null;
  };
  interpretation: string | null;
};

export type PortfolioMacroExposureSector = {
  sector: string;
  weight_pct: number;
  elasticity: number;
  holdings: Array<{ symbol: string; weight_pct: number }>;
};

export type PortfolioMacroExposureHolding = {
  symbol: string;
  weight_pct: number;
  elasticity: number;
  sector: string;
};

export type PortfolioMacroExposure = {
  has_holdings: boolean;
  weighted_elasticity: number | null;
  benchmark_elasticity: number;
  delta_pct: number | null;
  regime?: string;
  regime_implication: string | null;
  sector_breakdown: PortfolioMacroExposureSector[];
  top_sensitive_holdings: PortfolioMacroExposureHolding[];
};

// ── News events ───────────────────────────────────────────────────────

export type NewsEventSeverity = "low" | "medium" | "high" | "severe";

export type NewsEventType =
  | "product_launch"
  | "m_and_a"
  | "regulatory_action"
  | "management_change"
  | "cyber_incident"
  | "litigation"
  | "customer_event"
  | "supply_disruption"
  | "geopolitical"
  | "macro_pivot"
  | "other";

export type NewsEvent = {
  article_id: number;
  event_type: NewsEventType | null;
  severity: NewsEventSeverity | null;
  rationale: string | null;
  horizon_impact_days: number | null;
  classified_at: string;
  headline: string;
  url: string;
  source: string;
  published_at: string;
  affected_symbols: string[];
  industries_touched: string[];
  relevance?: "direct" | "adjacent" | "sector_wide" | null;
};

export type NewsEventStream = {
  events: NewsEvent[];
  asof: string;
  region?: string;
  symbol?: string;
  lookback_hours?: number;
  error?: string;
};

// ── Regional flow proxy ──────────────────────────────────────────────

export type RegionalFlowRow = {
  region: "US" | "EU" | "GB" | "JP" | "CN";
  asof_date: string;
  primary_etf: string;
  close: number | null;
  return_30d_pct: number | null;
  return_90d_pct: number | null;
  return_ytd_pct: number | null;
  rs_vs_spx_30d: number | null;
  rs_vs_spx_90d: number | null;
  rs_vs_spx_ytd: number | null;
  volume_z_30d: number | null;
};

export type RegionalFlowSnapshot = {
  asof: string | null;
  rows: RegionalFlowRow[];
};

// ── Policy stance ────────────────────────────────────────────────────

export type PolicyStanceRow = {
  statement_id: number;
  region: "US" | "EU" | "GB" | "JP" | "CN" | "other";
  hawkish_dovish_score: number | null;
  tone_shift_vs_prior: "more_hawkish" | "unchanged" | "more_dovish" | "unknown";
  language_tone: "optimistic" | "cautious" | "concerned" | "neutral";
  confidence_band: "high" | "medium" | "low";
  key_topics: string | null; // JSON-stringified array (server-side TEXT)
  rationale: string | null;
  classified_at: string;
  title: string;
  url: string;
  source: string;
  speaker: string | null;
  role: string | null;
  institution: string | null;
  statement_date: string;
};

export type PolicyStanceAggregate = Record<
  string,
  { score: number | null; n_statements: number }
>;

// ── Symbol resolver ───────────────────────────────────────────────────

export type SymbolCandidate = {
  ticker: string;
  name: string;
  exchange: string | null;
  match_tier: 1 | 2 | 3 | 4;
  confidence: number;
};

export type SymbolSearchResponse = {
  query: string;
  candidates: SymbolCandidate[];
};

export type PolicyStanceSnapshot = {
  region: string | null;
  lookback_days: number;
  asof: string | null;
  rows: PolicyStanceRow[];
  aggregate_by_region: PolicyStanceAggregate;
};

// ---------------------------------------------------------------------------
// Morning Brief
// ---------------------------------------------------------------------------

export type TopMover = {
  symbol: string;
  change_pct: number;
  change_value: number;
  wtd_change_pct?: number;
};

export type MarketContext = {
  is_trading_day: boolean;
  is_market_open: boolean;
  market_status: "open" | "pre_market" | "after_hours" | "closed_weekend" | "closed_holiday";
  last_trading_date: string;
  period_label: string;
  period_type: "today" | "last_day" | "week";
};

export type ThesisHealthItem = {
  symbol: string;
  status: "on_track" | "watch" | "threatened" | "playing_out";
  reason: string;
  conviction_delta: number;
  signals_checked: number;
  score: number;
};

export type ThesisHealthGated = {
  gated: true;
  count: number;
  pulse: string;
  status_counts: Record<string, number>;
};

export type CalendarEvent = {
  symbol: string;
  event_type: "earnings" | "catalyst";
  date: string;
  detail: string;
};

export type DailyInsight = {
  headline: string;
  detail: string;
  category: string;
  data: Record<string, unknown>;
};

export type DailyInsightGated = {
  gated: true;
  headline: string;
};

export type SuggestedAction = {
  action_type: string;
  symbol: string | null;
  reason: string;
  target_screen: string;
};

export type BriefStreak = {
  current: number;
  longest: number;
  frost_available: boolean;
};

export type MorningBrief = {
  ok: boolean;
  empty?: boolean;
  skipped?: boolean;
  reason?: string;
  /** No-holdings users: a market-only brief (market_snapshot + narrative market
   *  parts, no portfolio_recap). The Today surface renders the market read +
   *  Dawo's market note + a connect CTA. */
  market_only?: boolean;
  portfolio_recap: {
    total_value: number;
    day_change: number;
    day_change_pct: number;
    wtd_change?: number;
    wtd_change_pct?: number;
    spy_change_pct: number;
    spy_wtd_change_pct?: number;
    top_movers: TopMover[];
    position_count: number;
    market_context?: MarketContext;
  };
  thesis_dashboard: ThesisHealthItem[] | ThesisHealthGated;
  calendar: CalendarEvent[];
  daily_insight: DailyInsight | DailyInsightGated;
  suggested_action: SuggestedAction;
  pulse: "strong" | "steady" | "attention";
  streak: BriefStreak;
  generated_at: string;
  /** Structured portfolio facts are rebuilt once per UTC day and immediately
   * after portfolio mutations. */
  facts_cadence?: "daily";
  facts_as_of?: string | null;
  /** The Analyst's Note — a synthesized narrative brief. Present only when
   *  BRIEF_SYNTHESIS_ENABLED and authoring succeeded; the surface leads with
   *  it and demotes the structured sections below to an evidence layer. */
  narrative?: AnalystNote;
  /** The broad-market read ("The market" section) — index, sector rotation,
   *  notable moves, risk gauge, and a per-user positioning line. Present only
   *  when MARKET_SNAPSHOT_ENABLED and data is available. */
  market_snapshot?: MarketSnapshot;
};

export type MarketMove = { symbol: string; change_pct: number; sector?: string | null };
export type MarketSnapshot = {
  available: boolean;
  as_of?: string;
  index?: Record<string, { change_pct: number }>;
  regime?: { regime?: string | null; recession_prob?: number | null; rate_trend?: string | null } | null;
  vix?: { value?: number | null; band?: string | null } | null;
  breadth?: { pct_positive_mom_12m?: number | null; read?: string | null } | null;
  rotation?: { leading: string[]; lagging: string[] } | null;
  headline?: string;
  note?: string;
  notable_moves?: MarketMove[];
  positioning?: string;
};

export type AnalystNoteRef = { symbol: string; insight_id?: number | null };
export type AnalystStockNote = { symbol: string; body: string; evidence_refs?: AnalystNoteRef[] };
export type AnalystWatchItem = { symbol?: string | null; body: string };
export type AnalystMarketNews = { headline: string; analysis: string };
export type AnalystNote = {
  headline: string;
  market_take: string;
  market_news?: AnalystMarketNews[];
  portfolio_read: string;
  stock_notes: AnalystStockNote[];
  idea_pitch?: { symbol: string; body: string } | null;
  watch_items: AnalystWatchItem[];
  generated_at?: string;
  model_version?: string;
  cadence?: "weekly";
  period_start?: string;
  period_end?: string;
};

// ── IPO Research ────────────────────────────────────────────────────────────

export type IpoCalendarEntry = {
  symbol: string;
  company_name?: string | null;
  region: string;
  exchange?: string | null;
  ipo_date?: string | null;
  price_range_low?: number | null;
  price_range_high?: number | null;
  offer_price?: number | null;
  shares_offered?: number | null;
  total_raised_usd?: number | null;
  market_cap_at_ipo?: number | null;
  sector?: string | null;
  industry?: string | null;
  status: "upcoming" | "priced" | "trading" | "withdrawn";
};

export type IpoCalendarResponse = {
  ok: boolean;
  upcoming: IpoCalendarEntry[];
  recent: IpoCalendarEntry[];
  total: number;
};

export type IpoPricingView = "CHEAP" | "FAIR" | "EXPENSIVE";

export type IpoResearch = {
  symbol: string;
  region: string;
  run_ts: string;
  ipo_date?: string | null;
  pricing_view?: IpoPricingView | null;
  first_trade_view?: string | null;
  post_lockup_view?: string | null;
  view: "POSITIVE" | "NEUTRAL" | "NEGATIVE";
  conviction?: number | null;
  thesis?: string | null;
  first_trade_range?: { low_pct: number; mid_pct: number; high_pct: number } | null;
  target_6m?: number | null;
  target_range?: { low?: number; base?: number; high?: number } | null;
  upside_pct?: number | null;
  lockup_analysis?: {
    expiry_date?: string;
    shares_pct?: number;
    risk_level?: "HIGH" | "MEDIUM" | "LOW";
    narrative?: string;
  } | null;
  peer_ipo_comps?: Array<Record<string, unknown>> | null;
  s1_vs_roadshow?: { divergences?: Array<{ topic: string; s1_says: string; market_expects: string }> } | null;
  valuation_vs_peers?: { implied_ps?: number; peer_median_ps?: number; premium_pct?: number } | null;
  bull_cases?: Array<{ title: string; body: string }> | null;
  bear_cases?: Array<{ title: string; body: string }> | null;
  risks?: string | null;
  catalysts?: Array<Record<string, unknown>> | null;
  why_now?: string | null;
  checklist_json?: Record<string, unknown> | null;
  price_snapshot?: { price?: number; market_cap?: number } | null;
};

export type IpoPeersResponse = {
  ok: boolean;
  symbol: string;
  peers: IpoCalendarEntry[];
};

export type IpoWatchlistEntry = {
  id?: number;
  company_name: string;
  symbol?: string | null;
  region?: string;
  sector?: string | null;
  stage: "rumored" | "confidential_filing" | "s1_filed" | "listed";
  last_private_valuation?: number | null;
  estimated_timeline?: string | null;
  source_url?: string | null;
  notes?: string | null;
  added_by?: string;
  is_active?: boolean;
  created_at?: string;
  updated_at?: string;
};

// ── Authored-Conviction Coverage (ACC) — the user-authored conviction artifact.
// The "confident hold, because →" capture: the *capture* step of the
// Answer→Capture→Revisit→Compound loop. Mirrors the
// POST /engines/thesis/examined-conviction body (`reason` required server-side).
export type ExaminedConviction = {
  symbol: string;
  /** Driver-model plan, Phase 4: the user's column of the driver table. */
  user_driver_values?: Record<string, number>;
  repriced_value?: number | null;
  revisit_driver_id?: string | null;
  stance_action: "hold" | "add" | "trim" | "exit" | "conviction_buy" | "watching" | "pass";
  /** The "because →" — required (server 400s on empty). */
  reason: string;
  stance?: "bullish" | "neutral" | "bearish";
  /** 0–100. */
  conviction?: number;
  /** Falsifiable revisit trigger, e.g. "hold unless FCF margin <22% at next print". */
  revisit_condition?: string;
  /** When to revisit, e.g. "Q3 earnings" or a date. */
  revisit_by?: string;
  /** How the user arrived at the decision moment. Default "pull". */
  trigger_provenance?: "price" | "filing" | "guidance" | "rating" | "pull";
  /** Best-effort count of Dawo evidence tiles seen while authoring. */
  grounded_signals?: number;
  region?: string;
  /** What produced this artifact — e.g. "stance" (default), "valuation_edit"
   *  (a driver edit is an examined conviction). */
  source_artifact?: string;
  /** XE UX Phase C3 — structured (machine-resolvable) revisit fields. When set
   *  (pre-filled from the engine's bear trigger via getSuggestedRevisit), the
   *  conviction ADOPTS the falsifier so a matching scenario trigger firing
   *  resolves it (condition_fired). All optional. */
  revisit_metric?: string | null;
  revisit_comparator?: string | null;
  revisit_threshold?: number | null;
  /** What the Price Needs: compare the next print to the bar on the day it prints, not to a fixed number. */
  revisit_relative_to_bar?: boolean;
  revisit_unit?: string | null;
  revisit_source_run_ts?: string | null;
  /** What was on screen when this was written — the THEN the payback block
   *  compares against. Absent on convictions recorded before it existed, and
   *  the block degrades to "here is what you said" rather than inventing one. */
  context?: {
    reason_ids?: string[];
    required_5y_cagr?: number | null;
    spot?: number | null;
    card_id?: string | null;
  };
};

// GET /engines/thesis/acc — the user's current Authored-Conviction Coverage.
export type ACCSummary = {
  ok: boolean;
  user_id?: string;
  total_portfolio_value?: number;
  held_positions?: number;
  examined_positions?: number;
  /** THE north star (per user) — % of portfolio $ under an authored conviction. */
  acc_weight_pct?: number;
  /** Leading input #1 — examined positions / held positions. */
  acc_count_pct?: number;
  price_triggered_share?: number;
  median_grounding_depth?: number;
  error?: string;
};

// GET /engines/thesis/examined-conviction/{symbol} — the user's OWN authored
// calls on this symbol, newest first. This is the visible record (ACC M1) —
// the user is the author; Dawo keeps the record and alerts on changes. NOT
// Dawo's verdict history (that's ConvictionTimeline).
export type ExaminedConvictionRow = {
  id: number | string;
  user_driver_values?: Record<string, number> | null;
  repriced_value?: number | null;
  revisit_driver_id?: string | null;
  revisit_comparator?: string | null;
  revisit_threshold?: number | null;
  revisit_relative_to_bar?: boolean | null;
  stance?: "bullish" | "neutral" | "bearish" | null;
  stance_action: "hold" | "add" | "trim" | "exit" | "conviction_buy" | "watching" | "pass";
  conviction?: number | null;
  reason: string;
  revisit_condition?: string | null;
  revisit_by?: string | null;
  trigger_provenance?: "price" | "filing" | "guidance" | "rating" | "pull" | null;
  source_artifact?: string | null;
  /** Set once a revisit condition resolves (Phase 2). Null while open. */
  resolved_outcome?: "held_correct" | "condition_fired" | "reversed_early" | string | null;
  resolved_at?: string | null;
  created_at: string;
};

export type ExaminedConvictionsResponse = {
  ok: boolean;
  symbol?: string;
  convictions?: ExaminedConvictionRow[];
  error?: string;
};

// GET /engines/thesis/open-questions — held positions with no fresh authored
// conviction, biggest-first. `open[0]` is the biggest open question. The
// passive "reason to return" — a LIST, never a push.
export type OpenQuestionPosition = {
  symbol: string;
  mkt_value?: number | null;
  weight_pct?: number | null;
};

export type OpenQuestions = {
  ok: boolean;
  open?: OpenQuestionPosition[];
  examined_count?: number;
  held_count?: number;
  total_value?: number;
  error?: string;
};


// ── Driver model (Phase 3/4): the consultation read ─────────────────────────
export type DriverSource<T = number> = { value?: T | null; path?: (number | null)[]; basis?: string; [k: string]: unknown };
export type DriverRow = {
  label: string;
  unit: "pct" | "ratio" | string;
  kind?: string | null;
  segment?: string | null;
  history_source?: string | null;
  carrier?: boolean;
  reported: DriverSource & { n_observations?: number };
  trend: DriverSource & { unpriceable?: boolean; carried?: boolean };
  consensus: DriverSource;
  price_implied: DriverSource & { price_at?: number | null };
  analysis_admission?: { status?: "admitted" | "unobserved" | "no_company_print" | "base_line_unobserved" | string | null; blocked_price_needs?: number | null };
  evidence_implied: { lean?: string | null; basis?: string; for?: number; against?: number; n?: number; pending?: number };
  user: DriverSource;
};
export type DriverSensitivity = {
  driver_id: string; shock_size: number; shock_basis: string;
  price_up?: number | null; price_down?: number | null;
  up_pct?: number; down_pct?: number; span_pct?: number; unavailable?: string;
};
/** What the Price Needs (release 1): deterministic views of the read. */
export type Expectations = {
  sentence?: { text: string | null; sub?: string | null; basis?: string;
               parts?: { driver_id?: string; label?: string; unit?: string; bar?: number; trend?: number | null; last_print?: number | null;
                         last_print_period?: string | null; vs_trend?: string | null; vs_print?: string | null; spot?: number | null;
                         others_that_reach?: string[]; common_delta?: number } } | null;
  ruler?: Array<{ driver_id: string; label: string; unit: string;
                  last_print: { value: number | null; period_end: string | null; n?: number | null };
                  trend: number | null; street: number | null; price_needs: number | null; blocked_price_needs?: number | null;
                  analysis_admission?: "admitted" | "unobserved" | "no_company_print" | "base_line_unobserved" | string | null;
                  alone_unreachable: boolean; unpriceable: boolean; span_pct?: number | null;
                  scale: { min: number; max: number }; print_off_scale?: boolean; street_basis?: string | null }>;
  path?: { driver_id: string; label: string; unit: string; years: number[]; price_needs: number[]; trend: Array<number | null>;
           street?: Array<number | null> | null; street_total?: Array<number | null> | null; street_total_basis?: string | null;
           last_print?: { value: number | null; period_end: string | null } | null; basis?: string } | null;
  against?: { driver_id: string; label: string; bar: number; unit: string; vocabulary?: string[];
              lines: Array<{ yardstick: string; state: string; detail: string; source?: string | null; basis?: string }> } | null;
  /** Where the gap between the at-trend price and today's price could sit: each lever that closes it alone (register 78). */
  gap?: { spot: number; at_trend: number; gap_pct: number; text: string; basis?: string;
          levers: Array<{ lever: string; label: string; needs: number | null; reference: number | null; unit: string; state: string; detail: string }>;
          /** The multiple against the name's own history, its sector peers and its themes (phase 3). */
          context?: Array<{ label: string; state: string; detail: string }>; context_text?: string | null } | null;
  basis?: string;
};

/** What the Price Needs (release 2): the frontier and the bar in dollars, from /engines/drivers/{symbol}/frontier. */
export type FrontierAxis = { driver_id: string; label: string; unit: string; levels: number[]; center: number; step: number;
                             trend: number; bar: number | null; last_print: number | null; last_print_period: string | null };
export type Frontier = { ok: boolean; reason?: string; spot?: number; axes?: { a: FrontierAxis; b: FrontierAxis | null }; one_row?: boolean; why_one_row?: string | null;
                         cells?: Array<Array<number | null>>; states?: Array<Array<"on" | "above" | "below" | null>>;
                         anchors?: { at_trend: number | null; at_bar: number | null; read_at_trend: number | null; spot: number | null };
                         on_line_band?: number; basis?: string };
export type DollarScale = { ok: boolean; reason?: string; driver_id?: string; label?: string; unit?: string; line?: string; fy?: string;
                            level?: number; level_source?: string; years?: number; at_bar?: number[] | null; at_trend?: number[] | null;
                            stated_figures?: Array<{ counterparty: string; relation?: string | null; kind?: string; title?: string; description?: string | null;
                                                     filed?: string | null; url?: string | null; source?: string; is_guidance?: boolean }>;
                            basis?: string };
/** What the Price Needs (release 3): the bar over time for one driver, from the read ledger. */
export type BarHistory = { ok: boolean; symbol: string; driver_id: string; label?: string; unit?: string; error?: string;
                           bars?: Array<{ read_at: string; price_needs: number; trend: number | null; spot: number | null; last_print: number | null;
                                          last_print_period: string | null; outcome: string | null; next_print: number | null; next_print_period: string | null }>;
                           prints?: Array<{ period_end: string; value: number; source?: string | null }>;
                           first_read?: string | null; n_days?: number;
                           moved?: { from: number; to: number; since: string; delta: number; threshold: number; material: boolean; basis?: string;
                                     rederived?: { from_version: number | null; to_version: number | null; on: string; bar_before: number; bar_after: number } | null } | null;
                           basis?: string };
export type RestsOn = { driver_id: string; label: string; bar: number | null; trend: number | null; last_print: number | null;
                        analysis_version?: number | null;
                        alone_unreachable: boolean; state: string; your_bar: number | null; your_state: string | null };

export type FrontierResponse = { ok: boolean; symbol: string; reason?: string; structure?: { version: number; status: string };
                                 frontier?: Frontier; scale?: DollarScale; note?: string };

/** The read audit (2026-09-13): deterministic checks over a read, its known weaknesses. */
export type ReadAuditFlag = { code: string; severity: "high" | "medium" | "low"; text: string; driver_id?: string };
export type ReadCriticFinding = { code: string; severity: "high" | "medium" | "low"; driver_id?: string | null; text: string; fix?: string };
export type ReadIntegrityGateItem = { code: string; text: string; driver_id?: string | null; root_cause?: string | null; repair?: string | null };
export type ReadRepair = { ok?: boolean; changed?: boolean; status?: string; version?: number; from_version?: number;
                           actions?: Array<{ kind?: string; root_cause?: string; driver_id?: string | null; before?: unknown; after?: unknown; reason?: string }>;
                           unfixed?: Array<Record<string, unknown>>; error?: string; rejected_repair?: string[] };
export type ReadAudit = { flags: ReadAuditFlag[]; n_high: number; n_medium: number; checks?: Record<string, unknown>; audited_at?: string;
                          gate?: { status: "pass" | "degraded" | "blocked"; blockers?: ReadIntegrityGateItem[]; warnings?: ReadIntegrityGateItem[];
                                   checked_at?: string; checks?: Record<string, unknown> } | null;
                          repair?: ReadRepair | null;
                          critic?: { ok?: boolean; model?: string; findings?: ReadCriticFinding[]; read_summary?: string; critiqued_at?: string } | null };

export type DriverConsultation = {
  audit?: ReadAudit;
  ok: boolean;
  symbol: string;
  reason?: string;
  error?: string;
  expectations?: Expectations | null;
  structure?: {
    archetype: string; status: "fallback" | "draft" | "active" | string; version: number;
    authored_by?: string | null; reviewed_by?: string | null;
    segments?: Array<{ id: string; label: string; weight: number; source?: string; growth_expr?: string;
                      drivers?: Array<{ id: string; label?: string; unit?: string; kind?: string; history_source?: string }> }>;
    margin_expr?: string; margin_basis?: string; collapsed?: string[]; rationale?: string | null;
    identity?: { ok?: boolean; years_checked?: number; max_error?: number; reason?: string | null;
                 decomposition?: Array<{ segment: string; status: string; note?: string }> } | null;
  };
  price?: { spot: number | null; model_baseline: number | null; at_trend: number | null; wacc: number | null;
            /** The margin the company steers by and the cash margin the kernel priced from it (register 76). */
            margin_bridge?: { basis?: string; label?: string | null; text?: string; stated_y1?: number | null; stated_y5?: number | null;
                              kernel_y1?: number | null; kernel_y5?: number | null; ratios?: Record<string, unknown> } | null;
            terminal?: { sector?: string | null; multiple?: number | null; scale?: number | null; effective?: number | null } | null;
            needs_common_growth_delta?: { value: number | null; basis?: string; price_at?: number | null } | null;
            /** Set when the trend read sits more than 3x either side of spot: read the deltas, not the level. */
            extreme?: { ratio: number; note: string } | null;
            stamp?: Record<string, unknown> | null };
  drivers?: Record<string, DriverRow>;
  /** Seam B: the tagged claims behind each driver. Direction only, never a magnitude. */
  evidence?: Record<string, { lean?: string | null; basis?: string; net?: number; for?: number; against?: number; unclear?: number;
                              pending?: number;
                              claims?: Array<{ claim_id: string; polarity: string; tier?: string; source?: string; tag_source?: string;
                                               confidence?: number | null; weight?: number; text?: string; broadcast?: boolean }> }>;
  sensitivities?: DriverSensitivity[];
  variant_perception?: Record<string, { price_implied: number; trend: number; delta: number }>;
  carried?: Record<string, { carrier?: string; unobserved?: string[]; basis?: string }>;
  coverage?: { drivers?: Record<string, { n: number; quarterly: number; sources: string[]; provenance: boolean; meets_gate: boolean }>;
               n_drivers?: number; n_meeting?: number; share_with_4_quarterly?: number | null };
  case?: { version?: number; stale?: boolean; created_at?: string; leaks_caught?: number;
           story?: string | null; bear_mechanism?: string | null; base_mechanism?: string | null; bull_mechanism?: string | null;
           street_where_we_differ?: string | null; street_driving_assumption?: string | null;
           drivers?: Array<{ name?: string; direction?: string; mechanism?: string; maps_to?: string | null }>;
           /** Seam C v2: the case on driver deltas. Every field is prose or a driver reference. */
           fragile?: Array<{ driver_id: string; mechanism?: string | null; what_the_claims_say?: string | null }>;
           bear_weighting?: string | null; bear_drivers?: string[];
           bull_weighting?: string | null; bull_drivers?: string[];
           watch?: Array<{ driver_id: string; observable: string; why?: string | null }>;
           variant_perception?: string | null } | null;
  fragile?: Array<{ driver_id: string; label: string; trend: number; price_implied: number; delta: number; span_pct: number;
                    reported?: number | null; n_observations?: number }>;
  occasion?: { kind?: string; headline?: string; detail?: Record<string, unknown> | string | null; id?: number | string } | null;
  /** Named watches on this name's drivers (non-filing inputs): conditions over series and counterparty claims. */
  watches?: { id?: number; driver_id: string; label: string; summary?: string; fired?: number; answered?: number; total?: number;
              conditions?: { id?: string; kind?: string; note?: string; tier?: number; status?: string; fired?: boolean | null; detail?: string;
                             label?: string; source_name?: string; source_url?: string | null;
                             last_print?: { period?: string; value?: number; source_ref?: string | null } | null;
                             hits?: { counterparty?: string; filed?: string; title?: string; direction?: string; url?: string | null }[] }[] }[];
  /** Material 8-Ks the read has seen (2026-09): what the company filed, and where each claim lands. */
  events?: { filed?: string | null; items?: string | null; url?: string | null; headline?: string | null; accession?: string; n_claims?: number;
             claims?: { title?: string; kind?: string; driver_id?: string | null; driver_label?: string | null; polarity?: string | null }[] }[];
  position?: { qty: number; avg_cost?: number | null; mkt_value?: number | null; weight_pct?: number | null; unrealized_pnl_pct?: number | null } | null;
  capture?: ExaminedConvictionRow | null;
  record?: Array<{ conviction_id: number | string; recorded_at: string; stance_action: string; reason: string;
                   repriced_value?: number | null; resolved_outcome?: string | null;
                   revisit?: { driver_id?: string | null; comparator?: string | null; threshold?: number | null };
                   drivers: Array<{ driver_id: string; authored: number; printed: number | null; printed_at?: string | null; delta: number | null }> }>;
};
export type DriverReprice = {
  ok: boolean; reason?: string; price?: number | null; spot?: number | null; vs_spot?: number | null;
  at_trend?: number | null; applied?: Record<string, number>; ignored?: Record<string, string>;
  stance?: "add" | "hold" | "trim" | null; stance_basis?: string; basis?: string;
};


/** Authored-conviction coverage per holding (Portfolio tab, 2026-09). */
export type ConvictionCoverage = {
  ok: boolean;
  holdings?: {
    symbol: string; qty?: number | null; mkt_value?: number | null; weight_pct?: number | null; unrealized_pnl_pct?: number | null;
    structure?: { version?: number; status?: string; reviewed_by?: string | null } | null;
    last_print?: string | null;
    read?: { as_of?: string | null; spot?: number | null; trend_price?: number | null; common_growth_delta?: number | null;
             analysis_version?: number | null; driver_snapshot_hash?: string | null } | null;
    analysis_version?: number | null;
    read_id?: string | null;
    driver_snapshot_hash?: string | null;
    read_consistent?: boolean;
    read_consistency?: { status?: string; structure_version?: number | null; context_version?: number | null; rests_on_version?: number | null };
    view?: { stance?: string | null; reason?: string | null; created_at?: string | null; revisit?: string | null; repriced?: number | null } | null;
    /** What the Price Needs (release 3): the driver the price rests on, its bar, and the user's own. */
    rests_on?: RestsOn | null;
  }[];
  coverage?: { n_holdings: number; n_with_view: number; money_pct: number; n_with_read: number };
  shared_dependencies?: Array<{ counterparty: string; symbols: string[]; weight_pct: number; basis?: string }>;
};
