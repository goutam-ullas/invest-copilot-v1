/**
 * Phase 7 — TypeScript types for the per-symbol research payload.
 *
 * The backend (Phase 1–6.1) persists the Lead Analyst verdict and all
 * forward-looking signals into `analyst_research.thesis_json.checklist`
 * and a handful of dedicated tables. `AnalystChecklist` in `types.ts` is
 * deliberately loose (`[k: string]: any`); this file narrows the new
 * Phase 5.5 / 6 / 6.1 keys the redesigned per-symbol frontend reads so
 * callers get IntelliSense + compile-time nulls.
 *
 * All types are optional by design — any given row can have null fields
 * when the LA bypassed a tool or the symbol lacks historical data.
 * Frontend components MUST degrade gracefully to an "insufficient data"
 * empty state per field, never assume presence.
 */

// ---------------------------------------------------------------------------
// Phase 5.5 — Professional-parity fields on the finalize_report payload
// ---------------------------------------------------------------------------

/** Phase 5.5a — what consensus misses; 1-3 sentences. */
export type VariantPerception = string | null;

/**
 * Phase 5.5b — asymmetry summary. Values >2.0 are attractive,
 * <1.0 suggests skewed downside.
 * `upside_pct` and `downside_pct` are relative to current price.
 */
export type RiskRewardSnapshot = {
  risk_reward_ratio?: number | null;
  risk_reward_prob_weighted?: number | null;
  upside_pct?: number | null;
  downside_pct?: number | null;
};

/**
 * Phase 5.5c — days until the next material catalyst.
 * Null when no catalyst data is in context (the LA must NOT guess).
 */
export type TimeToCatalyst = {
  time_to_catalyst_days?: number | null;
  catalysts?: CatalystItem[];
};

export type CatalystItem = {
  date?: string | null; // ISO date
  title?: string | null;
  type?: string | null; // e.g. "earnings", "regulatory", "product_launch"
  thesis_relevance?: "high" | "medium" | "low" | string | null;
  days_out?: number | null;
};

// ---------------------------------------------------------------------------
// Phase 5.5d — Reverse DCF (market-implied growth rate)
// ---------------------------------------------------------------------------

export type ReverseDcf = {
  current_price?: number | null;
  implied_growth_5y?: number | null;
  /** Consensus NTM growth from `consensus_estimates`, if available. */
  consensus_growth_ntm?: number | null;
  /** Δ in basis points between implied and consensus. Negative = market priced below consensus. */
  implied_minus_consensus_bps?: number | null;
  interpretation?: string | null;
  wacc_used?: number | null;
  implied_price_check?: number | null;
};

// ---------------------------------------------------------------------------
// Phase 6.1b — Probability-weighted scenario + tornado sensitivity
// ---------------------------------------------------------------------------

/**
 * Stress test summary. When bull/base/bear scenarios are named in
 * `run_scenario_stress`, this includes the probability-weighted
 * `expected_price` + `risk_reward_ratio` block.
 */
export type StressSummary = {
  // Aggregate stats (always present when there were any scenarios)
  max_price?: number | null;
  min_price?: number | null;
  mean_price?: number | null;
  spread_pct?: number | null;

  // Present when scenarios included names "bull" / "base" / "bear":
  expected_price?: number | null;
  probability_weights?: { bull: number; base: number; bear: number } | null;
  probability_source?: "researcher_packet" | "default_prior_25_50_25" | string | null;

  // Phase 5.5b additions (current price reconciliation):
  current_price?: number | null;
  upside_pct?: number | null;
  downside_pct?: number | null;
  risk_reward_ratio?: number | null;
  risk_reward_prob_weighted?: number | null;
};

/** One row in the tornado chart — per-assumption sensitivity. */
export type SensitivityVariable = {
  assumption: string; // e.g. "base_growth", "wacc", "margin_y5"
  shock_pct: number; // typically 0.10
  price_up: number;
  price_down: number;
  delta_up_pct: number;
  delta_down_pct: number;
  span_pct: number; // |delta_up_pct - delta_down_pct|
};

