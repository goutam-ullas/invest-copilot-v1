/**
 * Hash-based route parser for AppLayout.
 *
 * Supported hash forms:
 *   `#portfolio`            → { screen: "portfolio" }
 *   `#analysis`             → { screen: "portfolio" }  (legacy alias)
 *   `#research`             → { screen: "opportunities" }  (legacy alias)
 *   `#research/stocks`      → { screen: "opportunities", researchTab: "stocks" }
 *   `#watch`                → { screen: "strategy" }  (legacy alias for Decisions > Monitor)
 *   `#decisions/monitor`    → { screen: "strategy" }
 *   `#review`               → { screen: "strategy" }
 *   `#strategy`             → { screen: "strategy" }  (decision deep link)
 *   `#tax-cost-map`         → { screen: "strategy" }  (Plan opens focused map)
 *   `#deploy`               → { screen: "strategy" }  (legacy alias; deploy planner hidden)
 *   `#symbol/AAPL`          → { symbol: "AAPL" }
 *   `` (empty) / anything   → { screen: "portfolio" }
 *
 * The parser is kept pure + testable. AppLayout imports it and converts the
 * result into React state. Symbol tickers are uppercased for canonical form.
 */

export type Screen = "strategy" | "updates" | "portfolio" | "analysis" | "research" | "opportunities" | "deploy";

/** Sub-tab inside the Research screen. `null` = default (Stocks). */
export type ResearchTab = "stocks" | "themes" | "ipo" | "sectors" | "macro" | "saved" | "watchlist";

export type HashState = {
  screen: Screen | null;
  symbol: string | null;
  /** Set when the hash carries a research sub-tab segment
   *  (`#research/macro`). Otherwise null. */
  researchTab?: ResearchTab | null;
  /** Set for `#compare/NVDA,AMD` — the head-to-head compare route.
   *  Otherwise null/absent. */
  compare?: string[] | null;
};

export const SYMBOL_HASH_PREFIX = "symbol/";
export const COMPARE_HASH_PREFIX = "compare/";
export const TAX_COST_MAP_HASH = "tax-cost-map";

/**
 * Parse an arbitrary hash string (with or without leading `#`) into a
 * `HashState`.
 *
 * Return contract (Phase 7.32 refined):
 *  - Empty hash  → `{ screen: "portfolio", symbol: null }` — initial-load
 *    fallback, keeps the app landing on the portfolio screen.
 *  - Known hash (`symbol/…`, `analysis`, `research`, `strategy`, `portfolio`)
 *    → the matching state.
 *  - **Unknown non-empty hash** (e.g. `cite-3-ADBE` from CitedProse, or
 *    any future in-page anchor) → `{ screen: null, symbol: null }`, a
 *    signal to callers that the hash is unroutable. `AppLayout`'s
 *    hashchange listener treats this as a no-op (preserves current view).
 *    The older behaviour (falling through to `portfolio`) would close
 *    the symbol overlay on every footnote click.
 *
 * `screenFromHash()` absorbs the `null` via its existing `?? "portfolio"`
 * fallback, so the public API is unchanged for current callers.
 *
 * When called without an argument in the browser, reads from
 * `window.location.hash`. In SSR contexts with no window, returns the
 * portfolio default.
 */
