"use client";

import type { DriverConsultation } from "@/lib/types";

const PREFIX = "dawo_research_read_v1";
const MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;

export type CachedResearchRead = {
  data: DriverConsultation;
  savedAt: string;
};

function key(symbol: string, region: string): string {
  return `${PREFIX}:${region.toLowerCase()}:${symbol.trim().toUpperCase()}`;
}

export function readCachedResearchRead(
  symbol: string,
  region = "us",
  storage?: Pick<Storage, "getItem">,
): CachedResearchRead | null {
  if (!storage && typeof window === "undefined") return null;
  try {
    const raw = (storage || window.sessionStorage).getItem(key(symbol, region));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<CachedResearchRead>;
    const savedAt = typeof parsed.savedAt === "string" ? parsed.savedAt : "";
    const age = Date.now() - Date.parse(savedAt);
    if (!parsed.data || !savedAt || !Number.isFinite(age) || age > MAX_AGE_MS) return null;
    return { data: parsed.data, savedAt };
  } catch {
    return null;
  }
}

export function cacheResearchRead(
  symbol: string,
  region: string,
  data: DriverConsultation,
  storage?: Pick<Storage, "setItem">,
): CachedResearchRead | null {
  if (!data || typeof data !== "object" || (!storage && typeof window === "undefined")) return null;
  const entry = { data, savedAt: new Date().toISOString() };
  try {
    (storage || window.sessionStorage).setItem(key(symbol, region), JSON.stringify(entry));
    return entry;
  } catch {
    return null;
  }
}