/**
 * Phase 6.1b tornado output. Either from `run_tornado_analysis`
 * (Step 3b optional) or from the deterministic fallback in
 * `blend_analyst_verdict` (Phase 7 pre-req, commit 0a063a13).
 */
export type SensitivityAnalysis = {
  top_sensitivity?: string | null;
  confidence_band_pct?: number | null;
  ranked?: SensitivityVariable[] | null;
  interpretation?: string | null;
  shock_pct?: number | null;
  baseline_price?: number | null;
  /** Non-null when computed by the deterministic fallback path. */
  source?: "deterministic_fallback" | "lead_analyst" | string | null;
};

// ---------------------------------------------------------------------------
// Phase 6.1a — Segment model (sum-of-parts DCF)
// ---------------------------------------------------------------------------

export type SegmentDcfRow = {
  name: string;
  current_revenue?: number | null;
  fraction_of_revenue?: number | null;
  operating_margin?: number | null;
  ebitda_margin?: number | null;
  /** Per-segment DCF EV. Legacy field name; the LA tool actually emits
   *  `enterprise_value` — readers should accept either. */
  dcf_value?: number | null;
  /** Per-segment DCF EV (canonical field name from the segment_model
   *  tool handler). */
  enterprise_value?: number | null;
  /** Pre-computed share of total enterprise value (0..1). The tool
   *  emits this so SOTP renderers don't have to re-divide. */
  pct_of_total?: number | null;
  /** Year-N projected revenue (5y forward by default). */
  year_n_revenue?: number | null;
  /** Year-N projected EBITDA margin (0..1). */
  year_n_ebitda_margin?: number | null;
  fy?: number | null;
  fp?: string | null;
};

export type SegmentModelOutput = {
  segments?: SegmentDcfRow[];
  total_enterprise_value?: number | null;
  net_debt?: number | null;
  equity_value?: number | null;
  implied_price?: number | null;
  shares_outstanding?: number | null;
  auto_seed_meta?: {
    auto_seeded?: boolean;
    source?: string | null;
    n_segments?: number | null;
    default_growth?: number | null;
    default_margin?: number | null;
    n_periods_for_cagr?: number | null;
    n_segments_with_cagr?: number | null;
  } | null;
};

// ---------------------------------------------------------------------------
// Phase 1–6.1 — Bull / Bear filing-evidence (from bull_champion + adversarial_challenge)
// ---------------------------------------------------------------------------

export type FilingEvidenceItem = {
  title?: string | null;
  body?: string | null;
  /** Peer analog citation (e.g. "CA Prop 22 → UBER +3.5% cost base over 18mo"). */
  peer_analog?: string | null;
  /** Filing source line (shown in EvidenceDrawer on click). */
  source_line?: string | null;
  /** Category (for future grouping). */
  category?: string | null;
};

// ---------------------------------------------------------------------------
// Phase 2 — Filing risks / opportunities tables (new endpoints in PR 3)
// ---------------------------------------------------------------------------

export type FilingRiskItem = {
  title: string;
  description: string;
  severity: "HIGH" | "MEDIUM" | "LOW" | string;
  /** Phase 4a enriched metadata. */
  probability_band?: "HIGH" | "MEDIUM" | "LOW" | null;
  magnitude_band?: "SMALL" | "MEDIUM" | "LARGE" | null;
  segment_affected?: string | null;
  peer_analog?: string | null;
  consensus_priced_in?: boolean | null;
  time_horizon?: "near" | "medium" | "long" | string | null;
  source_line?: string | null;
  category?: string; // injected by the server when flattening categories
};

export type FilingOpportunityItem = FilingRiskItem & {
  /** Phase 2 flag — only on opportunities. */
  disruption_winner_context?: boolean | null;
};

