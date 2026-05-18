/**
 * contextualSuggestions — produce 4-6 chat suggestion chips relevant
 * to the user's current context.
 *
 * Phase 8.1 / Day 4 (2026-05-15). Replaces the static
 * `QUICK_ACTIONS[Screen]` map with chips whose PROMPTS interpolate
 * real entities from the user's portfolio + currently-viewed artifact:
 *
 *   - "What if {biggestSector} drops 30%?"  uses the real biggest sector
 *   - "Compare {top3.join(', ')}"            uses the user's real top 3
 *   - "Deep dive on {currentSymbol}"        uses the symbol they're viewing
 *   - etc.
 *
 * Pure helper — no React, no side effects. Inputs are plain data;
 * output is a list of chips the caller renders.
 */

export type SuggestionChip = {
  label: string;
  /** The natural-language prompt sent to chat on click. Omit `message`
   *  for action chips (e.g. the upload-portfolio chip). */
  message?: string;
  /** Reserved for non-chat actions (currently only "upload"). */
  action?: "upload";
};

export type Holding = {
  symbol: string;
  sector?: string;
  weight?: number | null;
};

export type SuggestionContext = {
  /** "portfolio" / "analysis" / "research" */
  screen: "portfolio" | "analysis" | "research";
  /** Demo sessions get a fixed sample-portfolio chip slate (no real
   *  context to interpolate from). */
  isDemoSession?: boolean;
  /** Holdings with weights (decimal, e.g. 0.12 for 12%). Used to
   *  derive biggest sector + top holdings. */
  holdings: Holding[];
  /** Symbol the user is currently viewing on a research panel, if any.
   *  When present, the chip set pivots to symbol-specific prompts. */
  currentSymbol?: string | null;
};

// ─── Demo chips — sample portfolio, no real entities ────────────────
const DEMO_CHIPS: SuggestionChip[] = [
  { label: "Review this portfolio", message: "Give me a quick review of this sample portfolio. What stands out?" },
  { label: "Biggest risk?", message: "What is the single biggest risk in this portfolio?" },
  { label: "Stress test: tech crash", message: "What happens to this portfolio if tech stocks drop 30%?" },
  { label: "Missing sectors?", message: "What sectors is this portfolio missing? Suggest quality stocks to fill the gaps." },
];

// ─── Helpers ────────────────────────────────────────────────────────

function topHoldingsByWeight(holdings: Holding[], n: number): Holding[] {
  return [...holdings]
    .filter((h) => h.symbol && (h.weight ?? 0) > 0)
    .sort((a, b) => (b.weight ?? 0) - (a.weight ?? 0))
    .slice(0, n);
}

function biggestSector(holdings: Holding[]): string | null {
  const map = new Map<string, number>();
  for (const h of holdings) {
    if (!h.sector) continue;
    const w = h.weight ?? 0;
    if (w <= 0) continue;
    map.set(h.sector, (map.get(h.sector) ?? 0) + w);
  }
  if (map.size === 0) return null;
  let bestSector: string | null = null;
  let bestWeight = -Infinity;
  for (const [sector, w] of map.entries()) {
    if (w > bestWeight) {
      bestWeight = w;
      bestSector = sector;
    }
  }
  return bestSector;
}

// ─── Per-context chip builders ──────────────────────────────────────

function symbolChips(symbol: string): SuggestionChip[] {
  return [
    {
      label: `Deep dive on ${symbol}`,
      message: `Deep dive on ${symbol}. Is the valuation justified, what's the bear case, and what would break the thesis?`,
    },
    {
      label: `Compare ${symbol} to peers`,
      message: `Compare ${symbol} to its 2-3 closest peers across quality, valuation, and momentum. Which is the best risk-adjusted bet?`,
    },
    {
      label: `Forensic flags on ${symbol}`,
      message: `Run forensic checks on ${symbol}. Flag any concerning Beneish, Piotroski, or Altman scores plus quality-of-earnings issues.`,
    },
    {
      label: "What would change this view?",
      message: `For ${symbol}, what would need to change in the data for the view to flip? Be specific about which signals to watch.`,
    },
  ];
}

