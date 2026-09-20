"use client";

import { TAX_COST_MAP_HASH } from "@/lib/hashRoute";

export const TAX_COST_MAP_FOCUS_KEY = "dawo_focus_tax_cost_map";
export const TAX_COST_MAP_SELECTOR = "[data-tax-cost-map]";
export const TAX_COST_MAP_FOCUS_EVENT = "dawo-focus-tax-cost-map";
export { TAX_COST_MAP_HASH };

export function isTaxCostMapHash(raw?: string): boolean {
  if (typeof window === "undefined" && raw == null) return false;
  const h = (raw ?? window.location.hash).replace(/^#/, "").trim().toLowerCase();
  return h === TAX_COST_MAP_HASH;
}

export function requestTaxCostMapFocus() {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(TAX_COST_MAP_FOCUS_KEY, "1");
  } catch {
    /* ignore storage failures */
  }
  try {
    window.dispatchEvent(new Event(TAX_COST_MAP_FOCUS_EVENT));
  } catch {
    /* ignore event failures */
  }
}

export function hasTaxCostMapFocus(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.sessionStorage.getItem(TAX_COST_MAP_FOCUS_KEY) === "1";
  } catch {
    return false;
  }
}

export function clearTaxCostMapFocus() {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(TAX_COST_MAP_FOCUS_KEY);
  } catch {
    /* ignore storage failures */
  }
}

export function consumeTaxCostMapFocus(): boolean {
  const shouldFocus = hasTaxCostMapFocus();
  if (shouldFocus) clearTaxCostMapFocus();
  return shouldFocus;
}