export type FilingRisksResponse = {
  as_of?: string | null;
  accession_no?: string | null;
  disruption_flag?: boolean | null;
  summary?: string | null;
  items: FilingRiskItem[];
};

export type FilingOpportunitiesResponse = {
  as_of?: string | null;
  accession_no?: string | null;
  disruption_winner?: boolean | null;
  summary?: string | null;
  items: FilingOpportunityItem[];
};

// ---------------------------------------------------------------------------
// Phase 6.1f — Multi-quarter guidance trajectory + track record
// ---------------------------------------------------------------------------

export type GuidanceDirection = "raised" | "maintained" | "lowered" | string;

export type GuidanceTrajectory = {
  /** Newest first, up to n quarters of `forward_guidance.revenue_direction`. */
  directions: GuidanceDirection[];
  n_quarters: number;
  pattern: "durable_raise" | "durable_cut" | "mixed" | "insufficient";
  consecutive_raises: number;
  consecutive_cuts: number;
};

export type GuidanceTrackRecord = {
  quarters_evaluated: number;
  n_met: number;
  n_miss: number;
  n_beat: number;
  reliability_score?: number | null;
  recent_streak?: string | null;
  guidance_credibility_band: "HIGH" | "MEDIUM" | "LOW" | "INSUFFICIENT";
  data_source?: "earnings_actuals" | "earnings_events" | "none";
};

// ---------------------------------------------------------------------------
// Phase 1 — Earnings transcript signals (Pro gated)
// ---------------------------------------------------------------------------

export type TranscriptSignals = {
  quarter_label?: string | null;
  call_date?: string | null;
  summary?: string | null;
  forward_guidance?: {
    revenue_direction?: GuidanceDirection | null;
    margin_direction?: GuidanceDirection | null;
    capex_direction?: GuidanceDirection | null;
    guidance_horizon?: string | null;
    key_guidance_quote?: string | null;
  } | null;
  qna_concerns?: string[];
  secular_narrative?: { theme?: string; time_horizon?: string; thesis?: string }[];
  analyst_endorsements?: {
    topic?: string;
    endorsement_summary?: string;
    conviction_signal?: string | null;
  }[];
  confidence_signals?: {
    tone?: string | null;
    hedging_count?: number | null;
    dont_know_count?: number | null;
    deflection_count?: number | null;
    conviction_count?: number | null;
  } | null;
  raised_topics?: string[];
};

// ---------------------------------------------------------------------------
// Phase 6.1a — Company segments (FMP-fed)
// ---------------------------------------------------------------------------

export type CompanySegmentRow = {
  name: string;
  current_revenue: number;
  fraction_of_revenue: number;
  fy?: number | null;
  fp?: string | null;
  operating_income?: number | null;
  ebitda?: number | null;
};

/** Multi-period response shape: { period_end: segments[] }.
 *  operating_income + capex are optional — only populated when the
 *  Phase C segment-earnings extractor has run for the symbol (FMP
 *  itself only segments revenue). */
export type SegmentHistory = Record<
  string,
  Array<{
    name: string;
    revenue: number;
    operating_income?: number | null;
    capex?: number | null;
  }>
>;

// ---------------------------------------------------------------------------
// Consolidated financials trajectory (Phase A, 2026-05-16)
// ---------------------------------------------------------------------------

/** One annual fiscal-year row of consolidated financials read from
 *  `company_facts_canonical` (XBRL). All numeric fields are nullable —
 *  the backend leaves them null when no XBRL concept maps to the metric.
 *  Cash flow + capital return fields (Phase B): always reported as
 *  positive magnitudes. */
export type ConsolidatedFinancialsRow = {
  fy: number;
  period_end: string | null;
  revenue: number | null;
  operating_income: number | null;
  net_income: number | null;
  gross_profit: number | null;
  cash: number | null;
  total_debt: number | null;
  op_cash_flow?: number | null;
  capex?: number | null;
  fcf?: number | null;
  dividends_paid?: number | null;
  buybacks_paid?: number | null;
};

