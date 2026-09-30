"use client";

import {
  normalizeDecisionAssistantContext,
  type DecisionAssistantContext,
} from "@/lib/advisorContext";

export const DECISION_WORKSPACE_KEY = "dawo_decision_workspace_v1";
export const DECISION_WORKSPACE_EVENT = "dawo-decision-workspace-changed";

export type DecisionWorkspaceStage = "lab" | "target" | "path" | "tracking";
export type DecisionWorkspaceAction = "increase" | "hold" | "reduce" | "reshape" | null;

export type DecisionWorkspace = {
  version: 1;
  candidateId: string;
  candidateType: string;
  targetKind: "position" | "cluster" | "portfolio_mix" | "research" | null;
  title: string;
  question: string;
  symbols: string[];
  symbol: string | null;
  stage: DecisionWorkspaceStage;
  action: DecisionWorkspaceAction;
  currentWeight: number | null;
  targetWeight: number | null;
  replacementMode: string | null;
  researchLabel: string | null;
  researchState: string | null;
  routeYears: number | null;
  hasRecord: boolean;
  assistantContext: DecisionAssistantContext | null;
  updatedAt: string;
};

const MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000;

function cleanText(value: unknown, max: number): string {
  return typeof value === "string" ? value.trim().slice(0, max) : "";
}

function cleanWeight(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1
    ? value
    : null;
}

function cleanStage(value: unknown): DecisionWorkspaceStage {
  return value === "target" || value === "path" || value === "tracking" ? value : "lab";
}

function cleanAction(value: unknown): DecisionWorkspaceAction {
  return value === "increase" || value === "hold" || value === "reduce" || value === "reshape"
    ? value
    : null;
}

function cleanTargetKind(value: unknown): DecisionWorkspace["targetKind"] {
  return value === "position" || value === "cluster" || value === "portfolio_mix" || value === "research" ? value : null;
}

function normalize(value: unknown): DecisionWorkspace | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as Partial<DecisionWorkspace>;
  const candidateId = cleanText(raw.candidateId, 120);
  if (!candidateId) return null;
  const updatedAt = cleanText(raw.updatedAt, 40) || new Date().toISOString();
  const age = Date.now() - Date.parse(updatedAt);
  if (!Number.isFinite(age) || age > MAX_AGE_MS) return null;
  const symbols = Array.from(new Set(
    (Array.isArray(raw.symbols) ? raw.symbols : [])
      .map((item) => cleanText(item, 16).toUpperCase())
      .filter(Boolean),
  )).slice(0, 8);
  const candidateType = cleanText(raw.candidateType, 40);
  const targetKind = cleanTargetKind(raw.targetKind) ?? (
    candidateType === "theme_cluster" ? "cluster" :
    candidateType === "whole_mix" ? "portfolio_mix" :
    candidateType === "single_name" ? "position" :
    candidateType === "research_gap" ? "research" :
    null
  );
  const explicitPortfolioScope = raw.symbol === null && (
    candidateType === "theme_cluster" ||
    candidateType === "risk_driver" ||
    candidateType === "whole_mix" ||
    symbols.length > 1
  );
  const symbol = explicitPortfolioScope ? null : cleanText(raw.symbol, 16).toUpperCase() || symbols[0] || null;
  return {
    version: 1,
    candidateId,
    candidateType,
    targetKind,
    title: cleanText(raw.title, 180),
    question: cleanText(raw.question, 500),
    symbols: symbols.length ? symbols : symbol ? [symbol] : [],
    symbol,
    stage: cleanStage(raw.stage),
    action: cleanAction(raw.action),
    currentWeight: cleanWeight(raw.currentWeight),
    targetWeight: cleanWeight(raw.targetWeight),
    replacementMode: cleanText(raw.replacementMode, 40) || null,
    researchLabel: cleanText(raw.researchLabel, 240) || null,
    researchState: cleanText(raw.researchState, 40) || null,
    routeYears: typeof raw.routeYears === "number" && Number.isFinite(raw.routeYears) && raw.routeYears > 0
      ? Math.round(raw.routeYears)
      : null,
    hasRecord: raw.hasRecord === true,
    assistantContext: normalizeDecisionAssistantContext(raw.assistantContext),
    updatedAt,
  };
}

export function readDecisionWorkspace(storage?: Pick<Storage, "getItem">): DecisionWorkspace | null {
  if (!storage && typeof window === "undefined") return null;
  try {
    const target = storage || window.localStorage;
    const raw = target.getItem(DECISION_WORKSPACE_KEY);
    return raw ? normalize(JSON.parse(raw)) : null;
  } catch {
    return null;
  }
}

export function rememberDecisionWorkspace(
  input: Partial<DecisionWorkspace> & Pick<DecisionWorkspace, "candidateId">,
  storage?: Pick<Storage, "getItem" | "setItem">,
): DecisionWorkspace | null {
  if (!storage && typeof window === "undefined") return null;
  const target = storage || window.localStorage;
  const previous = readDecisionWorkspace(target);
  const sameDecision = previous?.candidateId === input.candidateId;
  const candidateBase: DecisionWorkspace = sameDecision && previous ? previous : {
    version: 1,
    candidateId: input.candidateId,
    candidateType: "",
    targetKind: null,
    title: "",
    question: "",
    symbols: [],
    symbol: null,
    stage: "lab",
    action: null,
    currentWeight: null,
    targetWeight: null,
    replacementMode: null,
    researchLabel: null,
    researchState: null,
    routeYears: null,
    hasRecord: false,
    assistantContext: null,
    updatedAt: new Date().toISOString(),
  };
  const next = normalize({ ...candidateBase, ...input, version: 1, updatedAt: new Date().toISOString() });
  if (!next) return null;
  try {
    target.setItem(DECISION_WORKSPACE_KEY, JSON.stringify(next));
    if (!storage && typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent(DECISION_WORKSPACE_EVENT, { detail: next }));
    }
    return next;
  } catch {
    return null;
  }
}

export function clearDecisionWorkspace(storage?: Pick<Storage, "removeItem">): void {
  if (!storage && typeof window === "undefined") return;
  try {
    (storage || window.localStorage).removeItem(DECISION_WORKSPACE_KEY);
    if (!storage && typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent(DECISION_WORKSPACE_EVENT, { detail: null }));
    }
  } catch {
    /* The live workflow still works when browser storage is unavailable. */
  }
}
