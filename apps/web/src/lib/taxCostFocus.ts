"use client";

export const TAX_COST_MAP_FOCUS_KEY = "dawo_focus_tax_cost_map";
export const TAX_COST_MAP_SELECTOR = "[data-tax-cost-map]";

export function requestTaxCostMapFocus() {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(TAX_COST_MAP_FOCUS_KEY, "1");
  } catch {
    /* ignore storage failures */
  }
}

export function consumeTaxCostMapFocus(): boolean {
  if (typeof window === "undefined") return false;
  try {
    const shouldFocus = window.sessionStorage.getItem(TAX_COST_MAP_FOCUS_KEY) === "1";
    if (shouldFocus) window.sessionStorage.removeItem(TAX_COST_MAP_FOCUS_KEY);
    return shouldFocus;
  } catch {
    return false;
  }
}