export type ConsolidatedFinancialsHistory = {
  symbol: string;
  annual: ConsolidatedFinancialsRow[];
};

// ---------------------------------------------------------------------------
// Phase 7.2 — Verdict reconciliation (view derived from expected_price)
// ---------------------------------------------------------------------------

/**
 * A risk to watch that couldn't be fully expressed through DCF inputs,
 * WACC premium, or scenario probabilities. Rendered as "Risks to watch"
 * in the Thesis tab — caveats do NOT flip the view.
 *
 * Categories are open-ended but common ones: "momentum",
 * "consensus_revision", "governance", "binary_regulatory",
 * "technology_risk", "macro".
 */
export type Caveat = {
  severity: "HIGH" | "MEDIUM" | "LOW" | string;
  category: string;
  description: string;
  signal_source?: string | null;
};

/**
 * Probability weights on bull/base/bear scenarios. Must sum to ~1.0.
 * Published alongside `expected_price` so consumers can reconstruct the
 * weighting logic.
 */
export type ScenarioProbabilities = {
  bull: number;
  base: number;
  bear: number;
  rationale?: string | null;
};

/**
 * Macro Research Desk — Track A1 scenario-tilt provenance. Records HOW the
 * current macro regime moved the bull/base/bear odds (e.g. shifted the bear
 * scenario +5pp because the sector faces a regime headwind in this cycle).
 * Persisted into `thesis_json.checklist.macro_tilt` (backend evidence.py +
 * lead_analyst.persist_verdict). Present only when MACRO_SCENARIO_TILT_ENABLED
 * is on AND a tilt was applied — absent/null otherwise. This is an EXPLANATION
 * of the odds (the odds shown already include the adjustment), never advice.
 */
export type MacroTilt = {
  /** Scenario odds before the regime adjustment. */
  pre?: ScenarioProbabilities | null;
  /** Scenario odds after the regime adjustment (== the odds rendered). */
  post?: ScenarioProbabilities | null;
  /** Change to the bear weight, in percentage points (e.g. +5.0). */
  delta_bear_pp?: number | null;
  /** One-line plain-English summary of the regime read. */
  rationale?: string | null;
  /** The specific macro signals that fired (e.g. "curve_inverted_3m"). */
  signals?: string[] | null;
};

// ---------------------------------------------------------------------------
// Phase 7 — Aggregated checklist type for the redesigned per-symbol page
// ---------------------------------------------------------------------------

/**
 * All Phase 5.5–6.1 keys the frontend reads from `thesis_json.checklist`.
 * Extends the loose `AnalystChecklist` with strongly-typed additions for
 * the new visuals.
 */
