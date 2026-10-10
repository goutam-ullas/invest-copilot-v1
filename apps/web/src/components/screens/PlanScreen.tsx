"use client";

/**
 * The transition flow, as a screen inside the app shell.
 *
 * This used to be a standalone page with its own centred container, which is
 * why it read as a different product bolted on beside the real one. It now
 * lives where every other surface lives — same shell, same rail, same chat
 * panel alongside — so the Ask Dawo rail can be pointed at the stage you are
 * actually on, and so moving between a holding's research and the plan that
 * holding belongs to is one continuous thing.
 *
 * The stage rail stays. It is the one piece of navigation this flow adds, and
 * it is doing different work from the app rail: the app rail says which
 * surface you are on, the stage rail says how far through a single decision
 * you have got.
 */

import React from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import {
  createTransitionPlan,
  getConvictionCoverage,
  getIps,
  getPositionSeed,
  getSymbolFit,
  getTaxCostMap,
  getTransitionPath,
  getTransitionPlan,
  getTrueConcentration,
  listTransitionPlans,
  portfolioEnrichedHoldings,
  portfolioRiskAnalytics,
  portfolioXray,
  setTransitionTarget,
  setTransitionStage,
  type PositionSeed,
  type SymbolFit,
  type TaxCostMap,
  type TransitionPath,
  type TransitionPlan,
  type TrueConcentration,
} from "@/lib/client";
import type { ConvictionCoverage, EnrichedHolding, PortfolioRiskAnalyticsResponse, PortfolioXrayResponse } from "@/lib/types";
import { trackEvent } from "@/providers/PostHogProvider";
import { DecisionActionStepper, StageRail, STAGES, type StageKey } from "@/components/plan/StageRail";
import { LabStage } from "@/components/plan/LabStage";
import { PositionHeadline } from "@/components/plan/PositionHeadline";
import { CostToReduce } from "@/components/plan/CostToReduce";
import { PolicyStage } from "@/components/plan/PolicyStage";
import { PathStage, type RouteChoice } from "@/components/plan/PathStage";
import { TrackingStage } from "@/components/plan/TrackingStage";
import type { TaxCostSignal } from "@/components/plan/PlanAdaptiveGuide";
import { IntentionalSizeControl } from "@/components/plan/IntentionalSizeControl";
import { ClusterSizeControl } from "@/components/plan/ClusterSizeControl";
import { DecisionImpactPanel } from "@/components/plan/DecisionImpactPanel";
import { DecisionBrief } from "@/components/plan/DecisionBrief";
import { ReplacementChoicePanel } from "@/components/plan/ReplacementChoicePanel";
import { buildPlanDecisionImpact, type ReplacementMode } from "@/components/plan/PlanDecisionImpact";
import { Card, ErrorNote, money, pct } from "@/components/plan/shared";
import { SPACE, TYPE } from "@/components/ds/tokens";
import { useAuth } from "@/providers/AuthProvider";
import type { PlanAssistantContext } from "@/components/plan/assistantContext";
import {
  clearTaxCostMapFocus,
  hasTaxCostMapFocus,
  isTaxCostMapHash,
  TAX_COST_MAP_FOCUS_EVENT,
  TAX_COST_MAP_SELECTOR,
} from "@/lib/taxCostFocus";
import {
  clearPlanDecisionIntent,
  getPlanDecisionIntent,
  PLAN_DECISION_INTENT_EVENT,
  type DecisionPathIntent,
} from "@/lib/planDecisionIntent";
import { buildWorkspaceOrganization, type WorkspaceDecisionCandidate } from "@/lib/workspaceOrganizer";
import { applyDecisionPreferences, useWorkspacePreferences } from "@/lib/useWorkspacePreferences";
import { rememberDemoDecisionContext } from "@/lib/demoHandoff";
import { percentagePointsToFraction } from "@/lib/weightUnits";
import type { ResearchContext } from "@/lib/researchContext";
import { DecisionRecordsSurface } from "@/components/screens/OpportunitiesScreen";
import { ReviewWorkspace } from "@/components/review/ReviewWorkspace";
import type { ReviewAssistantContext } from "@/lib/reviewAssistantContext";
import {
  clearDecisionWorkspace,
  readDecisionWorkspace,
  rememberDecisionWorkspace,
} from "@/lib/decisionWorkspace";

function intentNeedsTaxMap(intent: DecisionPathIntent | null): boolean {
  return !!intent && intent.action === "trim" && intent.held;
}

const ROUTE_INPUT_RATIONALE = "Target selected for route pricing.";

function isDecisionMonitorHash(): boolean {
  if (typeof window === "undefined") return false;
  const hash = window.location.hash.replace(/^#/, "").toLowerCase();
  return hash === "watch" || hash === "decisions/monitor" || hash === "strategy/monitor";
}

function isReviewPrepHash(): boolean {
  if (typeof window === "undefined") return false;
  return window.location.hash.replace(/^#/, "").toLowerCase() === "review";
}

function currentWeightForMap(intent: DecisionPathIntent): number {
  const weight = intent.currentWeight;
  return typeof weight === "number" && Number.isFinite(weight) && weight > 0 ? Math.max(weight, 0.01) : 0.01;
}

function concentrationFromIntent(intent: DecisionPathIntent): TrueConcentration {
  return {
    ok: true,
    symbol: intent.symbol,
    broker_weight: currentWeightForMap(intent),
    combined_weight: currentWeightForMap(intent),
    notable: true,
    headline: `${intent.symbol} opened from the read's ${intent.action} path.`,
    basis: "Opened from a symbol read decision path; the tax-cost map recomputes the current holding and lots on the backend.",
  };
}

function fmtDriverLevel(value: number | null, unit: string | null): string {
  if (value == null || !Number.isFinite(value)) return "—";
  if (unit === "ratio") return `${(value * 100).toFixed(1)}%`;
  if (unit === "pct") return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(0)}%`;
  return String(value);
}

function actionTitle(action: DecisionPathIntent["action"]): string {
  if (action === "trim") return "Trim path";
  if (action === "add") return "Add path";
  if (action === "watch") return "Watch trigger";
  return "Hold path";
}

function actionCopy(intent: DecisionPathIntent): string {
  if (intent.action === "trim" && intent.held) {
    return "This starts with the lot-level tax-cost map for the ticker you were reading, so position size and taxes are considered before a target is written.";
  }
  if (intent.action === "trim") {
    return "Because this ticker is not currently held here, there are no tax lots to map; use this as a no-buy/watch path unless you add the position first.";
  }
  if (intent.action === "add") {
    return "This checks whether adding more exposure still fits the portfolio before any trade is considered.";
  }
  if (intent.action === "watch") {
    return "This keeps the driver bar as the trigger to revisit, so the next print can bring the name back into the workflow.";
  }
  return "This records a no-trade path: the useful work is keeping the driver bar and next check attached to the position.";
}

function holdingWeightForFocus(holding: EnrichedHolding | undefined, holdings: EnrichedHolding[] | null): number | null {
  if (!holding) return null;
  const stated = percentagePointsToFraction(holding.current_weight);
  if (stated != null) return stated;
  const total = holdings?.reduce((sum, item) => sum + Number(item.mkt_value ?? 0), 0) ?? 0;
  return total > 0 && holding.mkt_value != null ? Number(holding.mkt_value) / total : null;
}

function currentMixFromHoldings(holdings: EnrichedHolding[] | null): Record<string, number> | null {
  if (!holdings?.length) return null;
  const valued = holdings.filter((holding) => Number(holding.mkt_value ?? 0) > 0);
  const totalValue = valued.reduce((sum, holding) => sum + Number(holding.mkt_value ?? 0), 0);
  const weights: Record<string, number> = {};
  for (const holding of holdings) {
    const stated = percentagePointsToFraction(holding.current_weight);
    const weight = totalValue > 0 ? Number(holding.mkt_value ?? 0) / totalValue : stated;
    if (weight == null || weight <= 0) continue;
    const assetClass = String(holding.asset_class ?? "Equities").toLowerCase();
    const key = assetClass.includes("cash")
      ? "cash"
      : assetClass.includes("fixed") || assetClass.includes("bond")
        ? "nominal_bonds"
        : assetClass.includes("alternative") || assetClass.includes("commodity")
          ? "commodities"
          : "global_equity";
    weights[key] = (weights[key] ?? 0) + weight;
  }
  const total = Object.values(weights).reduce((sum, weight) => sum + weight, 0);
  if (total <= 0) return null;
  return Object.fromEntries(Object.entries(weights).map(([key, weight]) => [key, weight / total]));
}

function proportionalClusterTargets(
  candidate: WorkspaceDecisionCandidate,
  holdings: EnrichedHolding[] | null,
  targetWeight: number,
): Record<string, number> | null {
  if (candidate.targetKind !== "cluster" || !holdings?.length) return null;
  const weights = candidate.symbols
    .map((symbol) => {
      const holding = holdings.find((item) => item.symbol?.toUpperCase() === symbol.toUpperCase());
      return [symbol.toUpperCase(), holdingWeightForFocus(holding, holdings)] as const;
    })
    .filter((entry): entry is readonly [string, number] => entry[1] != null && entry[1] > 0);
  const current = weights.reduce((sum, [, weight]) => sum + weight, 0);
  if (current <= 0 || targetWeight > current + 0.0005) return null;
  const ratio = targetWeight / current;
  return Object.fromEntries(weights.map(([symbol, weight]) => [symbol, Math.max(0, weight * ratio)]));
}

function concentrationFromDecisionCandidate(
  candidate: WorkspaceDecisionCandidate | null,
  fallback: TrueConcentration | null,
  holdings: EnrichedHolding[] | null,
): TrueConcentration | null {
  if (candidate && candidate.type !== "single_name") return null;
  if (!candidate) return fallback;
  if (!candidate.symbol) return null;
  const symbol = candidate.symbol.toUpperCase();
  const holding = holdings?.find((item) => item.symbol?.toUpperCase() === symbol);
  const weight = holdingWeightForFocus(holding, holdings) ?? percentagePointsToFraction(candidate.weightPct);
  if (!weight || weight <= 0) {
    return fallback?.symbol?.toUpperCase() === symbol ? fallback : null;
  }
  return {
    ok: true,
    symbol,
    broker_weight: weight,
    combined_weight: weight,
    notable: weight >= 0.005,
    headline: `${symbol} selected from Dawo's decision queue.`,
    basis: "Selected from the ranked Plan decision queue; route pricing uses the selected holding where tax lots are available.",
  };
}