function portfolioChips(holdings: Holding[]): SuggestionChip[] {
  const top3 = topHoldingsByWeight(holdings, 3);
  const sector = biggestSector(holdings);

  const out: SuggestionChip[] = [
    {
      label: "Diagnose my portfolio",
      message:
        "Walk me through the diagnostic snapshot of my portfolio — concentration, factor tilts, missing sectors, risk-adjusted return. Then walk through the 3 most informative observations and the tradeoffs each implies.",
    },
    {
      label: "Top 3 risks",
      message:
        "What are the top 3 risks in my portfolio right now? For each, give me the specific number and explain what it implies.",
    },
  ];

  if (sector) {
    out.push({
      label: `What if ${sector} drops 30%?`,
      message: `Stress test my portfolio against a 30% drop in ${sector}. Show worst-hit positions, total $ impact, and sector-mix change after the drop.`,
    });
  } else {
    out.push({
      label: "Stress test all scenarios",
      message: "Run all stress test scenarios on my portfolio (2020 COVID, 2008 crisis, rate shock, tech crash). What's my worst case?",
    });
  }

  if (top3.length >= 2) {
    const sym = top3.map((h) => h.symbol).join(", ");
    out.push({
      label: `Compare my top ${top3.length}`,
      message: `Compare my top ${top3.length} holdings (${sym}) across quality, valuation, and momentum. Which is the strongest, which is the weakest?`,
    });
  }

  out.push({
    label: "Analyze a $50k addition",
    message:
      "Analyze how a $50k addition could be allocated given my current portfolio. Walk through what the math implies for missing sectors, factor tilts, and risk-adjusted return — the decision is mine.",
  });

  return out.slice(0, 5);
}

function analysisChips(holdings: Holding[]): SuggestionChip[] {
  const top = topHoldingsByWeight(holdings, 1)[0];
  const out: SuggestionChip[] = [
    {
      label: "Full portfolio review",
      message:
        "Give me a comprehensive portfolio review. Lead with the single most important diagnostic finding, then a ranked list of 5 observations worth understanding, with the data behind each.",
    },
  ];

  if (top) {
    out.push({
      label: `Analyze ${top.symbol} at lower weight`,
      message: `What would happen analytically if ${top.symbol} were 10% of my portfolio instead of ${((top.weight ?? 0) * 100).toFixed(1)}%? Show concentration change, P&L sensitivity, and which other holdings the math would interact with.`,
    });
  } else {
    out.push({
      label: "Analyze a rebalance",
      message: "Analytically, what would change if my top 2 holdings were 15% each instead of their current weights, with the freed weight spread proportionally across smaller positions? Show before and after.",
    });
  }

  out.push(
    {
      label: "Monte Carlo: next 12 months",
      message: "Run a Monte Carlo simulation on my portfolio for the next 12 months. Show the probability cone and the chance of a >10% drawdown.",
    },
    {
      label: "Stress test all scenarios",
      message: "Run all stress test scenarios on my portfolio (2020 COVID, 2008 crisis, rate shock, tech crash). What's my worst case?",
    },
    {
      label: "Find new stocks",
      message: "Screen for quality stocks in sectors I'm under-exposed to. Show top 5 candidates per missing sector with Piotroski + valuation.",
    },
  );

  return out.slice(0, 5);
}

function researchChips(holdings: Holding[]): SuggestionChip[] {
  const top3 = topHoldingsByWeight(holdings, 3);
  const out: SuggestionChip[] = [];

  if (top3.length >= 2) {
    const sym = top3.map((h) => h.symbol).join(", ");
    out.push({
      label: "Compare my top holdings",
      message: `Compare my top ${top3.length} holdings (${sym}) head to head — valuation, quality, momentum. Which is the strongest?`,
    });
  }

  out.push(
    {
      label: "Quality red flags?",
      message: "Run forensic checks on all my holdings. Flag any concerning Beneish, Piotroski, or Altman scores. Rank by severity.",
    },
    {
      label: "Best opportunity?",
      message: "Which stock in my portfolio has the most upside given valuation, consensus estimates, and momentum? Walk through your reasoning.",
    },
    {
      label: "Weakest positions",
      message: "Which positions in my portfolio rate weakest on quality + valuation? Give me a ranked list with one reason per position.",
    },
    {
      label: "Find similar stocks",
      message: "Find 5 stocks similar to my best-performing holdings but trading at lower multiples. Use quality screens (Piotroski ≥7) to filter.",
    },
  );

  return out.slice(0, 5);
}

// ─── Public entry ──────────────────────────────────────────────────

export function contextualSuggestions(ctx: SuggestionContext): SuggestionChip[] {
  if (ctx.isDemoSession) return DEMO_CHIPS;

  // Symbol-context overrides screen — when the user is staring at a
  // research panel, the chips should pivot to that symbol.
  if (ctx.currentSymbol) {
    return symbolChips(ctx.currentSymbol);
  }

  const holdings = Array.isArray(ctx.holdings) ? ctx.holdings : [];

  if (ctx.screen === "portfolio") return portfolioChips(holdings);
  if (ctx.screen === "analysis") return analysisChips(holdings);
  if (ctx.screen === "research") return researchChips(holdings);

  return portfolioChips(holdings);
}