export type PhaseSixChecklist = {
  // Phase 5.5a
  variant_perception?: VariantPerception;

  // Phase 5.5b
  risk_reward_ratio?: number | null;
  risk_reward_prob_weighted?: number | null;

  // Phase 5.5c
  time_to_catalyst_days?: number | null;
  catalysts?: CatalystItem[];

  // Phase 5.5d + Phase 6.1b diagnostics
  reverse_dcf?: ReverseDcf | null;
  stress_summary?: StressSummary | null;
  sensitivity_analysis?: SensitivityAnalysis | null;

  // Phase 6.1a
  segment_model?: SegmentModelOutput | null;

  // Phase 1 filing evidence (structured from bull_champion + adversarial_challenge)
  bull_champion?: { items?: FilingEvidenceItem[] } | null;
  adversarial_challenge?: { items?: FilingEvidenceItem[] } | null;

  // Phase 7.2 — verdict reconciliation artifacts
  expected_price?: number | null;
  scenario_probabilities?: ScenarioProbabilities | null;
  // Macro Research Desk — Track A1: how the current regime moved the odds
  // above. Present only when the tilt flag is on AND a tilt was applied.
  macro_tilt?: MacroTilt | null;
  caveats?: Caveat[];
  reconciliation_forced?: boolean;
  reconciliation_errors?: string[];
  finalize_retries?: number;

  // Phase 7.2b / 7.2c / 7.4 — canonical scenario triad + the source label.
  //   "blended_multi_method" — base = DCF + Forward P/E + consensus + peer blend
  //                            (Phase 7.4, preferred for premium-multiple names)
  //   "segment_weighted"     — per-segment SOTP (Phase 7.2c, multi-segment)
  //   "aggregate_dcf"        — consolidated DCF fallback (Phase 7.2b)
  //   "forward_pe_only"      — sector_bypass (banks/REITs/insurance, Phase 7.4)
  canonical_targets?: {
    target_low: number;
    target_base: number;
    target_high: number;
    source:
      | "blended_multi_method"
      | "segment_weighted"
      | "aggregate_dcf"
      | "forward_pe_only"
      | string;
    n_segments?: number;
    blended_target?: number;
    blended_methods?: Array<{ method: string; price?: number; weight?: number; note?: string }>;
    dcf_fallback_base?: number;
    note?: string;
  } | null;
  triad_source?:
    | "blended_multi_method"
    | "segment_weighted"
    | "aggregate_dcf"
    | "forward_pe_only"
    | string
    | null;

  // Sell-side consensus (pre-existing, read by Conviction Compass)
  sell_side_pt?: number | null;
  sell_side_pt_high?: number | null;
  sell_side_pt_low?: number | null;
  sell_side_dispersion?: number | null;

  // Scorecard (pre-existing, read by Conviction Compass vote-margin)
  scorecard?: {
    valuation?: number | null;
    quality?: number | null;
    momentum?: number | null;
    consensus?: number | null;
    risk?: number | null;
    optionality?: number | null;
    view?: string | null;
    suggested_view?: string | null;
  } | null;
};

// ===========================================================================
// Phase 7.7c — types for the per-scenario data surfaced under
// `data.scenario_detail` from `_shape_research_dual_channel()`. All fields
// are optional because pre-Phase-7.5 rows + ETFs lack the payload entirely;
// the frontend renders nothing for absent data.
// ===========================================================================

/** Stage 1 — modeling frame the LA declared via `understand_symbol`. */
export type ModelingFrame = {
  business_model?: string;
  primary_value_drivers?: string[];
  valuation_method_weights?: {
    dcf?: number;
    forward_pe?: number;
    peer?: number;
    consensus?: number;
    consensus_pt?: number;
    peg?: number;
    [k: string]: number | undefined;
  };
  key_risks_to_model?: Array<{
    name?: string;
    mechanism?: string;
    magnitude_hint?: string;
    [k: string]: unknown;
  }>;
  key_opportunities_to_model?: Array<{
    name?: string;
    mechanism?: string;
    magnitude_hint?: string;
    [k: string]: unknown;
  }>;
  method_limits?: Array<{ method?: string; why?: string }>;
  modeling_rationale?: string;
};

/** Phase 7.6b — mandatory per-scenario forward_pe declaration. */
export type ForwardPeBlock = {
  mode?: "auto_approved" | "custom" | string;
  rationale?: string;
  multiple?: number;
  evidence_citations?: string[];
};

/** Phase 7.6b — mandatory per-scenario peer_multiples declaration. */
export type PeerMultiplesBlock = {
  mode?: "auto_approved" | "custom" | string;
  rationale?: string;
  ev_ebitda_multiple?: number;
  peer_set_override?: string[];
  evidence_citations?: string[];
};

/** Phase 7.6c — optional per-scenario optionality add-on. */
export type OptionalityEvidence = {
  mechanism?: string;
  magnitude_source?:
    | "tam_study"
    | "analog_deal"
    | "option_pricing"
    | "consensus_cite"
    | string;
  value_per_share?: number;
  conditional_on?: string;
  probability_caveat?: string;
};

export type OptionalityBlock = {
  value_per_share?: number;
  evidence?: OptionalityEvidence[];
};