function DecisionIntentPanel({
  intent,
  onSetLimit,
  onAskDawo,
  onTaxMapLoaded,
}: {
  intent: DecisionPathIntent;
  onSetLimit?: (weight: number) => void;
  onAskDawo?: (prompt: string) => void;
  onTaxMapLoaded?: (map: TaxCostMap) => void;
}) {
  const priceNeedsOutsideRange = intent.priceNeedsStatus === "outside_model_range"
    || (intent.priceNeeds != null && Math.abs(intent.priceNeeds) > 1);
  return (
    <div style={{ display: "grid", gap: 14, marginBottom: 22 }}>
      <Card>
        <div style={{ display: "grid", gap: 12 }}>
          <div style={{ display: "flex", gap: 12, alignItems: "baseline", flexWrap: "wrap" }}>
            <div style={{ fontSize: "0.7rem", letterSpacing: "0.07em", textTransform: "uppercase", color: "var(--text-2)", fontWeight: 750 }}>
              From the {intent.symbol} read
            </div>
            <div style={{ fontSize: "0.82rem", color: "var(--accent-text)", fontWeight: 700 }}>
              {actionTitle(intent.action)}
            </div>
          </div>
          <div style={{ display: "grid", gap: 4 }}>
            <h2 style={{ margin: 0, color: "var(--text)", fontSize: "1.12rem", lineHeight: 1.3 }}>
              {intent.action === "trim" && intent.held
                ? `Tax-aware path for ${intent.symbol}`
                : `${actionTitle(intent.action)} for ${intent.symbol}`}
            </h2>
            <p style={{ margin: 0, color: "var(--text-2)", fontSize: "0.9rem", lineHeight: 1.55, maxWidth: "72ch" }}>
              {actionCopy(intent)}
            </p>
          </div>
          <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
            <IntentStat label="Current weight" value={intent.currentWeight != null ? pct(intent.currentWeight, 1) : "—"} />
            <IntentStat label="Driver" value={intent.driverLabel || "—"} />
            <IntentStat
              label={priceNeedsOutsideRange ? "Model result" : "Price needs"}
              value={priceNeedsOutsideRange ? "Outside useful range" : fmtDriverLevel(intent.priceNeeds, intent.unit)}
              tone={priceNeedsOutsideRange ? "warn" : "accent"}
            />
            <IntentStat label="Trend" value={fmtDriverLevel(intent.trend, intent.unit)} />
            <IntentStat label="Last print" value={fmtDriverLevel(intent.lastPrint, intent.unit)} />
          </div>
          {Object.keys(intent.userValues || {}).length > 0 && (
            <div style={{ fontSize: "0.78rem", color: "var(--text-2)", lineHeight: 1.45 }}>
              Your edited assumptions were carried with this path.
            </div>
          )}
        </div>
      </Card>

      {intent.action === "trim" && intent.held && (
        <CostToReduce concentration={concentrationFromIntent(intent)} onSetLimit={onSetLimit} onMapLoaded={onTaxMapLoaded} />
      )}

      {intent.action === "add" && (
        <AddFitPanel intent={intent} />
      )}

      {(intent.action === "hold" || intent.action === "watch" || (intent.action === "trim" && !intent.held)) && (
        <Card>
          <div style={{ display: "grid", gap: 10 }}>
            <div style={{ fontSize: "0.92rem", color: "var(--text)", fontWeight: 700 }}>
              {intent.action === "watch" ? "Trigger to keep in view" : intent.action === "hold" ? "No-trade path" : "No tax lots to map"}
            </div>
            <div style={{ fontSize: "0.86rem", color: "var(--text-2)", lineHeight: 1.55 }}>
              {intent.driverLabel
                ? priceNeedsOutsideRange
                  ? `${intent.driverLabel} cannot be isolated into a defensible requirement at today's price. Use the full company read and your own evidence before recording a trigger.`
                  : `${intent.driverLabel} is the driver to revisit: price needs ${fmtDriverLevel(intent.priceNeeds, intent.unit)} versus trend ${fmtDriverLevel(intent.trend, intent.unit)}.`
                : "The read context is attached here; use the stages below to decide what you intend to do and what should bring the decision back."}
            </div>
            {onAskDawo && (
              <button
                type="button"
                onClick={() => onAskDawo(`Turn the ${intent.symbol} ${intent.action} path into a portfolio-aware next step. Use the driver context from the read.`)}
                style={inlineAction}
              >
                Ask Dawo to draft the next step →
              </button>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

function AddFitPanel({ intent }: { intent: DecisionPathIntent }) {
  const [fit, setFit] = React.useState<SymbolFit | null>(null);
  const [busy, setBusy] = React.useState(true);

  React.useEffect(() => {
    let alive = true;
    setBusy(true);
    setFit(null);
    getSymbolFit(intent.symbol)
      .then((res) => { if (alive) setFit(res); })
      .catch(() => { if (alive) setFit(null); })
      .finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [intent.symbol]);

  return (
    <Card>
      <div style={{ display: "grid", gap: 10 }}>
        <div style={{ fontSize: "0.92rem", color: "var(--text)", fontWeight: 700 }}>
          Portfolio fit before adding
        </div>
        {busy ? (
          <div style={{ color: "var(--text-2)", fontSize: "0.86rem" }}>Checking current exposure and portfolio fit…</div>
        ) : fit?.ok ? (
          <>
            <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
              <IntentStat label="Already owned" value={pct(fit.already_owned?.total, 1)} />
              <IntentStat label="Direct" value={pct(fit.already_owned?.directly, 1)} />
              <IntentStat label="Through funds" value={fit.already_owned?.through_funds != null ? pct(fit.already_owned.through_funds, 1) : "unknown"} />
              <IntentStat label="Decision rules" value={fit.policy?.has_policy ? "on file" : "not set"} tone={fit.policy?.has_policy ? undefined : "warn"} />
            </div>
            {fit.if_you_added && (
              <div style={{ fontSize: "0.86rem", color: "var(--text-2)", lineHeight: 1.55 }}>
                A standard add of {money(fit.if_you_added.added)} would take owned exposure to {pct(fit.if_you_added.owned_weight, 1)}.
              </div>
            )}
            {fit.band_breach?.outside_band && (
              <div style={{ fontSize: "0.84rem", color: "var(--tone-warn)", lineHeight: 1.5 }}>
                This would sit outside your recorded range for {fit.band_breach.asset_class}.
              </div>
            )}
          </>
        ) : (
          <div style={{ color: "var(--text-2)", fontSize: "0.86rem", lineHeight: 1.55 }}>
            Dawo could not read portfolio fit for this ticker yet. The read still carries the driver context above; connect holdings or refresh portfolio data to price add-impact.
          </div>
        )}
      </div>
    </Card>
  );
}

function IntentStat({ label, value, tone }: { label: string; value: string; tone?: "accent" | "warn" }) {
  return (
    <div style={{ display: "grid", gap: 2, minWidth: 92 }}>
      <div style={{ fontSize: "0.66rem", letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--text-2)", fontWeight: 700 }}>
        {label}
      </div>
      <div
        style={{
          fontSize: "0.92rem",
          color: tone === "accent" ? "var(--accent-text)" : tone === "warn" ? "var(--tone-warn)" : "var(--text)",
          fontWeight: 720,
          fontVariantNumeric: "tabular-nums",
        }}
      >
        {value}
      </div>
    </div>
  );
}

const inlineAction: React.CSSProperties = {
  appearance: "none",
  background: "transparent",
  border: "none",
  color: "var(--accent-text)",
  padding: 0,
  font: "inherit",
  fontSize: "0.84rem",
  fontWeight: 700,
  cursor: "pointer",
  justifySelf: "start",
};

export function PlanScreen({
  onOpenResearch,
  onUploadCSV,
  onConnectBroker,
  onAskDawo,
  onAssistantContextChange,
  onReviewAssistantContextChange,
}: {
  onOpenResearch?: (symbol: string, context?: ResearchContext) => void;
  onUploadCSV?: () => void;
  onConnectBroker?: () => void;
  onAskDawo?: (prompt: string) => void;
  onAssistantContextChange?: (context: PlanAssistantContext) => void;
  onReviewAssistantContextChange?: (context: ReviewAssistantContext | null) => void;
}) {
  const { isDemoSession, displayCurrency, locale } = useAuth();
  const {
    preferences,
    selectDecisionCandidate,
    showAllDecisionCandidates,
  } = useWorkspacePreferences();
  const initialDecisionIntent = React.useMemo(() => getPlanDecisionIntent(), []);
  const initialDecisionWorkspace = React.useMemo(() => readDecisionWorkspace(), []);
  const [plan, setPlan] = React.useState<TransitionPlan | null>(null);
  const [stage, setStage] = React.useState<StageKey>(initialDecisionWorkspace?.stage ?? "lab");
  const [monitorActive, setMonitorActive] = React.useState(isDecisionMonitorHash);
  const [reviewPrepActive, setReviewPrepActive] = React.useState(() => isReviewPrepHash());
  // The point a user said "start from this" on, carried into Build so the
  // sliders open where they were looking rather than at a default.
  const [seedPoint, setSeedPoint] = React.useState<string | null>(null);
  // A mix built by hand, carried into Target so it can be committed as one.
  const [pendingMix, setPendingMix] = React.useState<{ weights: Record<string, number>; label?: string } | null>(null);
  const [error, setError] = React.useState<any>(null);
  const [loading, setLoading] = React.useState(true);
  const [decisionIntent, setDecisionIntent] = React.useState<DecisionPathIntent | null>(initialDecisionIntent);
  const [focusTaxCostMap, setFocusTaxCostMap] = React.useState(() => hasTaxCostMapFocus() || isTaxCostMapHash() || intentNeedsTaxMap(initialDecisionIntent));
  const [taxMapUsefulReady, setTaxMapUsefulReady] = React.useState(false);
  const [resettingSamplePlan, setResettingSamplePlan] = React.useState(false);
  const [policyRefresh, setPolicyRefresh] = React.useState(0);
  const [concentrationContext, setConcentrationContext] = React.useState<TrueConcentration | null>(null);
  const [taxCostSignal, setTaxCostSignal] = React.useState<TaxCostSignal | null>(null);
  const [taxCostMap, setTaxCostMap] = React.useState<TaxCostMap | null>(null);
  const [routeContext, setRouteContext] = React.useState<TransitionPath | null>(null);
  const [selectedRouteChoice, setSelectedRouteChoice] = React.useState<RouteChoice | null>(null);
  const [decisionRecordSignal, setDecisionRecordSignal] = React.useState({ hasRecord: false, authoredRevisitCount: 0 });
  const [draftTargetWeight, setDraftTargetWeight] = React.useState<number | null>(initialDecisionWorkspace?.targetWeight ?? null);
  const [replacementMode, setReplacementMode] = React.useState<ReplacementMode>(
    initialDecisionWorkspace?.replacementMode === "diversify" ||
    initialDecisionWorkspace?.replacementMode === "keep_growth" ||
    initialDecisionWorkspace?.replacementMode === "cash" ||
    initialDecisionWorkspace?.replacementMode === "custom_mix"
      ? initialDecisionWorkspace.replacementMode
      : "de_risk",
  );
  const [activeDecisionCandidateId, setActiveDecisionCandidateId] = React.useState<string | null>(initialDecisionWorkspace?.candidateId ?? null);
  const [positionSeed, setPositionSeed] = React.useState<PositionSeed | null>(null);
  const [portfolioXrayContext, setPortfolioXrayContext] = React.useState<PortfolioXrayResponse | null>(null);
  const [riskContext, setRiskContext] = React.useState<PortfolioRiskAnalyticsResponse | null>(null);
  const [enrichedHoldings, setEnrichedHoldings] = React.useState<EnrichedHolding[] | null>(null);
  const [convictionCoverage, setConvictionCoverage] = React.useState<ConvictionCoverage | null>(null);
  const [insightsLoading, setInsightsLoading] = React.useState(false);
  const [insightsReady, setInsightsReady] = React.useState(false);
  const [pricingDraftTarget, setPricingDraftTarget] = React.useState(false);
  const [draftActionError, setDraftActionError] = React.useState<any>(null);
  const rootRef = React.useRef<HTMLDivElement | null>(null);
  const exposureWorkRef = React.useRef<HTMLDivElement | null>(null);
  const targetBuilderRef = React.useRef<HTMLDivElement | null>(null);
  const decisionStartedAtRef = React.useRef(Date.now());
  const trackedDecisionIdRef = React.useRef<string | null>(null);
  const trackedInsightIdRef = React.useRef<string | null>(null);

  React.useEffect(() => {
    const syncMode = () => {
      const monitor = isDecisionMonitorHash();
      const prepare = isReviewPrepHash();
      setMonitorActive(monitor);
      setReviewPrepActive(prepare);
    };
    window.addEventListener("hashchange", syncMode);
    return () => window.removeEventListener("hashchange", syncMode);
  }, []);

  const queueWorkspace = React.useMemo(() => buildWorkspaceOrganization({
    holdings: enrichedHoldings,
    currency: displayCurrency,
    locale,
    xray: portfolioXrayContext,
    risk: riskContext,
    concentration: concentrationContext,
    coverage: convictionCoverage,
  }), [
    concentrationContext,
    convictionCoverage,
    displayCurrency,
    enrichedHoldings,
    locale,
    portfolioXrayContext,
    riskContext,
  ]);
  const rawDecisionCandidates = queueWorkspace.decisions.candidates;
  const decisionCandidates = React.useMemo(
    () => applyDecisionPreferences(rawDecisionCandidates, preferences),
    [preferences, rawDecisionCandidates],
  );
  const hiddenDecisionCandidateCount = React.useMemo(() => {
    const availableIds = new Set(rawDecisionCandidates.map((candidate) => candidate.id));
    return preferences.hiddenDecisionCandidateIds.filter((id) => availableIds.has(id)).length;
  }, [preferences.hiddenDecisionCandidateIds, rawDecisionCandidates]);
  const selectedDecisionCandidateId = activeDecisionCandidateId ?? preferences.activeDecisionCandidateId;
  const activeDecisionCandidate = React.useMemo(
    () => {
      const selected = decisionCandidates.find((candidate) => candidate.id === selectedDecisionCandidateId) ?? null;
      if (selected) return selected;
      if (selectedDecisionCandidateId && !insightsReady) return null;
      return decisionCandidates[0] ?? null;
    },
    [decisionCandidates, insightsReady, selectedDecisionCandidateId],
  );
  const awaitingSelectedDecision = Boolean(selectedDecisionCandidateId && !activeDecisionCandidate && !insightsReady);
  const isClusterScopeDecision = activeDecisionCandidate?.targetKind === "cluster";
  const isPortfolioScopeDecision = activeDecisionCandidate?.type === "theme_cluster" ||
    activeDecisionCandidate?.type === "risk_driver" ||
    activeDecisionCandidate?.type === "whole_mix";
  const portfolioScopeWeight = isPortfolioScopeDecision
    ? percentagePointsToFraction(activeDecisionCandidate?.weightPct)
    : null;
  const focusConcentration = React.useMemo(
    () => awaitingSelectedDecision
      ? null
      : concentrationFromDecisionCandidate(activeDecisionCandidate, concentrationContext, enrichedHoldings),
    [activeDecisionCandidate, awaitingSelectedDecision, concentrationContext, enrichedHoldings],
  );

  React.useEffect(() => {
    if (!activeDecisionCandidate || trackedDecisionIdRef.current === activeDecisionCandidate.id) return;
    trackedDecisionIdRef.current = activeDecisionCandidate.id;
    trackedInsightIdRef.current = null;
    decisionStartedAtRef.current = Date.now();
    trackEvent("decision_started", {
      candidate_id: activeDecisionCandidate.id,
      scope: activeDecisionCandidate.type,
      symbol: isPortfolioScopeDecision
        ? null
        : activeDecisionCandidate.symbol ?? activeDecisionCandidate.symbols[0] ?? null,
      source: "decision_switcher",
    });
  }, [activeDecisionCandidate, isPortfolioScopeDecision]);

  React.useEffect(() => {
    if (!isDemoSession || !activeDecisionCandidate) return;
    const delta = draftTargetWeight != null && focusConcentration?.combined_weight != null
      ? draftTargetWeight - focusConcentration.combined_weight
      : null;
    rememberDemoDecisionContext({
      candidateId: activeDecisionCandidate.id,
      symbol: isPortfolioScopeDecision ? null : activeDecisionCandidate.symbol ?? activeDecisionCandidate.symbols[0] ?? null,
      question: decisionContextCopy(activeDecisionCandidate).question,
      action: isPortfolioScopeDecision
        ? "reshape"
        : delta == null
          ? null
          : delta > 0.0005
            ? "increase"
            : delta < -0.0005
              ? "reduce"
              : "hold",
      currentWeight: portfolioScopeWeight ?? focusConcentration?.combined_weight ?? focusConcentration?.broker_weight ?? null,
      targetWeight: draftTargetWeight,
    });
  }, [activeDecisionCandidate, draftTargetWeight, focusConcentration?.broker_weight, focusConcentration?.combined_weight, isDemoSession, isPortfolioScopeDecision, portfolioScopeWeight]);

  React.useEffect(() => {
    let cancelled = false;
    getTrueConcentration()
      .then((res) => {
        if (!cancelled && res?.ok) setConcentrationContext(res);
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [plan?.id]);

  React.useEffect(() => {
    if (!plan?.id) return;
    let cancelled = false;
    setInsightsReady(false);
    setInsightsLoading(true);
    Promise.allSettled([
      getPositionSeed(plan.account_id),
      // The decision queue is portfolio-wide, just like the Portfolio tab.
      // A saved transition plan can belong to one account (the demo also has
      // an empty Primary placeholder); using that account to rebuild the queue
      // made a portfolio cluster disappear during the handoff to Decisions.
      portfolioXray().catch(() => null),
      portfolioRiskAnalytics().catch(() => null),
      portfolioEnrichedHoldings().catch(() => null),
      getConvictionCoverage().catch(() => null),
    ])
      .then((results) => {
        if (cancelled) return;
        const [seed, xray, risk, enriched, coverage] = results;
        if (seed.status === "fulfilled" && seed.value?.ok) setPositionSeed(seed.value);
        if (xray.status === "fulfilled" && xray.value) setPortfolioXrayContext(xray.value);
        if (risk.status === "fulfilled" && risk.value) setRiskContext(risk.value);
        if (enriched.status === "fulfilled" && enriched.value?.ok) setEnrichedHoldings(enriched.value.holdings ?? []);
        if (coverage.status === "fulfilled" && coverage.value?.ok) setConvictionCoverage(coverage.value);
      })
      .finally(() => {
        if (!cancelled) {
          setInsightsLoading(false);
          setInsightsReady(true);
        }
      });
    return () => { cancelled = true; };
  }, [plan?.account_id, plan?.id]);

  React.useEffect(() => {
    const symbol = focusConcentration?.symbol;
    const weight = focusConcentration?.broker_weight ?? focusConcentration?.combined_weight ?? 0;
    if (!symbol || !focusConcentration?.notable || weight <= 0.005) {
      setTaxCostMap(null);
      setTaxCostSignal(null);
      return;
    }
    let cancelled = false;
    getTaxCostMap({ symbol })
      .then((map) => {
        if (cancelled) return;
        setTaxCostMap(map);
        const q = map.data_quality;
        setTaxCostSignal({
          status: q?.status ?? null,
          lotCoverage: q?.lot_coverage ?? null,
          unmappedValue: q?.unmapped_value ?? null,
          currency: map.currency,
        });
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [focusConcentration?.broker_weight, focusConcentration?.combined_weight, focusConcentration?.notable, focusConcentration?.symbol]);

  React.useEffect(() => {
    if (!plan?.id || !plan.target?.weights) {
      setRouteContext(null);
      return;
    }
    let cancelled = false;
    getTransitionPath(plan.id, "1,2,3")
      .then((res) => {
        if (!cancelled) setRouteContext(res);
      })
      .catch(() => {
      if (!cancelled) setRouteContext(null);
      });
    return () => { cancelled = true; };
  }, [plan?.id, plan?.target?.authored_at, policyRefresh]);

  React.useEffect(() => {
    if (!plan?.id) {
      setDecisionRecordSignal({ hasRecord: false, authoredRevisitCount: 0 });
      return;
    }
    let cancelled = false;
    getIps(plan.id, { decisionKey: activeDecisionCandidate?.id ?? null })
      .then((res) => {
        if (cancelled) return;
        const current = res?.current;
        const revisit = Array.isArray(current?.revisit) ? current.revisit.filter(Boolean) : [];
        const hasRecord = Boolean(
          current &&
          revisit.length > 0 &&
          current.rationale?.trim() !== ROUTE_INPUT_RATIONALE
        );
        setDecisionRecordSignal({ hasRecord, authoredRevisitCount: revisit.length });
        const acceptedRoute = current?.evidence?.accepted_route;
        const savedCandidateId = current?.evidence?.decision_scope?.candidate_id;
        const sameDecision = !activeDecisionCandidate?.id || !savedCandidateId || savedCandidateId === activeDecisionCandidate.id;
        if (
          sameDecision &&
          acceptedRoute &&
          typeof acceptedRoute === "object" &&
          (acceptedRoute.kind === "sale" || acceptedRoute.kind === "contribution" || acceptedRoute.kind === "hold") &&
          typeof acceptedRoute.id === "string" &&
          typeof acceptedRoute.label === "string"
        ) {
          setSelectedRouteChoice(acceptedRoute as RouteChoice);
        }
      })
      .catch(() => {
        if (!cancelled) setDecisionRecordSignal({ hasRecord: false, authoredRevisitCount: 0 });
      });
    return () => { cancelled = true; };
  }, [activeDecisionCandidate?.id, plan?.id, policyRefresh]);

  const handleTaxMapLoaded = React.useCallback((map: TaxCostMap) => {
    setTaxCostMap(map);
    const q = map.data_quality;
    setTaxCostSignal({
      status: q?.status ?? null,
      lotCoverage: q?.lot_coverage ?? null,
      unmappedValue: q?.unmapped_value ?? null,
      currency: map.currency,
    });
  }, []);

  const handlePathLoaded = React.useCallback((path: TransitionPath) => {
    setRouteContext(path);
    setSelectedRouteChoice((choice) => (
      choice && path.routes.some((route) => route.years === choice.years) ? choice : null
    ));
  }, []);

  React.useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const storedIntent = getPlanDecisionIntent();
        if (storedIntent) {
          setDecisionIntent(storedIntent);
          clearPlanDecisionIntent();
        }
        const shouldFocusTaxCostMap = hasTaxCostMapFocus() || isTaxCostMapHash() || intentNeedsTaxMap(storedIntent ?? initialDecisionIntent);
        const existing = await listTransitionPlans();
        const first = existing.plans[0];
        const loaded = first
          ? await getTransitionPlan(first.id)
          : await createTransitionPlan({ base_currency: displayCurrency });
        if (cancelled) return;
        setPlan(loaded.plan);
        const resumedStage = storedIntent
          ? "lab"
          : initialDecisionWorkspace?.stage ?? loaded.plan.stage as StageKey;
        setStage(shouldFocusTaxCostMap ? "lab" : resumedStage);
        setFocusTaxCostMap(shouldFocusTaxCostMap);
        if (shouldFocusTaxCostMap) setTaxMapUsefulReady(false);
      } catch (err) {
        if (!cancelled) setError(err);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [displayCurrency, initialDecisionIntent, initialDecisionWorkspace?.stage]);

  React.useEffect(() => {
    const onFocusTaxCostMap = () => {
      setStage("lab");
      setFocusTaxCostMap(true);
      setTaxMapUsefulReady(false);
    };
    const onDecisionIntent = () => {
      const next = getPlanDecisionIntent();
      if (!next) return;
      setDecisionIntent(next);
      clearPlanDecisionIntent();
      setStage("lab");
      setFocusTaxCostMap(intentNeedsTaxMap(next));
      setTaxMapUsefulReady(!intentNeedsTaxMap(next));
    };
    window.addEventListener(TAX_COST_MAP_FOCUS_EVENT, onFocusTaxCostMap);
    window.addEventListener(PLAN_DECISION_INTENT_EVENT, onDecisionIntent);
    return () => {
      window.removeEventListener(TAX_COST_MAP_FOCUS_EVENT, onFocusTaxCostMap);
      window.removeEventListener(PLAN_DECISION_INTENT_EVENT, onDecisionIntent);
    };
  }, []);

  React.useEffect(() => {
    if (!focusTaxCostMap || loading || stage !== "lab") return;
    let cancelled = false;
    let attempts = 0;
    let timeout: number | null = null;

    const tryFocus = () => {
      if (cancelled) return;
      const root = rootRef.current;
      const rootVisible = Boolean(root && root.getClientRects().length > 0 && window.getComputedStyle(root).display !== "none");
      const target = rootVisible ? root!.querySelector<HTMLElement>(TAX_COST_MAP_SELECTOR) : null;
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "start" });
        window.setTimeout(() => {
          if (!cancelled) target.scrollIntoView({ behavior: "smooth", block: "start" });
        }, 180);
        try {
          target.focus({ preventScroll: true });
        } catch {
          /* focus is only an accessibility affordance */
        }
        clearTaxCostMapFocus();
        setFocusTaxCostMap(false);
        return;
      }
      attempts += 1;
      if (attempts < 120) {
        timeout = window.setTimeout(tryFocus, 100);
      } else {
        setFocusTaxCostMap(false);
      }
    };

    timeout = window.setTimeout(tryFocus, 80);
    return () => {
      cancelled = true;
      if (timeout != null) window.clearTimeout(timeout);
    };
  }, [focusTaxCostMap, loading, stage]);

  const goTo = React.useCallback(
    async (next: StageKey) => {
      setStage(next);
      if (!plan) return;
      const current = STAGES.findIndex((s) => s.key === plan.stage);
      const target = STAGES.findIndex((s) => s.key === next);
      // Only forward progress is recorded: revisiting the evidence after
      // choosing a target must not un-choose it.
      if (target > current) {
        try {
          setPlan((await setTransitionStage(plan.id, next)).plan);
        } catch {
          /* the stage is a bookmark, not a gate — a failed write is not fatal */
        }
      }
    },
    [plan]
  );

  const jumpToTargetBuilder = React.useCallback(() => {
    if (stage !== "target") void goTo("target");
  }, [goTo, stage]);

  const jumpToTargetStage = React.useCallback(() => {
    if (stage !== "target") void goTo("target");
  }, [goTo, stage]);

  const jumpToRouteStage = React.useCallback(() => {
    if (stage !== "path") void goTo("path");
  }, [goTo, stage]);

  const handleIntentSetLimit = (weight: number) => {
    try { sessionStorage.setItem("dawo_pending_name_limit", String(Math.round(weight * 100))); } catch { /* ignore */ }
    setStage("target");
  };

  const hasTarget = Boolean(plan?.target?.weights || pendingMix?.weights);
  const selectDecisionStage = React.useCallback((next: StageKey) => {
    setReviewPrepActive(false);
    setMonitorActive(false);
    if (isDecisionMonitorHash()) history.replaceState(null, "", "#strategy");
    if (isReviewPrepHash()) history.replaceState(null, "", "#strategy");
    void goTo(next);
  }, [goTo]);
  const openReviewPrep = React.useCallback(() => {
    setReviewPrepActive(true);
    setMonitorActive(false);
    if (typeof window !== "undefined" && window.location.hash !== "#review") {
      history.replaceState(null, "", "#review");
    }
    trackEvent("wealth_review_opened", { source: "review_navigation" });
  }, []);
  const openDecisionMonitor = React.useCallback(() => {
    setReviewPrepActive(false);
    setMonitorActive(true);
    if (typeof window !== "undefined" && window.location.hash !== "#decisions/monitor") {
      history.replaceState(null, "", "#decisions/monitor");
    }
    trackEvent("decision_monitor_opened", { source: "decision_navigation" });
  }, []);
  const activeDecisionHasTarget = isClusterScopeDecision
    ? draftTargetWeight != null
    : isPortfolioScopeDecision
      ? Boolean(pendingMix?.weights || plan?.target?.weights)
      : activeDecisionCandidate
        ? draftTargetWeight != null || hasTarget
        : hasTarget;

  React.useEffect(() => {
    if (!plan || activeDecisionHasTarget || (stage !== "path" && stage !== "tracking")) return;
    setStage("lab");
  }, [activeDecisionHasTarget, plan, stage]);
  const taxMapFirstMode = stage === "lab" && !decisionIntent && (focusTaxCostMap || isTaxCostMapHash());

  const resetSamplePlan = React.useCallback(async () => {
    if (!isDemoSession) return;
    setResettingSamplePlan(true);
    setError(null);
    try {
      const fresh = await createTransitionPlan({
        account_id: plan?.account_id ?? undefined,
        residence: plan?.residence ?? undefined,
        base_currency: plan?.base_currency ?? displayCurrency,
        name: "Sample strategy",
      });
      setPlan(fresh.plan);
      setStage("lab");
      setPendingMix(null);
      setDecisionIntent(null);
      setSeedPoint(null);
      setTaxCostSignal(null);
      setTaxCostMap(null);
      setRouteContext(null);
      setSelectedRouteChoice(null);
      setDecisionRecordSignal({ hasRecord: false, authoredRevisitCount: 0 });
      setDraftTargetWeight(null);
      setReplacementMode("de_risk");
      setFocusTaxCostMap(false);
      setTaxMapUsefulReady(false);
      clearDecisionWorkspace();
      clearPlanDecisionIntent();
      clearTaxCostMapFocus();
      try { sessionStorage.removeItem("dawo_pending_name_limit"); } catch { /* ignore */ }
    } catch (err) {
      setError(err);
    } finally {
      setResettingSamplePlan(false);
    }
  }, [displayCurrency, isDemoSession, plan?.account_id, plan?.base_currency, plan?.residence]);

  const handleDraftTargetChange = React.useCallback((weight: number) => {
    const normalized = Math.max(0, Math.min(0.95, weight));
    setDraftTargetWeight(normalized);
  }, []);

  React.useEffect(() => {
    const symbol = focusConcentration?.symbol?.toUpperCase();
    if (!symbol || draftTargetWeight != null) return;
    const saved = plan?.target?.position_targets?.[symbol];
    if (typeof saved === "number" && Number.isFinite(saved)) setDraftTargetWeight(saved);
  }, [draftTargetWeight, focusConcentration?.symbol, plan?.target?.position_targets]);

  const decisionTaxCostMap = isPortfolioScopeDecision ? null : taxCostMap;
  const decisionImpact = React.useMemo(() => buildPlanDecisionImpact({
    concentration: focusConcentration,
    targetWeight: draftTargetWeight,
    targetSelected: draftTargetWeight != null,
    taxMap: decisionTaxCostMap,
    seed: positionSeed,
    xray: portfolioXrayContext,
    risk: riskContext,
    holdings: enrichedHoldings,
    coverage: convictionCoverage,
    replacementMode,
    currency: plan?.base_currency ?? displayCurrency,
    taxRequired: !isPortfolioScopeDecision || activeDecisionHasTarget,
  }), [
    activeDecisionHasTarget,
    convictionCoverage,
    draftTargetWeight,
    enrichedHoldings,
    focusConcentration,
    decisionTaxCostMap,
    displayCurrency,
    plan?.base_currency,
    portfolioXrayContext,
    positionSeed,
    replacementMode,
    riskContext,
  ]);

  const decisionAssistantContext = React.useMemo<PlanAssistantContext>(() => {
    const action = !decisionImpact.targetSelected || decisionImpact.changeWeight == null
      ? null
      : decisionImpact.changeWeight > 0.0005
        ? "increase"
        : decisionImpact.changeWeight < -0.0005
          ? "reduce"
          : "hold";
    const timingCliff = decisionImpact.targetWeight == null
      ? null
      : [...(decisionTaxCostMap?.timing_cliffs ?? [])]
        .sort((a, b) => Math.abs(a.to_weight - decisionImpact.targetWeight!) - Math.abs(b.to_weight - decisionImpact.targetWeight!))[0] ?? null;
    const lowerTaxDate = timingCliff?.days != null
      ? (() => {
        const date = new Date();
        date.setUTCDate(date.getUTCDate() + Math.max(0, Math.round(timingCliff.days)));
        return date.toISOString().slice(0, 10);
      })()
      : null;
    const scenario = decisionImpact.replacement.scenario;
    const copy = activeDecisionCandidate ? decisionContextCopy(activeDecisionCandidate) : null;
    return {
      version: 1,
      stage,
      hasTarget: activeDecisionHasTarget || decisionImpact.targetSelected,
      hasDecisionIntent: Boolean(decisionIntent),
      focusTaxCostMap,
      candidateId: activeDecisionCandidate?.id ?? null,
      candidateType: activeDecisionCandidate?.type ?? null,
      title: activeDecisionCandidate?.title ?? null,
      question: copy?.question ?? null,
      symbol: decisionImpact.symbol,
      action: isPortfolioScopeDecision ? "reshape" : action,
      currentWeight: portfolioScopeWeight ?? decisionImpact.currentWeight,
      targetWeight: decisionImpact.targetSelected ? decisionImpact.targetWeight : null,
      portfolioValue: decisionImpact.portfolioValue,
      currency: decisionImpact.currency,
      dollarsMoved: decisionImpact.changeWeight != null && decisionImpact.changeWeight > 0
        ? decisionImpact.dollarsAdded
        : decisionImpact.dollarsReduced,
      dollarsKept: isPortfolioScopeDecision ? activeDecisionCandidate?.dollarValue ?? null : decisionImpact.dollarsKept,
      drawdownBefore: portfolioScopeWeight != null ? portfolioScopeWeight * -0.3 : decisionImpact.drawdownBefore,
      drawdownAfter: decisionImpact.drawdownAfter,
      replacement: {
        mode: decisionImpact.replacement.mode,
        label: decisionImpact.replacement.label,
        summary: decisionImpact.replacement.read,
        candidateSymbols: scenario?.candidates.map((candidate) => candidate.symbol) ?? [],
        avoidSymbols: scenario?.avoid ?? [],
      },
      research: {
        label: decisionImpact.evidence.label,
        detail: decisionImpact.evidence.detail,
        state: decisionImpact.evidence.state ?? decisionImpact.evidence.tone,
        driverId: decisionImpact.evidence.driverId ?? null,
        driverLabel: decisionImpact.evidence.driverLabel ?? null,
        priceNeeds: decisionImpact.evidence.priceNeeds ?? null,
        trend: decisionImpact.evidence.trend ?? null,
        lastPrint: decisionImpact.evidence.lastPrint ?? null,
        source: "Decision-specific company read",
      },
      tax: {
        available: decisionTaxCostMap?.ok === true,
        estimatedTax: selectedRouteChoice?.estimatedTax ?? decisionImpact.taxPoint?.estimated_tax ?? null,
        totalCost: selectedRouteChoice?.totalCost ?? decisionImpact.taxPoint?.total_cost ?? null,
        sellValue: decisionImpact.taxPoint?.sell_value ?? null,
        lotCoverage: decisionImpact.taxCoverage,
        lotsUsed: decisionImpact.taxPoint?.lots_used ?? null,
        waitDays: timingCliff?.days ?? null,
        lowerTaxDate,
      },
      relatedExposure: {
        themeLabel: activeDecisionCandidate?.type === "theme_cluster"
          ? activeDecisionCandidate.title.split("·")[0]?.trim() ?? "Related exposure"
          : decisionImpact.hidden.themeLabel,
        themeWeight: activeDecisionCandidate?.type === "theme_cluster" ? portfolioScopeWeight : decisionImpact.hidden.themeWeight,
        correlatedWeight: decisionImpact.hidden.correlatedWeight,
        correlatedNames: decisionImpact.hidden.correlatedNames,
        sectorLabel: decisionImpact.hidden.sectorLabel,
        sectorWeight: decisionImpact.hidden.sectorWeight,
      },
      route: selectedRouteChoice ? {
        label: selectedRouteChoice.label,
        years: selectedRouteChoice.years,
        totalCost: selectedRouteChoice.totalCost,
        estimatedTax: selectedRouteChoice.estimatedTax,
        exposureNote: selectedRouteChoice.exposureNote,
      } : null,
      hasRecord: decisionRecordSignal.hasRecord,
      missingData: decisionImpact.dataGaps,
    };
  }, [
    activeDecisionCandidate,
    activeDecisionHasTarget,
    decisionImpact,
    decisionTaxCostMap,
    decisionIntent,
    decisionRecordSignal.hasRecord,
    focusTaxCostMap,
    isPortfolioScopeDecision,
    portfolioScopeWeight,
    selectedRouteChoice,
    stage,
  ]);

  const decisionWorkspaceSnapshot = React.useMemo(() => {
    if (!activeDecisionCandidate) return null;
    const copy = decisionContextCopy(activeDecisionCandidate);
    const action = isPortfolioScopeDecision
      ? "reshape"
      : !decisionImpact.targetSelected || decisionImpact.changeWeight == null
        ? null
        : decisionImpact.changeWeight > 0.0005
          ? "increase"
          : decisionImpact.changeWeight < -0.0005
            ? "reduce"
            : "hold";
    return {
      candidateId: activeDecisionCandidate.id,
      candidateType: activeDecisionCandidate.type,
      targetKind: activeDecisionCandidate.targetKind,
      title: activeDecisionCandidate.title,
      question: copy.question,
      symbols: activeDecisionCandidate.symbols,
      symbol: isPortfolioScopeDecision ? null : activeDecisionCandidate.symbol ?? activeDecisionCandidate.symbols[0] ?? null,
      stage,
      action,
      currentWeight: portfolioScopeWeight ?? decisionImpact.currentWeight,
      targetWeight: decisionImpact.targetSelected ? decisionImpact.targetWeight : null,
      replacementMode,
      researchLabel: decisionImpact.evidence.label,
      researchState: decisionImpact.evidence.state ?? decisionImpact.evidence.tone,
      routeYears: selectedRouteChoice?.years ?? null,
      hasRecord: decisionRecordSignal.hasRecord,
      assistantContext: decisionAssistantContext,
    } as const;
  }, [
    activeDecisionCandidate,
    decisionAssistantContext,
    decisionImpact.changeWeight,
    decisionImpact.currentWeight,
    decisionImpact.evidence.label,
    decisionImpact.evidence.state,
    decisionImpact.evidence.tone,
    decisionImpact.targetSelected,
    decisionImpact.targetWeight,
    decisionRecordSignal.hasRecord,
    isPortfolioScopeDecision,
    portfolioScopeWeight,
    replacementMode,
    selectedRouteChoice?.years,
    stage,
  ]);

  React.useEffect(() => {
    if (decisionWorkspaceSnapshot) rememberDecisionWorkspace(decisionWorkspaceSnapshot);
  }, [decisionWorkspaceSnapshot]);

  const openDecisionResearch = React.useCallback((symbol: string) => {
    if (!onOpenResearch) return;
    if (decisionWorkspaceSnapshot) rememberDecisionWorkspace(decisionWorkspaceSnapshot);
    const copy = activeDecisionCandidate ? decisionContextCopy(activeDecisionCandidate) : null;
    onOpenResearch(symbol, {
      source: "holding",
      channel: "decision_evidence",
      channel_reason: copy?.question ?? "Verify the evidence before recording this portfolio decision.",
      portfolio_tags: ["active-decision", stage],
      why_now: copy?.question ?? undefined,
      decision: activeDecisionCandidate ? {
        candidate_id: activeDecisionCandidate.id,
        title: activeDecisionCandidate.title,
        question: copy?.question ?? "What has to be true for this position to deserve its size?",
        symbols: activeDecisionCandidate.symbols,
        current_weight: decisionImpact.currentWeight,
        target_weight: decisionImpact.targetSelected ? decisionImpact.targetWeight : null,
        stage,
      } : undefined,
    });
    trackEvent("decision_research_opened", {
      candidate_id: activeDecisionCandidate?.id ?? null,
      symbol,
      stage,
      target_weight_pct: decisionImpact.targetWeight == null ? null : Math.round(decisionImpact.targetWeight * 1000) / 10,
    });
  }, [activeDecisionCandidate, decisionImpact.currentWeight, decisionImpact.targetSelected, decisionImpact.targetWeight, decisionWorkspaceSnapshot, onOpenResearch, stage]);

  React.useEffect(() => {
    const candidateId = activeDecisionCandidate?.id ?? null;
    if (
      !candidateId ||
      trackedInsightIdRef.current === candidateId ||
      insightsLoading ||
      !decisionImpact.symbol
    ) return;
    const hasPersonalInsight = decisionImpact.portfolioValue != null ||
      decisionImpact.hidden.correlatedWeight != null ||
      decisionImpact.hidden.themeWeight != null ||
      decisionImpact.taxCoverage != null ||
      decisionImpact.evidence.tone !== "neutral";
    if (!hasPersonalInsight) return;
    trackedInsightIdRef.current = candidateId;
    trackEvent("decision_personal_insight_viewed", {
      candidate_id: candidateId,
      symbol: decisionImpact.symbol,
      time_to_insight_ms: Date.now() - decisionStartedAtRef.current,
      has_tax_map: decisionImpact.taxCoverage != null,
      has_related_exposure: decisionImpact.hidden.correlatedWeight != null || decisionImpact.hidden.themeWeight != null,
      research_state: decisionImpact.evidence.state ?? null,
      research_tone: decisionImpact.evidence.tone,
    });
  }, [activeDecisionCandidate?.id, decisionImpact, insightsLoading]);

  React.useEffect(() => {
    if (draftTargetWeight == null || !decisionImpact.symbol || insightsLoading) return;
    const timer = window.setTimeout(() => {
      const direction = (decisionImpact.addWeight ?? 0) > 0.0005
        ? "increase"
        : (decisionImpact.movedWeight ?? 0) > 0.0005
          ? "reduce"
          : "hold";
      trackEvent("decision_consequence_viewed", {
        candidate_id: activeDecisionCandidate?.id ?? null,
        symbol: decisionImpact.symbol,
        direction,
        current_weight_pct: decisionImpact.currentWeight == null ? null : Math.round(decisionImpact.currentWeight * 1000) / 10,
        target_weight_pct: Math.round(draftTargetWeight * 1000) / 10,
        capital_changed: decisionImpact.dollarsAdded ?? decisionImpact.dollarsReduced ?? 0,
        estimated_tax_cost: decisionImpact.taxPoint?.total_cost ?? null,
        drawdown_before_pct: decisionImpact.drawdownBefore == null ? null : Math.round(decisionImpact.drawdownBefore * 1000) / 10,
        drawdown_after_pct: decisionImpact.drawdownAfter == null ? null : Math.round(decisionImpact.drawdownAfter * 1000) / 10,
        replacement_mode: replacementMode,
      });
    }, 650);
    return () => window.clearTimeout(timer);
  }, [activeDecisionCandidate?.id, decisionImpact, draftTargetWeight, insightsLoading, replacementMode]);

  const currentPortfolioWeights = React.useMemo(
    () => positionSeed?.ok
      ? positionSeed.weights
      : plan?.target?.weights ?? currentMixFromHoldings(enrichedHoldings),
    [enrichedHoldings, plan?.target?.weights, positionSeed?.ok, positionSeed?.weights],
  );
  const hasConcentrationDecision = Boolean(focusConcentration?.notable && focusConcentration.symbol);
  const clusterCurrentWeight = isClusterScopeDecision ? portfolioScopeWeight : null;
  const clusterTargets = React.useMemo(
    () => activeDecisionCandidate && draftTargetWeight != null
      ? proportionalClusterTargets(activeDecisionCandidate, enrichedHoldings, draftTargetWeight)
      : null,
    [activeDecisionCandidate, draftTargetWeight, enrichedHoldings],
  );
  const hasDraftReduction = isClusterScopeDecision
    ? draftTargetWeight != null && clusterCurrentWeight != null && draftTargetWeight < clusterCurrentWeight - 0.0005
    : (decisionImpact.movedWeight ?? 0) > 0.0005;
  const hasDraftIncrease = (decisionImpact.addWeight ?? 0) > 0.0005;
  const hasDraftHold = draftTargetWeight != null && !hasDraftReduction && !hasDraftIncrease;
  const canContinueDraftTarget = Boolean(
    plan &&
    currentPortfolioWeights &&
    (isClusterScopeDecision
      ? clusterTargets && (hasDraftHold || hasDraftReduction)
      : hasConcentrationDecision && (
          hasDraftHold ||
          hasDraftIncrease ||
          (hasDraftReduction && replacementMode !== "custom_mix")
        ))
  );

  const priceDraftTargetSize = React.useCallback(async () => {
    if (!plan || draftTargetWeight == null || !currentPortfolioWeights) return;
    if (isClusterScopeDecision) {
      if (!activeDecisionCandidate || !clusterTargets) return;
      setPricingDraftTarget(true);
      setDraftActionError(null);
      try {
        const saved = await setTransitionTarget(
          plan.id,
        {
          weights: currentPortfolioWeights,
          position_targets: clusterTargets,
          label: `Current portfolio mix (preserved) with ${activeDecisionCandidate.title.split("·")[0]?.trim() || "cluster"} target`,
          },
          ROUTE_INPUT_RATIONALE,
        );
        setPlan(saved.plan);
        setPendingMix(null);
        setSelectedRouteChoice(null);
        setPolicyRefresh((n) => n + 1);
        trackEvent("target_committed", {
          plan_id: plan.id,
          scope: "cluster",
          candidate_id: activeDecisionCandidate.id,
          symbols: activeDecisionCandidate.symbols,
          target_weight_pct: Math.round(draftTargetWeight * 1000) / 10,
          direction: hasDraftHold ? "hold" : "reduce",
        });
        await goTo(hasDraftHold ? "tracking" : "path");
      } catch (err) {
        setDraftActionError(err);
      } finally {
        setPricingDraftTarget(false);
      }
      return;
    }
    if (!hasConcentrationDecision) return;
    if (hasDraftIncrease) {
      setReplacementMode("custom_mix");
      return;
    }
    if (replacementMode === "custom_mix" || !currentPortfolioWeights) {
      jumpToTargetStage();
      return;
    }
    setPricingDraftTarget(true);
    setDraftActionError(null);
    try {
      const symbol = focusConcentration?.symbol?.toUpperCase();
      if (!symbol) return;
      const saved = await setTransitionTarget(
        plan.id,
        {
          weights: currentPortfolioWeights,
          position_targets: { [symbol]: draftTargetWeight },
          label: `Current portfolio mix (preserved) with ${symbol} target`,
        },
        ROUTE_INPUT_RATIONALE,
      );
      setPlan(saved.plan);
      setSelectedRouteChoice(null);
      trackEvent("target_committed", {
        plan_id: plan.id,
        scope: "position",
        symbol,
        target_weight_pct: Math.round(draftTargetWeight * 1000) / 10,
        direction: hasDraftHold ? "hold" : hasDraftIncrease ? "increase" : "reduce",
      });
      setPendingMix(null);
      setPolicyRefresh((n) => n + 1);
      await goTo(hasDraftHold ? "tracking" : "path");
    } catch (err) {
      setDraftActionError(err);
    } finally {
      setPricingDraftTarget(false);
    }
  }, [
    activeDecisionCandidate,
    clusterTargets,
    focusConcentration?.symbol,
    draftTargetWeight,
    goTo,
    hasConcentrationDecision,
    hasDraftIncrease,
    hasDraftReduction,
    hasDraftHold,
    jumpToTargetStage,
    isClusterScopeDecision,
    plan,
    currentPortfolioWeights,
    replacementMode,
  ]);

  const showReplacementLab = stage === "target" && (
    (!hasConcentrationDecision && !isClusterScopeDecision) ||
    (!isClusterScopeDecision && replacementMode === "custom_mix")
  );

  const handleDecisionCandidateSelect = React.useCallback((candidate: WorkspaceDecisionCandidate) => {
    trackEvent("decision_scope_selected", {
      candidate_id: candidate.id,
      scope: candidate.type,
      symbol: candidate.symbol ?? null,
      source: "decision_switcher",
    });
    setActiveDecisionCandidateId(candidate.id);
    setReviewPrepActive(false);
    setMonitorActive(false);
    if (isReviewPrepHash()) history.replaceState(null, "", "#strategy");
    selectDecisionCandidate(candidate.id);
    setPendingMix(null);
    setDraftActionError(null);
    setSelectedRouteChoice(null);
    if (candidate.type === "whole_mix") {
      setDraftTargetWeight(null);
      setReplacementMode("custom_mix");
    } else if (candidate.type === "theme_cluster") {
      setDraftTargetWeight(null);
      setReplacementMode("de_risk");
    } else if (candidate.type === "risk_driver") {
      setDraftTargetWeight(null);
      setReplacementMode("custom_mix");
    } else if (candidate.type === "single_name") {
      setDraftTargetWeight(null);
      setReplacementMode("de_risk");
    }
    // Selecting a priority changes the decision in focus. It should not commit
    // the user to a target or send them away before they have examined why.
    if (stage !== "lab") void goTo("lab");
  }, [goTo, selectDecisionCandidate, stage]);

  React.useEffect(() => {
    onAssistantContextChange?.(decisionAssistantContext);
  }, [decisionAssistantContext, onAssistantContextChange]);

  if (loading && (focusTaxCostMap || decisionIntent)) {
    return (
      <Frame>
        <div ref={rootRef} data-plan-screen>
          {decisionIntent ? (
            <DecisionIntentPanel intent={decisionIntent} onSetLimit={handleIntentSetLimit} onAskDawo={onAskDawo} onTaxMapLoaded={handleTaxMapLoaded} />
          ) : (
            <PositionHeadline taxMapOnly onSetLimit={handleIntentSetLimit} onTaxMapReady={() => setTaxMapUsefulReady(true)} onTaxMapLoaded={handleTaxMapLoaded} />
          )}
        </div>
      </Frame>
    );
  }

  if (loading) {
    return <Frame><div style={{ color: "var(--muted)", padding: 48 }}>Loading your plan…</div></Frame>;
  }

  if (monitorActive) {
    return (
      <Frame>
        <div ref={rootRef} data-plan-screen>
          <div className="tabStickyHeader">
            <StageRail
              active={stage}
              reached={(plan?.stage ?? "lab") as StageKey}
              hasTarget={hasTarget}
              prepareActive={false}
              monitorActive
              onSelect={selectDecisionStage}
              onPrepare={openReviewPrep}
              onMonitor={openDecisionMonitor}
            />
          </div>
          <ReviewWorkspace
            mode="followup"
            candidates={decisionCandidates}
            onExamine={handleDecisionCandidateSelect}
            onAskDawo={onAskDawo}
            onAssistantContextChange={onReviewAssistantContextChange}
          />
          <DecisionRecordsSurface onOpenResearch={(symbol) => onOpenResearch?.(symbol)} />
        </div>
      </Frame>
    );
  }

  if (reviewPrepActive) {
    return (
      <Frame>
        <div ref={rootRef} data-plan-screen>
          <div className="tabStickyHeader">
            <StageRail
              active={stage}
              reached={(plan?.stage ?? "lab") as StageKey}
              hasTarget={hasTarget}
              prepareActive
              onSelect={selectDecisionStage}
              onPrepare={openReviewPrep}
              onMonitor={openDecisionMonitor}
            />
          </div>
          <ReviewWorkspace
            candidates={decisionCandidates}
            onExamine={handleDecisionCandidateSelect}
            onAskDawo={onAskDawo}
            onAssistantContextChange={onReviewAssistantContextChange}
          />
        </div>
      </Frame>
    );
  }

  if (error || !plan) {
    return (
      <Frame>
        <div style={{ display: "grid", gap: 16, maxWidth: 620, paddingTop: 24 }}>
          <h2 style={{ fontSize: 20, margin: 0, color: "var(--text)" }}>No portfolio yet</h2>
          <p style={{ color: "var(--text-2)", fontSize: 14, lineHeight: 1.7, margin: 0 }}>
            A plan starts from what you hold. Import a CSV or connect a broker, and this
            becomes a record of the decision rather than a blank form.
          </p>
          {error && <ErrorNote detail={error} />}
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            {onUploadCSV && (
              <button type="button" onClick={onUploadCSV} style={cta}>Import a CSV</button>
            )}
            {onConnectBroker && (
              <button type="button" onClick={onConnectBroker} style={{ ...cta, background: "transparent", color: "var(--accent)", border: "1px solid var(--border)" }}>
                Connect a broker
              </button>
            )}
          </div>
        </div>
      </Frame>
    );
  }

  return (
    <Frame>
      <div ref={rootRef} data-plan-screen>
      <div className="tabStickyHeader">
        <StageRail
          active={stage}
          reached={plan.stage as StageKey}
          hasTarget={hasTarget}
          prepareActive={false}
          onSelect={selectDecisionStage}
          onPrepare={openReviewPrep}
          onMonitor={openDecisionMonitor}
        />
      </div>

      <div style={{ paddingTop: 20, paddingBottom: 64, display: "grid", gap: SPACE.lg }}>
        {activeDecisionCandidate && stage !== "lab" && !decisionIntent && !taxMapFirstMode && (
          <DecisionContinuityBar
            candidate={activeDecisionCandidate}
            impact={decisionImpact}
            stage={stage}
            hasTarget={activeDecisionHasTarget}
            hasRecord={decisionRecordSignal.hasRecord}
            routeChoice={selectedRouteChoice}
            onStage={(next) => void goTo(next)}
          />
        )}
        {stage !== "lab" && !decisionIntent && !taxMapFirstMode && (
          <DecisionActionStepper
            active={stage}
            hasTarget={activeDecisionHasTarget}
            hasRoute={Boolean(selectedRouteChoice || routeContext?.already_at_target)}
            onSelect={selectDecisionStage}
          />
        )}
        {stage === "lab" && rawDecisionCandidates.length > 0 && !decisionIntent && !taxMapFirstMode && (
          <div className="planDecisionWorkbench">
            <DecisionPrioritySwitcher
              candidates={decisionCandidates}
              activeId={activeDecisionCandidate?.id ?? null}
              hiddenCount={hiddenDecisionCandidateCount}
              onSelect={handleDecisionCandidateSelect}
              onRestore={showAllDecisionCandidates}
            />
            {activeDecisionCandidate && (
              <DecisionFocusWorkspace
                candidate={activeDecisionCandidate}
                candidates={decisionCandidates}
                impact={decisionImpact}
                holdings={enrichedHoldings}
                risk={riskContext}
                hasTarget={activeDecisionHasTarget}
                onChooseTarget={() => {
                  if (activeDecisionCandidate.targetKind === "portfolio_mix") {
                    setDraftTargetWeight(null);
                    setReplacementMode("custom_mix");
                  }
                  void goTo("target");
                }}
                onOpenResearch={onOpenResearch ? openDecisionResearch : undefined}
                onAsk={onAskDawo
                  ? () => onAskDawo(`Help me examine this portfolio decision before I act.\n\nDecision: ${activeDecisionCandidate.title}\nQuestion: ${decisionContextCopy(activeDecisionCandidate).question}\nShow the portfolio evidence, what is still uncertain, and what would change the conclusion. Research only, not advice.`)
                  : undefined}
                onReset={isDemoSession ? resetSamplePlan : undefined}
                resetting={resettingSamplePlan}
              />
            )}
          </div>
        )}
        {!activeDecisionCandidate && stage === "lab" && !taxMapFirstMode && (
          <DecisionStageLede
            stage={stage}
            candidate={activeDecisionCandidate}
            impact={decisionImpact}
            hasTarget={activeDecisionHasTarget}
            hasRecord={decisionRecordSignal.hasRecord}
            onContinue={() => {
              if (stage === "lab") {
                void goTo("target");
              }
              else if (stage === "target" && activeDecisionHasTarget) void goTo("path");
              else if (stage === "path" && selectedRouteChoice) void goTo("tracking");
            }}
            onReset={isDemoSession ? resetSamplePlan : undefined}
            resetting={resettingSamplePlan}
          />
        )}
        {!activeDecisionCandidate && !taxMapFirstMode && !awaitingSelectedDecision && (
          <DecisionBrief
            plan={plan}
            impact={decisionImpact}
            route={routeContext}
            routeChoice={selectedRouteChoice}
            stage={stage}
            hasRecord={decisionRecordSignal.hasRecord}
            candidate={activeDecisionCandidate}
            hasTargetOverride={activeDecisionHasTarget}
            onChooseTarget={isPortfolioScopeDecision
              ? () => {
                  setDraftTargetWeight(null);
                  setReplacementMode("custom_mix");
                  void goTo("target");
                }
              : undefined}
          />
        )}
        {stage === "lab" && !activeDecisionCandidate && !decisionIntent && !taxMapFirstMode && hasConcentrationDecision && (
          <DecisionUnderstandingPanel
            impact={decisionImpact}
            taxCost={taxCostSignal}
            loading={insightsLoading}
            onOpenResearch={openDecisionResearch}
            onDecide={() => void goTo("target")}
          />
        )}
        {stage === "target" && !decisionIntent && (hasConcentrationDecision || (isClusterScopeDecision && activeDecisionCandidate && clusterCurrentWeight != null)) && (
          <div style={{ display: "grid", gap: SPACE.md }}>
            {isClusterScopeDecision && activeDecisionCandidate && clusterCurrentWeight != null ? (
              <ClusterSizeControl
                candidate={activeDecisionCandidate}
                currentWeight={clusterCurrentWeight}
                value={draftTargetWeight}
                onChange={handleDraftTargetChange}
                onPrice={priceDraftTargetSize}
                pricing={pricingDraftTarget}
                canPrice={canContinueDraftTarget}
              />
            ) : (
              <>
                <IntentionalSizeControl
                  concentration={focusConcentration}
                  value={draftTargetWeight}
                  onChange={handleDraftTargetChange}
                  onPrice={priceDraftTargetSize}
                  pricing={pricingDraftTarget}
                  canPrice={canContinueDraftTarget}
                />
                <DecisionImpactPanel
                  impact={decisionImpact}
                  loading={insightsLoading}
                  onOpenResearch={openDecisionResearch}
                />
              </>
            )}
            {!isClusterScopeDecision && hasDraftReduction && (
              <ReplacementChoicePanel
                value={replacementMode}
                onChange={setReplacementMode}
                disabled={false}
                impact={decisionImpact}
              />
            )}
            {!isClusterScopeDecision && replacementMode !== "custom_mix" && (
              <AssetMixPrompt onOpen={() => {
                setReplacementMode("custom_mix");
              }} />
            )}
            {draftActionError && <ErrorNote detail={draftActionError} />}
          </div>
        )}
        {decisionIntent && (
          <DecisionIntentPanel intent={decisionIntent} onSetLimit={handleIntentSetLimit} onAskDawo={onAskDawo} onTaxMapLoaded={handleTaxMapLoaded} />
        )}
        {/* What you own, and the one next thing — above the stages, because
            both are true regardless of which stage you are looking at, and
            because the concentration sentence is the reason most of these
            people are here at all. */}
        {stage === "lab" && !decisionIntent && (taxMapFirstMode || decisionCandidates.length === 0) && (
          <div ref={exposureWorkRef} tabIndex={-1} style={{ scrollMarginTop: 24, outline: "none" }}>
            <PositionHeadline taxMapOnly={taxMapFirstMode} onTaxMapReady={() => setTaxMapUsefulReady(true)} onSetLimit={(weight) => {
              // The headline's figure becomes the policy's limit (register 34):
              // pending until the person records it at the policy stage.
              try { sessionStorage.setItem("dawo_pending_name_limit", String(Math.round(weight * 100))); } catch { /* ignore */ }
              jumpToTargetStage();
            }} onAct={(step) => {
              if (step === "policy" || step === "target") jumpToTargetStage();
              else if (step === "path" || step === "review") jumpToRouteStage();
            }} onTaxMapLoaded={handleTaxMapLoaded} />
          </div>
        )}
        {showReplacementLab && (!taxMapFirstMode || taxMapUsefulReady) && (
          <div ref={targetBuilderRef} tabIndex={-1} style={{ scrollMarginTop: 24, outline: "none" }}>
            <LabStage
              seedPoint={seedPoint}
              planId={plan.id}
              currency={plan.base_currency}
              decisionSymbol={focusConcentration?.symbol ?? null}
              decisionCurrentWeight={decisionImpact.currentWeight}
              decisionTargetWeight={draftTargetWeight}
              onFreeze={setPendingMix}
              onNext={() => undefined}
            />
          </div>
        )}
        {stage === "target" && !isClusterScopeDecision && pendingMix && (
          <div>
            <PolicyStage
              mode="target"
              plan={plan}
              pendingMix={pendingMix}
              onSaved={(next) => {
                setPlan(next);
                setPendingMix(null);
              }}
              onNext={() => goTo("path")}
              onBuild={jumpToTargetBuilder}
              concentration={focusConcentration}
              taxCost={taxCostSignal}
              decisionImpact={hasConcentrationDecision ? decisionImpact : null}
              decisionCandidate={activeDecisionCandidate}
              decisionTargetWeight={draftTargetWeight}
            />
          </div>
        )}
        {stage === "path" && (
          <div>
            <PathStage
              planId={plan.id}
              currency={plan.base_currency}
              onNext={() => goTo("tracking")}
              onBackToPolicy={jumpToTargetStage}
              onPathLoaded={handlePathLoaded}
              selectedRouteId={selectedRouteChoice?.id ?? null}
              onRouteSelected={setSelectedRouteChoice}
            />
          </div>
        )}
        {stage === "tracking" && (
          <div style={{ display: "grid", gap: SPACE.xl }}>
            <PolicyStage
              mode="final"
              plan={plan}
              pendingMix={pendingMix}
              onSaved={(next) => {
                setPlan(next);
                setPendingMix(null);
              }}
              onPolicySaved={() => setPolicyRefresh((n) => n + 1)}
              onBuild={jumpToTargetBuilder}
              concentration={focusConcentration}
              taxCost={taxCostSignal}
              route={routeContext}
              routeChoice={selectedRouteChoice}
              decisionImpact={hasConcentrationDecision ? decisionImpact : null}
              decisionCandidate={activeDecisionCandidate}
              decisionTargetWeight={draftTargetWeight}
            />
            <TrackingStage
              plan={plan}
              currency={plan.base_currency}
              refreshKey={policyRefresh}
              route={routeContext}
              routeChoice={selectedRouteChoice}
              concentration={focusConcentration}
              decisionImpact={hasConcentrationDecision ? decisionImpact : null}
              decisionCandidate={activeDecisionCandidate}
              decisionTargetWeight={draftTargetWeight}
            />
          </div>
        )}
      </div>
      </div>
    </Frame>
  );
}

function DecisionContinuityBar({
  candidate,
  impact,
  stage,
  hasTarget,
  hasRecord,
  routeChoice,
  onStage,
}: {
  candidate: WorkspaceDecisionCandidate;
  impact: ReturnType<typeof buildPlanDecisionImpact>;
  stage: StageKey;
  hasTarget: boolean;
  hasRecord: boolean;
  routeChoice: RouteChoice | null;
  onStage: (stage: StageKey) => void;
}) {
  const stageLabel = STAGES.find((item) => item.key === stage)?.label ?? "Review";
  const portfolioScope = candidate.type === "theme_cluster" || candidate.type === "risk_driver" || candidate.type === "whole_mix";
  const symbol = portfolioScope ? "Portfolio exposure" : candidate.symbol ?? candidate.symbols[0] ?? impact.symbol ?? "Portfolio";
  const candidateWeight = percentagePointsToFraction(candidate.weightPct);
  const current = portfolioScope
    ? candidateWeight != null ? pct(candidateWeight, 1) : null
    : impact.currentWeight != null ? pct(impact.currentWeight, 1) : candidateWeight != null ? pct(candidateWeight, 1) : null;
  const target = impact.targetSelected && impact.targetWeight != null ? pct(impact.targetWeight, 1) : null;
  const next = hasRecord
    ? { label: "Open record", stage: "tracking" as StageKey }
    : !hasTarget
      ? { label: "Choose size or mix", stage: "target" as StageKey }
      : !routeChoice
        ? { label: "Compare routes", stage: "path" as StageKey }
        : { label: "Record watch rule", stage: "tracking" as StageKey };

  return (
    <section className="planContinuityBar" aria-label="Current decision context">
      <div className="planContinuityMain">
        <span>{stageLabel}</span>
        <strong>{candidate.title}</strong>
        <p>{candidate.reason}</p>
      </div>
      <div className="planContinuityFacts">
        <span>{symbol}</span>
        {current && <b>{current} {portfolioScope ? "combined" : "today"}</b>}
        {target && <b>{target} target</b>}
        {hasRecord && <b>watching</b>}
      </div>
      <div className="planContinuityActions">
        {stage !== "lab" && (
          <button type="button" className="planContinuitySecondary" onClick={() => onStage("lab")}>
            Change decision
          </button>
        )}
        <button type="button" onClick={() => onStage(next.stage)}>
          {next.label}
        </button>
      </div>
    </section>
  );
}

function DecisionStageLede({
  stage,
  candidate,
  impact,
  hasTarget,
  hasRecord,
  onContinue,
  onReset,
  resetting = false,
}: {
  stage: StageKey;
  candidate: WorkspaceDecisionCandidate | null;
  impact: ReturnType<typeof buildPlanDecisionImpact>;
  hasTarget: boolean;
  hasRecord: boolean;
  onContinue: () => void;
  onReset?: () => void;
  resetting?: boolean;
}) {
  const symbol = impact.symbol ?? "this portfolio";
  const current = impact.currentWeight != null ? pct(impact.currentWeight, 1) : null;
  const clusterNames = candidate?.symbols.slice(0, 4).join(", ") ?? "";
  const copy = stage === "lab" && candidate?.type === "theme_cluster"
    ? {
        eyebrow: "Understand the decision",
        title: `${candidate.title} is a combined exposure across ${clusterNames || "several holdings"}.`,
        body: candidate.relationship?.basis === "correlation"
          ? "Start with whether the measured co-movement and combined size are intentional. Then choose one target for the named cluster rather than changing an unrelated holding."
          : "Start with whether the shared classification and combined size are intentional. Classification is not proof of co-movement, so inspect the measured relationship and company reads before choosing a cluster target.",
      }
    : stage === "lab" && candidate?.type === "risk_driver"
      ? {
          eyebrow: "Understand the decision",
          title: `${candidate.title} is a portfolio-behavior decision, not a single-name sizing decision.`,
          body: "Start with the holdings driving the measured behavior, then decide whether the portfolio mix or one concentration should change.",
        }
    : stage === "lab"
    ? {
        eyebrow: "Understand the decision",
        title: current ? `${symbol} is ${current} of this portfolio. See what that really means before choosing a size.` : "Start with the portfolio facts that make this decision worth reviewing.",
        body: "Dawo brings the direct position, related exposure, research support, available tax-lot data, and downside contribution into one frame. Nothing below chooses a target for you.",
      }
    : stage === "target"
      ? {
          eyebrow: "Make the choice",
          title: candidate?.targetKind === "cluster"
            ? `Choose the combined ${candidate.title.split("·")[0]?.trim() || "cluster"} size you would own on purpose.`
            : impact.symbol ? `Choose the ${symbol} size you would own on purpose.` : "Choose the portfolio mix you want Dawo to evaluate.",
          body: candidate?.targetKind === "cluster"
            ? "The target applies only to the named holdings and preserves their current proportions for route pricing."
            : "Test an increase, hold, reduction, exit, or whole-portfolio change. Every input updates the consequences before it becomes a saved target.",
        }
      : stage === "path"
        ? {
            eyebrow: "Compare the paths",
            title: hasTarget ? "Compare the cost, timing, and exposure you keep along the way." : "Choose a target before comparing routes.",
            body: "The lowest-tax route is not automatically the best route. Compare tax drag with the concentration and time you remain exposed.",
          }
        : {
            eyebrow: "Record and watch",
            title: hasRecord ? "The decision is on record. Dawo can stay quiet until a condition changes." : "Write down why this decision holds and what should reopen it.",
            body: "The target is only a number until its reason, accepted route, uncertainty, and revisit conditions are preserved together.",
          };

  return (
    <section style={{ display: "grid", gap: 7, padding: "4px 2px 2px" }}>
      <div style={TYPE.microLabel}>{copy.eyebrow}</div>
      <h1 style={{ margin: 0, color: "var(--text)", fontSize: "clamp(1.18rem, 2vw, 1.55rem)", lineHeight: 1.28, letterSpacing: 0, maxWidth: "34ch" }}>
        {copy.title}
      </h1>
      <p style={{ ...TYPE.body, margin: 0, color: "var(--text-2)", lineHeight: 1.6, maxWidth: "76ch" }}>{copy.body}</p>
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginTop: 2 }}>
        {stage === "lab" && (
          <button type="button" onClick={onContinue} style={cta}>
            {candidate?.type === "theme_cluster" || candidate?.type === "risk_driver" ? "Shape this exposure" : "Choose intentional size"}
          </button>
        )}
        {onReset && (
          <button type="button" onClick={onReset} disabled={resetting} style={{ ...inlineAction, color: "var(--muted)", opacity: resetting ? 0.55 : 1 }}>
            {resetting ? "Resetting sample..." : "Reset sample decision"}
          </button>
        )}
      </div>
    </section>
  );
}

function DecisionUnderstandingPanel({
  impact,
  taxCost,
  loading,
  onOpenResearch,
  onDecide,
}: {
  impact: ReturnType<typeof buildPlanDecisionImpact>;
  taxCost: TaxCostSignal | null;
  loading: boolean;
  onOpenResearch?: (symbol: string) => void;
  onDecide: () => void;
}) {
  const hidden = impact.hidden;
  const hiddenValue = hidden.themeWeight != null
    ? `${pct(hidden.themeWeight, 1)} in ${hidden.themeLabel ?? "the same theme"}`
    : hidden.correlatedWeight != null
      ? `${pct(hidden.correlatedWeight, 1)} in closely related names`
      : "No material cluster found";
  const taxValue = taxCost?.status === "pass"
    ? `${pct(taxCost.lotCoverage, 0)} of lots mapped`
    : taxCost?.status
      ? "Tax data needs attention"
      : "Add tax lots before pricing a sale";
  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "baseline", flexWrap: "wrap" }}>
          <div>
            <div style={TYPE.microLabel}>What Dawo sees</div>
            <div style={{ ...TYPE.bodyStrong, marginTop: 4 }}>The facts that should shape this decision</div>
          </div>
          {loading && <span style={TYPE.caption}>Refreshing portfolio evidence...</span>}
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10 }}>
          <DecisionContextTile
            label="Capital in the position"
            body={`${money(impact.dollarsKept, impact.currency)} · ${pct(impact.currentWeight, 1)} of the portfolio`}
          />
          <DecisionContextTile
            label="If the name fell 30%"
            body={`${pct(Math.abs(impact.drawdownBefore ?? 0), 1)} estimated portfolio impact`}
          />
          <DecisionContextTile label="Related exposure" body={hiddenValue} />
          <DecisionContextTile label="Research support" body={`${impact.evidence.label}. ${impact.evidence.detail}`} />
          <DecisionContextTile label="Tax cost data" body={taxValue} />
          <DecisionContextTile
            label="What is still uncertain"
            body={impact.dataGaps.length ? impact.dataGaps.join(", ") : "The core portfolio inputs are available"}
          />
        </div>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
          <button type="button" onClick={onDecide} style={cta}>Choose the intentional size</button>
          {impact.symbol && onOpenResearch && (
            <button type="button" onClick={() => onOpenResearch(impact.symbol!)} style={inlineAction}>Open {impact.symbol} evidence</button>
          )}
        </div>
      </div>
    </Card>
  );
}

function decisionContextCopy(candidate: WorkspaceDecisionCandidate): {
  title: string;
  body: string;
  question: string;
  next: string;
  watch: string;
  workLabel: string;
} {
  const symbol = candidate.symbol ?? candidate.symbols[0] ?? "this holding";
  if (candidate.type === "single_name") {
    return {
      title: `${symbol} is the active sizing decision.`,
      body: "The controls below now answer the practical question: what size would be intentional, what would it cost to get there, and what would still need watching after the move.",
      question: "How much of this company should still be owned on purpose?",
      next: "Set a target size, then compare dollars kept, dollars moved, tax cost, research support, and related exposure.",
      watch: "Dawo will preserve the reason, the route you accept, and the conditions that would bring this name back.",
      workLabel: "Work this size decision",
    };
  }
  if (candidate.type === "theme_cluster") {
    return {
      title: "This may be one exposure across several names.",
      body: "Treat this as a related-exposure decision first. The useful question is whether the combined theme or correlation is intentional, before deciding which ticker to change.",
      question: "Is the cluster the risk, or is one name really the decision?",
      next: "Use the evidence chips to identify the names to read, then shape the mix or single-name target around the cluster.",
      watch: "Dawo should watch the combined exposure, not only the headline ticker.",
      workLabel: "Review this cluster",
    };
  }
  if (candidate.type === "research_gap") {
    return {
      title: `${symbol} needs a current read before the plan is trusted.`,
      body: "The position is big enough that a stale or missing view can make the target look precise while the reason is weak.",
      question: "What has to be true for this holding to deserve its size?",
      next: "Open the read, refresh the view, then come back to set the size or watch trigger.",
      watch: "Dawo will be more useful once the decision record includes the driver bar from the read.",
      workLabel: "Open the read",
    };
  }
  if (candidate.type === "risk_driver") {
    return {
      title: "The portfolio behavior is the decision.",
      body: "Start from the risk read instead of a ticker. If the beta, drawdown, or correlation profile is intentional, the target can stay; if not, the route should solve for behavior.",
      question: "Is this the risk profile you meant to own?",
      next: "Check which names drive the behavior, then decide whether to reshape the whole mix or one concentration.",
      watch: "Dawo should watch the portfolio signal that made this worth reviewing.",
      workLabel: "Check the risk",
    };
  }
  return {
    title: "The whole portfolio mix is the decision.",
    body: "Use this path when the question is not one company, but whether the asset mix itself still matches the job this money has to do.",
    question: "What portfolio shape should Dawo price and watch?",
    next: "Open the mix lab, choose the target composition, and compare the historical behavior before pricing the route.",
    watch: "Dawo will watch whether the portfolio drifts away from the mix you write down.",
    workLabel: "Open the mix lab",
  };
}

type DecisionCorrelationPair = {
  first: string;
  second: string;
  correlation: number;
};

function decisionCorrelationPairs(
  symbols: string[],
  matrix: PortfolioRiskAnalyticsResponse["correlation_matrix"],
): DecisionCorrelationPair[] {
  if (!matrix || symbols.length < 2) return [];
  const pairs: DecisionCorrelationPair[] = [];
  for (let firstIndex = 0; firstIndex < symbols.length; firstIndex += 1) {
    for (let secondIndex = firstIndex + 1; secondIndex < symbols.length; secondIndex += 1) {
      const first = symbols[firstIndex];
      const second = symbols[secondIndex];
      const rowKey = Object.keys(matrix).find((key) => key.toUpperCase() === first);
      const row = rowKey ? matrix[rowKey] : null;
      const valueKey = row ? Object.keys(row).find((key) => key.toUpperCase() === second) : null;
      const value = valueKey && row ? Number(row[valueKey]) : Number.NaN;
      if (Number.isFinite(value)) pairs.push({ first, second, correlation: value });
    }
  }
  return pairs.sort((a, b) => b.correlation - a.correlation);
}

function decisionCorrelationRead(value: number): string {
  if (value >= 0.8) return "Strongly related";
  if (value >= 0.6) return "Meaningfully related";
  if (value >= 0.3) return "Some shared movement";
  return "Limited shared movement";
}

function decisionGapCopy(gap: string): string {
  const normalized = gap.toLowerCase();
  if (normalized.includes("tax estimate") || normalized.includes("tax lot")) {
    return "Tax and trading cost are priced after you choose what should change; they do not prevent you from examining the exposure now.";
  }
  return gap.endsWith(".") ? gap : `${gap}.`;
}

function DecisionFocusWorkspace({
  candidate,
  candidates,
  impact,
  holdings,
  risk,
  hasTarget,
  onChooseTarget,
  onOpenResearch,
  onAsk,
  onReset,
  resetting = false,
}: {
  candidate: WorkspaceDecisionCandidate;
  candidates: WorkspaceDecisionCandidate[];
  impact: ReturnType<typeof buildPlanDecisionImpact>;
  holdings: EnrichedHolding[] | null;
  risk: PortfolioRiskAnalyticsResponse | null;
  hasTarget: boolean;
  onChooseTarget: () => void;
  onOpenResearch?: (symbol: string) => void;
  onAsk?: () => void;
  onReset?: () => void;
  resetting?: boolean;
}) {
  const copy = decisionContextCopy(candidate);
  const rankIndex = candidates.findIndex((item) => item.id === candidate.id);
  const rank = rankIndex >= 0 ? rankIndex + 1 : 1;
  const symbols = candidate.symbols.map((symbol) => symbol.toUpperCase()).filter(Boolean).slice(0, 6);
  const bySymbol = new Map((holdings ?? []).map((holding) => [(holding.symbol || "").toUpperCase(), holding]));
  const selectedHoldings = symbols
    .map((symbol) => bySymbol.get(symbol))
    .filter((holding): holding is EnrichedHolding => Boolean(holding));
  const combinedValue = selectedHoldings.reduce((sum, holding) => sum + Number(holding.mkt_value ?? 0), 0);
  const capitalValue = candidate.dollarValue ?? (combinedValue > 0 ? combinedValue : impact.dollarsKept);
  const weight = candidate.weightPct != null
    ? pct(candidate.weightPct / 100, 1)
    : impact.currentWeight != null
      ? pct(impact.currentWeight, 1)
      : "Portfolio-wide";
  const correlationPairs = decisionCorrelationPairs(symbols, risk?.correlation_matrix ?? null);
  const averageCorrelation = correlationPairs.length > 0
    ? correlationPairs.reduce((sum, pair) => sum + pair.correlation, 0) / correlationPairs.length
    : null;
  const evidenceLabel = averageCorrelation != null
    ? `${averageCorrelation.toFixed(2)} avg correlation`
    : symbols.length > 1
      ? `${symbols.length} related names`
      : impact.evidence.label;
  const headline = candidate.insight?.headline ?? copy.title;
  const body = candidate.insight?.whyItMatters ?? copy.body;
  const primarySymbol = candidate.symbol ?? symbols[0] ?? null;
  const portfolioScope = candidate.type === "theme_cluster" || candidate.type === "risk_driver" || candidate.type === "whole_mix";
  const clusterScope = candidate.targetKind === "cluster";
  const primaryAction = clusterScope
    ? "Choose cluster size"
    : candidate.targetKind === "portfolio_mix"
      ? "Shape target mix"
      : portfolioScope
        ? "Shape portfolio exposure"
        : "Choose intentional size";
  const primaryActionDetail = clusterScope
    ? `Set one combined target for ${symbols.join(", ")}; unrelated holdings stay outside this decision`
    : "Choose what should change before Dawo prices the route";
  const unresolved = hasTarget
    ? impact.dataGaps.map(decisionGapCopy)
    : [
        clusterScope
          ? `Choose the combined size you would own across ${symbols.join(", ")}. Dawo will preserve their current proportions for route pricing and leave unrelated holdings outside this target.`
          : portfolioScope
            ? "Choose the mix you would own on purpose. Dawo can then compare the tax, timing, and exposure routes to reach it."
          : "Choose the position size you would own on purpose. Dawo can then price the capital moved and available routes.",
        ...impact.dataGaps.map(decisionGapCopy),
      ];

  return (
    <section
      className="portfolioActiveDecisionLens planDecisionFocus"
      aria-label="Decision in focus"
      data-active-plan-decision
    >
      <div className="portfolioActiveDecisionMain">
        <div className="portfolioActiveDecisionKicker">
          Understanding priority {rank} of {Math.max(candidates.length, 1)}
        </div>
        <h1 className="portfolioActiveDecisionTitle rd-display">{headline}</h1>
        <p className="portfolioActiveDecisionBody">{body}</p>

        <div className="portfolioActiveDecisionSummary" aria-label="Decision impact summary">
          <div>
            <span>{portfolioScope ? "Combined weight" : "Portfolio weight"}</span>
            <strong className="rd-num">{weight}</strong>
          </div>
          <div>
            <span>Capital affected</span>
            <strong className="rd-num">{capitalValue != null ? money(capitalValue, impact.currency) : "—"}</strong>
          </div>
          <div>
            <span>Evidence to examine</span>
            <strong>{evidenceLabel}</strong>
          </div>
        </div>

        <div className="portfolioPriorityEvidenceStack">
          <details className="portfolioPriorityEvidenceSection" open>
            <summary>
              <span>What Dawo is seeing</span>
              <strong>{symbols.length || 1} {symbols.length === 1 ? "name" : "names"}</strong>
            </summary>
            <div className="portfolioPriorityEvidenceBody">
              <p>{candidate.reason} {copy.question}</p>
              {symbols.length > 0 && (
                <div className="portfolioPriorityHoldingList">
                  {symbols.map((symbol) => {
                    const holding = bySymbol.get(symbol);
                    const holdingWeight = holdingWeightForFocus(holding, holdings);
                    return (
                      <button key={symbol} type="button" onClick={() => onOpenResearch?.(symbol)} disabled={!onOpenResearch}>
                        <strong>{symbol}</strong>
                        <span>{holdingWeight != null ? `${pct(holdingWeight, 1)} of portfolio` : "Open company evidence"}</span>
                        <b className="rd-num">{holding?.mkt_value != null ? money(Number(holding.mkt_value), impact.currency) : "Read"}</b>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          </details>

          <details className="portfolioPriorityEvidenceSection">
            <summary>
              <span>How strong is the evidence?</span>
              <strong>{evidenceLabel}</strong>
            </summary>
            <div className="portfolioPriorityEvidenceBody">
              {correlationPairs.length > 0 ? (
                <>
                  <div className="portfolioPriorityCorrelationList">
                    {correlationPairs.slice(0, 6).map((pair) => (
                      <div key={`${pair.first}-${pair.second}`}>
                        <strong>{pair.first} + {pair.second}</strong>
                        <span>{decisionCorrelationRead(pair.correlation)}</span>
                        <b className="rd-num">{pair.correlation.toFixed(2)}</b>
                      </div>
                    ))}
                  </div>
                  <p>
                    Daily-return correlation uses {risk?.days_used ? `${risk.days_used} trading days` : "the available overlapping history"}. The shared exposure identifies why the names belong together; correlation shows how closely they have moved.
                  </p>
                </>
              ) : (
                <p>{impact.evidence.detail} {symbols.length > 1 ? "Pair-level correlation appears when enough overlapping price history is available." : "Open the company read to inspect the assumptions and reported evidence behind the current view."}</p>
              )}
              <div className="portfolioActiveDecisionEvidence">
                {candidate.evidence.map((item) => (
                  <span key={`${candidate.id}-focus-${item.label}`} className={`portfolioDecisionEvidenceChip portfolioDecisionEvidenceChip-${item.tone}`} title={item.detail}>
                    {item.label}: <b>{item.value}</b>
                  </span>
                ))}
              </div>
            </div>
          </details>

          <details className="portfolioPriorityEvidenceSection">
            <summary>
              <span>What still needs a choice?</span>
              <strong>{hasTarget ? (impact.dataGaps.length ? `${impact.dataGaps.length} input${impact.dataGaps.length === 1 ? "" : "s"}` : "Ready to compare") : "Target first"}</strong>
            </summary>
            <div className="portfolioPriorityEvidenceBody">
              {unresolved.map((item, index) => <p key={`${candidate.id}-gap-${index}`}>{item}</p>)}
              <p>{copy.next}</p>
            </div>
          </details>
        </div>
      </div>

      <aside className="portfolioActiveDecisionActions" aria-label={`Next steps for ${candidate.title}`}>
        <div className="portfolioPriorityActionHeader">
          <span>Next step</span>
          <strong>Examine the evidence or act when ready</strong>
        </div>
        <button type="button" className="portfolioActiveDecisionPrimary" onClick={onChooseTarget}>
          <span>{primaryAction}</span>
          <small>{primaryActionDetail}</small>
        </button>
        {primarySymbol && onOpenResearch && (
          <button type="button" className="portfolioActiveDecisionSecondary" onClick={() => onOpenResearch(primarySymbol)}>
            <span>{symbols.length > 1 ? `Review ${symbols.length} company reads` : `Open ${primarySymbol} read`}</span>
            <small>Inspect the assumptions and reported evidence behind the priority</small>
          </button>
        )}
        {onAsk && (
          <button type="button" className="portfolioActiveDecisionSecondary" onClick={onAsk}>
            <span>Ask Dawo to explain it</span>
            <small>Challenge the ranking, evidence, and remaining uncertainty</small>
          </button>
        )}
        {symbols.length > 1 && onOpenResearch && (
          <div className="portfolioActiveDecisionNames" aria-label="Open a company read from this decision">
            {symbols.map((symbol) => (
              <button key={symbol} type="button" onClick={() => onOpenResearch(symbol)}>{symbol}</button>
            ))}
          </div>
        )}
        {onReset && (
          <button type="button" className="planDecisionReset" onClick={onReset} disabled={resetting}>
            {resetting ? "Resetting sample..." : "Reset sample decision"}
          </button>
        )}
      </aside>
    </section>
  );
}

function DecisionContextTile({ label, body }: { label: string; body: string }) {
  return (
    <div style={{
      display: "grid",
      gap: 4,
      border: "1px solid var(--border-soft)",
      borderRadius: 8,
      background: "var(--card2)",
      padding: "9px 10px",
    }}>
      <div style={TYPE.microLabel}>{label}</div>
      <div style={{ ...TYPE.caption, color: "var(--text-2)", lineHeight: 1.5 }}>{body}</div>
    </div>
  );
}

function DecisionPrioritySwitcher({
  candidates,
  activeId,
  hiddenCount = 0,
  onSelect,
  onRestore,
}: {
  candidates: WorkspaceDecisionCandidate[];
  activeId: string | null;
  hiddenCount?: number;
  onSelect: (candidate: WorkspaceDecisionCandidate) => void;
  onRestore?: () => void;
}) {
  const carouselRef = React.useRef<HTMLDivElement>(null);
  const activeIndex = candidates.findIndex((candidate) => candidate.id === activeId);
  const resolvedIndex = activeIndex >= 0 ? activeIndex : candidates.length > 0 ? 0 : -1;
  const activeCandidate = resolvedIndex >= 0 ? candidates[resolvedIndex] : null;
  React.useEffect(() => {
    const carousel = carouselRef.current;
    const activeCard = carousel?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (!carousel || !activeCard) return;
    carousel.scrollTo({
      left: activeCard.offsetLeft - carousel.offsetLeft,
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
    });
  }, [activeCandidate?.id]);
  const selectAt = (index: number) => {
    const candidate = candidates[index];
    if (candidate) onSelect(candidate);
  };

  return (
    <section className="planDecisionSwitcher" aria-label="Switch decision priority">
      <div className="planDecisionSwitcherStatus">
        <span>Portfolio priority</span>
        <strong>{activeCandidate ? `${resolvedIndex + 1} of ${candidates.length}` : "None in focus"}</strong>
      </div>

      {activeCandidate ? (
        <div className="planDecisionSwitcherControls">
          <button
            type="button"
            className="planDecisionSwitcherArrow"
            aria-label="Previous decision"
            title="Previous decision"
            disabled={resolvedIndex <= 0}
            onClick={() => selectAt(resolvedIndex - 1)}
          >
            <ChevronLeft size={15} aria-hidden="true" />
          </button>
          <div
            ref={carouselRef}
            className="planDecisionSwitcherTrack"
            role="group"
            aria-label="Choose a portfolio decision"
          >
            {candidates.map((candidate, index) => (
              <button
                key={candidate.id}
                type="button"
                className={`planDecisionSwitcherCard${candidate.id === activeCandidate.id ? " planDecisionSwitcherCardActive" : ""}`}
                aria-pressed={candidate.id === activeCandidate.id}
                title={candidate.reason}
                onClick={() => onSelect(candidate)}
              >
                <span>{index + 1}</span>
                <strong>{candidate.title}</strong>
              </button>
            ))}
          </div>
          <button
            type="button"
            className="planDecisionSwitcherArrow"
            aria-label="Next decision"
            title="Next decision"
            disabled={resolvedIndex >= candidates.length - 1}
            onClick={() => selectAt(resolvedIndex + 1)}
          >
            <ChevronRight size={15} aria-hidden="true" />
          </button>
          {hiddenCount > 0 && onRestore && (
            <button type="button" className="planDecisionSwitcherRestore" onClick={onRestore}>
              Restore {hiddenCount} hidden
            </button>
          )}
        </div>
      ) : (
        <div>
          <span className="planDecisionSwitcherEmpty">No visible priorities.</span>
          {hiddenCount > 0 && onRestore && (
            <button type="button" className="planDecisionSwitcherRestore" onClick={onRestore}>
              Restore {hiddenCount} hidden
            </button>
          )}
        </div>
      )}
    </section>
  );
}

function AssetMixPrompt({ onOpen }: { onOpen: () => void }) {
  return (
    <Card>
      <div style={{ display: "grid", gap: SPACE.md }}>
        <div style={{ display: "grid", gap: 4 }}>
          <div style={TYPE.microLabel}>Asset composition and performance</div>
          <div style={{ ...TYPE.bodyStrong, lineHeight: 1.4 }}>
            Test the whole-portfolio target alongside the position-size decision.
          </div>
          <div style={{ ...TYPE.caption, lineHeight: 1.55, maxWidth: "72ch" }}>
            Use the mix lab to change asset-class weights and see the historical performance, stress periods, and drawdown profile.
            This is also the right place to model adding to the largest holding inside a broader target.
          </div>
        </div>
        <button
          type="button"
          onClick={onOpen}
          style={{
            justifySelf: "start",
            appearance: "none",
            border: "1px solid var(--accent-border, rgba(26,143,212,0.32))",
            background: "var(--accent-bg, rgba(26,143,212,0.12))",
            color: "var(--accent-text)",
            borderRadius: 8,
            padding: "8px 13px",
            fontSize: "0.78rem",
            fontWeight: 760,
            cursor: "pointer",
          }}
        >
          Open mix lab
        </button>
      </div>
    </Card>
  );
}

/** The content column already provides the scroll and the chrome; this just
 *  sets the reading measure so long prose does not run the full width. */
function Frame({ children }: { children: React.ReactNode }) {
  // `--view-inset`, not a literal 16 — this is the same distance from the left
  // edge that Today's and Portfolio's headers use, and the four were drifting
  // because each screen set it independently.
  return (
    <div style={{ padding: "0 var(--view-inset) 16px", maxWidth: 1100, width: "100%", minWidth: 0, boxSizing: "border-box" }}>{children}</div>
  );
}

const cta: React.CSSProperties = {
  appearance: "none",
  background: "var(--accent)",
  color: "#fff",
  border: "none",
  borderRadius: 8,
  padding: "10px 16px",
  fontSize: 13.5,
  fontWeight: 600,
  cursor: "pointer",
};
