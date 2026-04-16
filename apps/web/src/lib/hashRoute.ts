/**
 * Hash-based route parser for AppLayout.
 *
 * Supported hash forms:
 *   `#portfolio`            → { screen: "portfolio" }
 *   `#analysis`             → { screen: "analysis" }
 *   `#research`             → { screen: "research" }
 *   `#strategy`             → { screen: "analysis" }  (legacy alias)
 *   `#symbol/AAPL`          → { symbol: "AAPL" }
 *   `` (empty) / anything   → { screen: "portfolio" }
 *
 * The parser is kept pure + testable. AppLayout imports it and converts the
 * result into React state. Symbol tickers are uppercased for canonical form.
 */

export type Screen = "portfolio" | "analysis" | "research";

export type HashState = {
  screen: Screen | null;
  symbol: string | null;
};

export const SYMBOL_HASH_PREFIX = "symbol/";

/**
 * Parse an arbitrary hash string (with or without leading `#`) into a
 * `HashState`. Returns `screen: "portfolio"` for unknown/empty hashes so the
 * app has a safe fallback.
 *
 * When called without an argument in the browser, reads from
 * `window.location.hash`. In SSR contexts with no window, returns the default.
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

  if (h.startsWith(SYMBOL_HASH_PREFIX)) {
    const sym = h.slice(SYMBOL_HASH_PREFIX.length).trim().toUpperCase();
    return { screen: null, symbol: sym || null };
  }
  if (h === "analysis" || h === "research") {
    return { screen: h as Screen, symbol: null };
  }
  if (h === "strategy") {
    return { screen: "analysis", symbol: null };
  }
  return { screen: "portfolio", symbol: null };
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