/** Provenance class for a resolved citation (scenario_provenance.py). */
export type ProvenanceClass =
  | "self_reported"
  | "independent"
  | "market_derived"
  | "derived"
  | "unclassified";

/** One scenario citation, classified + (for SEC filings) source-linked. */
export type ResolvedCitation = {
  citation: string;
  provenance: ProvenanceClass;
  provenance_label: string;
  source_line: string;
  source_url?: string | null;
  /** Phase 2 — set when the citation resolved against the evidence ledger. */
  evidence_id?: string | null;
  source_tier?: string | null;
  trust_score?: number | null;
  /** Phase B — verifiable identifiers for independent/market evidence:
   *  the data provider, the as-of date the figure was pulled, and a
   *  last-resort provider landing URL when no item-level URL exists. */
  provider?: string | null;
  as_of?: string | null;
  provider_url?: string | null;
};

/** A concrete numeric datapoint carried by an Evidence Ledger v2 source. */
export type EvidenceDatapoint = {
  label: string;
  value: number | string | null;
  unit?: string | null;
  range?: (number | null)[] | null;
};

/**
 * Evidence Ledger v2 — one rich, citable source card (backend
 * `evidence_ledger.py`, surfaced as `data.evidence` / `data.evidence_buckets`).
 * Each entry resolves a `[^N]` citation to a verbatim excerpt OR a concrete
 * datapoint, with the source name, as-of date and a working deep link.
 */
export type EvidenceItem = {
  id: number;
  source_name: string;
  source_type?: string | null;
  provenance_class?: ProvenanceClass | null;
  provenance_label?: string | null;
  /** "independent" | "market" | "company" | "model". */
  bucket?: string | null;
  source_url?: string | null;
  as_of?: string | null;
  excerpt?: string | null;
  datapoint?: EvidenceDatapoint | null;
  trust_tier?: number | null;
};

/** Grouped buckets for the Sources rail (Independent / Market / Company / Model). */
export type EvidenceBucket = {
  key: string;
  title: string;
  blurb?: string;
  items: EvidenceItem[];
};
export type EvidenceBuckets = {
  buckets: EvidenceBucket[];
  total: number;
};

/** Per-scenario independence summary (scenario_provenance.py). */
export type ScenarioIndependence = {
  counts?: Record<string, number>;
  classified?: number;
  independent_blocks?: number;
  independence_ratio?: number;
  has_independent?: boolean;
};

/** Per-scenario valuation consistency (scenario_consistency.py, advisory). */
export type ScenarioNumericConsistency = {
  status?: "consistent" | "review" | "insufficient" | string;
  method_dispersion_pct?: number | null;
  consensus_divergence_pct?: number | null;
  flags?: string[];
};

/** Probability trail: evidence-based prior → analyst tilt (scenario_prior.py). */
export type ProbabilityTrail = {
  prior?: { bull: number; base: number; bear: number };
  final: { bull: number; base: number; bear: number };
  tilt?: { bull: number; base: number; bear: number };
  max_tilt_pct?: number;
  within_cap?: boolean;
  cap_pct?: number;
  tilt_evidence_present?: boolean;
  prior_rationale?: string;
  flags?: string[];
  status?: "consistent" | "review" | "no_prior" | string;
};

/** Stage 2 — per-scenario assumption bundle. */
export type ScenarioAssumptions = {
  catalyst?: string;
  growth_cagr?: number;
  margin_y5?: number;
  wacc_risk_premium_bps?: number;
  terminal_growth?: number;
  exit_multiple?: number;
  rationale?: string;
  evidence_citations?: string[];
  forward_pe?: ForwardPeBlock;
  peer_multiples?: PeerMultiplesBlock;
  optionality?: OptionalityBlock;
  /** Backend-resolved, classified + source-linked citations. */
  evidence_resolved?: ResolvedCitation[];
  /** Per-scenario independence ratio + class counts. */
  independence?: ScenarioIndependence;
  /** Advisory valuation-consistency signal (method dispersion / consensus drift). */
  numeric_consistency?: ScenarioNumericConsistency;
};

