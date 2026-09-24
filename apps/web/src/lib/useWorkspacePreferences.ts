"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { WorkspaceHealthMetricId, WorkspacePlanMode, WorkspacePriority, WorkspaceResearchCandidate } from "./workspaceOrganizer";

export type WorkspacePreferences = {
  pinnedHealthMetric: WorkspaceHealthMetricId | null;
  pinnedResearchSymbols: string[];
  hiddenResearchSymbols: string[];
  hiddenPlanReasons: WorkspacePlanMode[];
};

const EMPTY_PREFS: WorkspacePreferences = {
  pinnedHealthMetric: null,
  pinnedResearchSymbols: [],
  hiddenResearchSymbols: [],
  hiddenPlanReasons: [],
};

const STORAGE_KEY = "dawo_workspace_preferences_v1";

export function useWorkspacePreferences() {
  const [preferences, setPreferences] = useState<WorkspacePreferences>(EMPTY_PREFS);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      setPreferences(normalize(JSON.parse(raw)));
    } catch {
      setPreferences(EMPTY_PREFS);
    }
  }, []);

  const update = useCallback((fn: (current: WorkspacePreferences) => WorkspacePreferences) => {
    setPreferences((current) => {
      const next = normalize(fn(current));
      try {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      } catch {
        /* local preference only */
      }
      return next;
    });
  }, []);

  return useMemo(() => ({
    preferences,
    pinHealthMetric: (id: WorkspaceHealthMetricId) => update((current) => ({ ...current, pinnedHealthMetric: id })),
    clearHealthMetricPin: () => update((current) => ({ ...current, pinnedHealthMetric: null })),
    pinResearchSymbol: (symbol: string) => update((current) => ({
      ...current,
      pinnedResearchSymbols: uniqUpper([symbol.toUpperCase(), ...current.pinnedResearchSymbols]),
      hiddenResearchSymbols: current.hiddenResearchSymbols.filter((item) => item !== symbol.toUpperCase()),
    })),
    unpinResearchSymbol: (symbol: string) => update((current) => ({
      ...current,
      pinnedResearchSymbols: current.pinnedResearchSymbols.filter((item) => item !== symbol.toUpperCase()),
    })),
    hideResearchSymbol: (symbol: string) => update((current) => ({
      ...current,
      hiddenResearchSymbols: uniqUpper([symbol.toUpperCase(), ...current.hiddenResearchSymbols]),
      pinnedResearchSymbols: current.pinnedResearchSymbols.filter((item) => item !== symbol.toUpperCase()),
    })),
    showAllResearchSymbols: () => update((current) => ({ ...current, hiddenResearchSymbols: [] })),
    hidePlanReason: (mode: WorkspacePlanMode) => update((current) => ({
      ...current,
      hiddenPlanReasons: uniq([mode, ...current.hiddenPlanReasons]),
    })),
    showPlanReason: (mode: WorkspacePlanMode) => update((current) => ({
      ...current,
      hiddenPlanReasons: current.hiddenPlanReasons.filter((item) => item !== mode),
    })),
  }), [preferences, update]);
}

export function applyHealthPreferences<T extends WorkspacePriority<WorkspaceHealthMetricId>>(
  priorities: T[],
  preferences: WorkspacePreferences,
): T[] {
  if (!preferences.pinnedHealthMetric) return priorities;
  return [...priorities].sort((a, b) => {
    if (a.id === preferences.pinnedHealthMetric) return -1;
    if (b.id === preferences.pinnedHealthMetric) return 1;
    return b.priority - a.priority;
  });
}

export function applyResearchPreferences(
  candidates: WorkspaceResearchCandidate[],
  preferences: WorkspacePreferences,
): WorkspaceResearchCandidate[] {
  const pinned = new Set(preferences.pinnedResearchSymbols);
  const hidden = new Set(preferences.hiddenResearchSymbols);
  return candidates
    .filter((candidate) => !hidden.has(candidate.symbol.toUpperCase()))
    .sort((a, b) => {
      const ap = pinned.has(a.symbol.toUpperCase());
      const bp = pinned.has(b.symbol.toUpperCase());
      if (ap !== bp) return ap ? -1 : 1;
      return b.priority - a.priority;
    });
}

function normalize(value: Partial<WorkspacePreferences> | null | undefined): WorkspacePreferences {
  return {
    pinnedHealthMetric: value?.pinnedHealthMetric ?? null,
    pinnedResearchSymbols: uniqUpper(value?.pinnedResearchSymbols ?? []),
    hiddenResearchSymbols: uniqUpper(value?.hiddenResearchSymbols ?? []),
    hiddenPlanReasons: uniq(value?.hiddenPlanReasons ?? []),
  };
}

function uniq<T extends string>(items: T[]): T[] {
  return Array.from(new Set(items)).slice(0, 30);
}

function uniqUpper(items: string[]): string[] {
  return Array.from(new Set(items.map((item) => item.toUpperCase()))).slice(0, 30);
}