export function parseHash(raw?: string): HashState {
  let h: string;
  if (raw != null) {
    h = raw.startsWith("#") ? raw.slice(1) : raw;
  } else if (typeof window === "undefined") {
    return { screen: "portfolio", symbol: null };
  } else {
    h = window.location.hash.replace("#", "");
  }

  if (h === "") {
    return { screen: "portfolio", symbol: null };
  }
  if (h.startsWith(SYMBOL_HASH_PREFIX)) {
    // Accept `symbol/NVDA` OR `symbol/NVDA/<tab>` — the trailing tab
    // segment is consumed by useHashTab in the symbol-detail page so
    // tab switches don't clobber the symbol context (Phase 7.X bug).
    // Anything after the second slash is ignored at this layer.
    const rest = h.slice(SYMBOL_HASH_PREFIX.length).trim();
    const [symRaw] = rest.split("/", 1);
    const sym = (symRaw || "").trim().toUpperCase();
    return { screen: null, symbol: sym || null };
  }
  if (h.startsWith(COMPARE_HASH_PREFIX)) {
    // `compare/NVDA,AMD` (or `compare/NVDA,AMD,GOOGL`) → the head-to-head
    // compare overlay. Dedupe + uppercase; need ≥2 to be routable.
    const rest = h.slice(COMPARE_HASH_PREFIX.length).split("/", 1)[0];
    const syms = Array.from(new Set(
      rest.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean),
    ));
    if (syms.length >= 2) {
      return { screen: null, symbol: null, compare: syms.slice(0, 8) };
    }
    return { screen: null, symbol: null };
  }
  // The tab's label went Plan → Strategy (2026-08-24) → Plan (2026-08-26).
  // Both hashes resolve throughout, because renaming a label is not a reason
  // to break a URL somebody may already have open — and this one has now been
  // renamed twice, which is the argument for accepting both rather than
  // chasing whichever is current.
  if (h === "review" || h === "strategy" || h === "plan" || h === "decisions/monitor" || h === "strategy/monitor" || h === TAX_COST_MAP_HASH || h === "deploy") {
    return { screen: "strategy", symbol: null, researchTab: null };
  }
  if (h === "markets") {
    return { screen: "opportunities", symbol: null, researchTab: "macro" };
  }
  if (h === "watch") {
    return { screen: "strategy", symbol: null, researchTab: null };
  }
  if (h === "portfolio" || h === "opportunities" || h === "updates") {
    // 2026-06-14 — `#updates` restored as a real route (the de-gamified
    // "Today" surface). It was aliased to #portfolio while the streak/
    // movers framing was being reworked.
    // 2026-06-27 — `#markets` = the Macro Desk READ front page (house macro
    // view + regime sector playbook + sectors + collapsed indicators).
    return { screen: h as Screen, symbol: null, researchTab: null };
  }
  // 2026-05-31 — Research tab retired. `#research` aliases to Opportunities
  // (its ideas feed duplicated Opportunities; holdings-with-verdict lives in
  // the Portfolio holdings table; Watchlist + Macro folded into Opportunities).
  if (h === "research") {
    return { screen: "opportunities", symbol: null, researchTab: null };
  }
  // 2026-05-19 — Portfolio + Analysis merged. `#analysis` is a legacy
  // alias for `#portfolio`.
  if (h === "analysis") {
    return { screen: "portfolio", symbol: null, researchTab: null };
  }
  // `research/<tab>` routes to the Research screen with the matching segment
  // selected. `watchlist` is a legacy spelling for Saved.
  if (h.startsWith("research/")) {
    const sub = h.slice("research/".length).split("/", 1)[0].toLowerCase().trim();
    const normalized = sub === "watchlist" ? "watchlist" : sub;
    const tab: ResearchTab | null =
      normalized === "stocks" ||
      normalized === "themes" ||
      normalized === "ipo" ||
      normalized === "sectors" ||
      normalized === "macro" ||
      normalized === "saved" ||
      normalized === "watchlist"
        ? (normalized as ResearchTab)
        : null;
    return { screen: "opportunities", symbol: null, researchTab: tab };
  }
  // Unknown non-empty hash — caller decides whether to fall back or
  // treat it as a no-op. AppLayout's onHash listener uses this as a
  // signal to leave view state untouched (so in-page anchors like
  // `#cite-3-ADBE` don't unmount the symbol overlay).
  return { screen: null, symbol: null };
}

/** Convenience: just the screen, with "portfolio" fallback for symbol hashes. */
export function screenFromHash(raw?: string): Screen {
  const { screen } = parseHash(raw);
  return screen ?? "portfolio";
}

/** Convenience: just the symbol, or null. */
export function symbolFromHash(raw?: string): string | null {
  return parseHash(raw).symbol;
}

/** Build the hash fragment for a symbol detail route (without leading #). */
export function buildSymbolHash(symbol: string): string {
  return `${SYMBOL_HASH_PREFIX}${symbol.trim().toUpperCase()}`;
}

/** Build the hash fragment for a head-to-head compare route (without #). */
export function buildCompareHash(symbols: string[]): string {
  const syms = Array.from(new Set(
    (symbols || []).map((s) => (s || "").trim().toUpperCase()).filter(Boolean),
  )).slice(0, 8);
  return `${COMPARE_HASH_PREFIX}${syms.join(",")}`;
}