/** Stage 3 — per-method prices for one scenario. */
export type PerScenarioMethodPriceMap = {
  dcf?: number | null;
  forward_pe?: number | null;
  peer?: number | null;
  consensus_pt?: number | null;
  consensus?: number | null;
  [k: string]: number | null | undefined;
};

/** Umbrella block surfaced under `data.scenario_detail`. */
export type ScenarioDetail = {
  modeling_frame?: ModelingFrame | null;
  per_scenario_assumptions?: {
    bear?: ScenarioAssumptions;
    base?: ScenarioAssumptions;
    bull?: ScenarioAssumptions;
  } | null;
  per_scenario_method_prices?: {
    bear?: PerScenarioMethodPriceMap;
    base?: PerScenarioMethodPriceMap;
    bull?: PerScenarioMethodPriceMap;
  } | null;
  per_scenario_blended_prices?: {
    bear?: number | null;
    base?: number | null;
    bull?: number | null;
  } | null;
  /** Free-form strings from `reconcile_scenario_methods`. */
  reconciliation_insights?: string[] | null;
  /**
   * Phase L1 — business-specific tornado drivers from
   * `submit_narrative_sensitivity`. Each entry has a sell-side-style
   * name + signed dollar price impact. Distinct from the generic
   * input-shock TornadoChart (which reads `sensitivity_analysis`).
   * Sorted by |magnitude_dollar| descending.
   */
  narrative_sensitivity?: NarrativeSensitivityDriver[] | null;
};

export type NarrativeSensitivityDriver = {
  /** Business-specific name, e.g. "Datacenter rev growth FY27". */
  name: string;
  /** 1-2 sentence explanation of what changes if this driver moves. */
  mechanism: string;
  /** Signed $ price impact. Positive = upside; negative = downside. */
  magnitude_dollar: number;
  direction: "up" | "down";
  source: "optionality" | "risk_factor" | "opportunity" | "scenario_delta" | "macro";
  probability_band?: "low" | "medium" | "high" | null;
  /** Numeric likelihood (0-1) this driver plays out — drives the EV "your view"
   *  overlay. Backfilled from the band server-side when the LA omits it. */
  probability?: number | null;
  evidence?: string | null;
};

// ===========================================================================
// Interactive Valuation (Phase 1) — live blended-fair-value reweight.
// Mirrors `POST /engines/valuation/blend`. Pure arithmetic over the analyst's
// persisted per-method scenario prices (zero model runs).
// ===========================================================================

/** One method's contribution to a scenario blend (price × weight). */
export type BlendMethodRow = {
  method: string;
  price: number;
  weight: number;
  contribution: number;
};

export type BlendScenario = {
  methods: BlendMethodRow[];
  /** Raw live blend at the user's weights. */
  blended_price: number | null;
  /** Anchored to the analyst's persisted blend — what the UI shows. At
   *  unchanged weights this equals the analyst base exactly. */
  display_price: number | null;
};

export type BlendResult = {
  ok: boolean;
  symbol?: string;
  mode?: string;
  per_scenario?: Partial<Record<"bear" | "base" | "bull", BlendScenario>>;
  /** Probability-weighted raw live blend. */
  expected_price?: number | null;
  /** Probability-weighted anchored display prices — the headline readout. */
  display_expected_price?: number | null;
  risk_reward_ratio?: number | null;
  upside_pct?: number | null;
  downside_pct?: number | null;
  probability_weights?: { bull: number; base: number; bear: number } | null;
  /** Normalized weights actually applied (sum 1.0). */
  weights_used?: Record<string, number>;
  /** The analyst's own normalized weights (reset target). */
  analyst_weights?: Record<string, number>;
  anchor_ratio_by_scenario?: Partial<Record<string, number>>;
  /** Catalyst-layer EV delta added on top of the composed expected price.
   *  0 when no driver_overrides were supplied. */
  driver_ev_delta?: number | null;
  current_price?: number | null;
  note?: string | null;
  error?: string;
};

/**
 * Idea Lab — the result of the on-demand server Monte Carlo over the user's
 * EDITED assumptions (`POST /engines/valuation/monte-carlo`). Same body shape as
 * the blend route; returns a REAL distribution (not the client-side estimate the
 * pin shows while dragging). Pro-gated — a 403/404 is surfaced by `fetchJson`
 * throwing, caught by the caller; a soft backend failure returns ok:false +
 * reason/error. Optional fields → the caller falls back to its prior state.
 */
export type UserMonteCarloResult = {
  ok: boolean;
  distribution?: PriceDistribution;
  expected_price?: number | null;
  reason?: string;
  error?: string;
};

/**
 * Phase X — Monte Carlo price distribution. Emitted by the backend at
 * persist_verdict time and re-computed lazily on read for legacy rows.
 * null for ETFs / pre-Phase-7.5 / insufficient inputs (UI falls back to
 * the 3-bar ScenarioBars chart).
 */
export type PriceDistribution = {
  samples_count: number;
  p10: number;
  p25: number;
  p50: number;
  p75: number;
  p90: number;
  mean: number;
  /** Probability that the sampled price exceeds current. null when current
   *  price unknown at compute time. */
  prob_above_current: number | null;
  prob_return_above_10pct: number | null;
  prob_return_below_minus10pct: number | null;
  /** Smoothed density curve over price. x = bin centres ($), y = density. */
  kde: { x: number[]; y: number[] };
  /** Scenario blended-price anchors used as MC means. */
  scenario_anchors: { bull?: number; base?: number; bear?: number };
  /** Normalized categorical weights actually used in sampling. */
  scenario_weights: { bull?: number; base?: number; bear?: number };
  computed_at: string;
  source: "monte_carlo_v1";
};

// ---------------------------------------------------------------------------
// Phase 8 — New signal types (consensus dispersion, superinvestor, technicals)
// ---------------------------------------------------------------------------

export type ConsensusDispersion = {
  eps_dispersion?: number | null;
  dispersion_signal?: "high" | "moderate" | "low" | null;
  consensus_conviction?: "high" | "medium" | "low" | null;
  eps_est_high?: number | null;
  eps_est_low?: number | null;
  num_analysts?: number | null;
};

export type SuperinvestorSignal = {
  has_known_holders?: boolean;
  investor_count?: number | null;
  names?: string[];
  recent_change?: "added" | "sold" | "held" | "mixed" | null;
  added_count?: number | null;
  exited_count?: number | null;
  as_of?: string | null;
};

export type TechInterpretation = {
  id: string;
  tone: "good" | "warn" | "bad" | "info";
  label: string;
  detail: string;
};

export type AdvancedTechnicals = {
  macd_signal_str?: string | null;
  bb_pct_b?: number | null;
  bb_squeeze?: boolean | null;
  obv_trend?: string | null;
  obv_divergence?: boolean | null;
  volume_climax?: string | null;
  stoch_k?: number | null;
  stoch_d?: number | null;
  stoch_signal?: string | null;
  pivot?: number | null;
  pivot_s1?: number | null;
  pivot_r1?: number | null;
  interpretations?: TechInterpretation[];
};

export type SupplyChainParty = {
  name?: string | null;
  symbol?: string | null;
  concentration_pct?: number | null;
};

export type SupplyChain = {
  concentration_risk?: "HIGH" | "MEDIUM" | "LOW" | null;
  top3_customer_pct?: number | null;
  top_customer_name?: string | null;
  customer_count?: number | null;
  supplier_count?: number | null;
  single_source_count?: number | null;
  customers?: SupplyChainParty[]; // Pro only (slim payload omits these)
  suppliers?: SupplyChainParty[]; // Pro only
  as_of?: string | null;
};
