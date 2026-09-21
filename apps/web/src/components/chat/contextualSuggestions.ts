/**
 * contextualSuggestions — produce 4-5 chat suggestion chips relevant
 * to the user's current context and conversation phase.
 *
 * Phase 8.1 / Day 4 (2026-05-15) — initial context-aware chips.
 * Phase 9 (2026-06-03) — progressive chips that evolve as the
 * conversation progresses: empty → first exchange → mid-analysis →
 * post-analysis. Added dedicated Opportunities chip set.
 */

import type { PlanAssistantContext } from "@/components/plan/assistantContext";

export type SuggestionChip = {
  label: string;
  message?: string;
  action?: "upload";
};

export type Holding = {
  symbol: string;
  sector?: string;
  weight?: number | null;
};

export type SuggestionContext = {
  screen: "strategy" | "portfolio" | "analysis" | "research" | "opportunities" | "sectors" | "positions" | "ipo" | "updates" | "deploy";
  isDemoSession?: boolean;
  holdings: Holding[];
  currentSymbol?: string | null;
  messageCount?: number;
  completedTools?: Set<string>;
  streaming?: boolean;
  lastToolResults?: Map<string, Record<string, unknown>>;
  planAssistantContext?: PlanAssistantContext | null;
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
      // → whatif_valuation: NL scenario what-if, repriced
      label: "Test a scenario →",
      message: `Run a what-if scenario on ${symbol}: model its single most important catalyst playing out (or tell me you'd like a different one — e.g. an approval, a demand surge, a policy/tariff change), reprice the fair value, and show the new bull case.`,
    },
    {
      // → sensitivity_analysis (tornado)
      label: "Which assumptions matter?",
      message: `Run a sensitivity analysis on ${symbol} — shock revenue growth, margin, and WACC and show me which assumptions move the fair value most.`,
    },
    {
      // → reverse_dcf
      label: "What growth is priced in?",
      message: `What revenue growth is the market pricing into ${symbol} at the current price, and how does that compare to consensus?`,
    },
    {
      // → quick_dcf / compare_my_assumptions
      label: "Test my own assumptions",
      message: `I want to test my own assumptions on ${symbol}. Reprice it with revenue growth and WACC I'll specify, and compare the fair value to your base case.`,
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
      label: "Crash-test all scenarios",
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

/** Chips for the transition flow.
 *
 * The questions here are about the *move*, not about a name — what a mix
 * lived through, what the step down costs, and what the tax bill looks like.
 * Nothing offers to pick a mix, which is the one thing the flow refuses.
 */
function planChips(holdings: Holding[], context?: PlanAssistantContext | null): SuggestionChip[] {
  const largest = holdings[0]?.symbol;
  if (context?.stage === "target") {
    return [
      { label: "Draft my reason", message: "Help me write a concise reason for this policy that will still make sense in two years. Keep it specific to concentration, risk and taxes." },
      { label: "Add a revisit trigger", message: "Suggest specific conditions that would bring me back to this Plan: concentration drift, thesis breaks, tax dates and life changes." },
      { label: "Use 10% name limit", message: "Set a 10% single-company limit in my Plan policy and explain what that changes before route pricing." },
      { label: "Why is policy gated?", message: "Explain why Getting there needs a recorded target policy before Dawo can price the route." },
    ];
  }
  if (context?.stage === "path") {
    return [
      { label: "Which route costs least?", message: "Compare the routes in Getting there. Which one has the lowest explicit cost, and what exposure risk does it keep?" },
      { label: "What lot should wait?", message: "Look at the tax-aware route and tell me which lots or dates matter most before I act." },
      { label: "Why this tax bill?", message: "Explain the largest sources of cost in this transition route: realized gains, wash sale constraints, currency and trading costs." },
      { label: "Try 2 years", message: "Compare doing this over two years versus immediately. What tax relief do I get, and what concentration risk remains?" },
    ];
  }
  if (context?.stage === "tracking") {
    return [
      { label: "What should I watch?", message: "Turn this policy into watch conditions: what portfolio drift, thesis change, tax date or life change should make me revisit it?" },
      { label: "Which dates matter?", message: "Which lot dates and review dates matter most for this plan, and what should I check when they arrive?" },
      { label: "What makes this wrong?", message: "Stress-test my written policy. What facts would make it wrong or outdated?" },
      { label: "Summarize policy", message: "Summarize my Plan policy, route and watch conditions as a concise decision record." },
    ];
  }
  if (context?.stage === "lab") {
    const chips: SuggestionChip[] = [
      { label: "Set 10% name limit", message: "Use the tax-cost map to set a 10% single-company limit, then show what that would cost before I record a policy." },
      { label: "Add 10% gold", message: "In the strategy lab, add 10% gold to the current mix and take it from equity. What changes?" },
      { label: "What happened in 2022?", message: "What did this mix do through the 2022 inflation and rate shock, and why?" },
    ];
    if (largest) {
      chips.push({
        label: `Why so much ${largest}?`,
        message: `Why is ${largest} such a large share of what I hold, and what would moving some of it into the target mix cost me?`,
      });
    }
    return chips;
  }
  const chips: SuggestionChip[] = [
    { label: "Add 10% gold", message: "In the strategy lab, add 10% gold to the current mix and take it from equity. What changes?" },
    { label: "Swap global for US", message: "Replace global equity with US large cap in the lab mix and show me what moves." },
    { label: "Why is my window short?", message: "Why is the backtest window shorter than the histories of most of my holdings?" },
    { label: "What happened in 2022?", message: "What did this mix do through the 2022 inflation and rate shock, and why?" },
  ];
  if (largest) {
    chips.push({
      label: `Why so much ${largest}?`,
      message: `Why is ${largest} such a large share of what I hold?`,
    });
  }
  return chips;
}

function opportunitiesChips(holdings: Holding[]): SuggestionChip[] {
  return [
    {
      label: "Best opportunity for me",
      message: "Which opportunity from the ideas feed best fits my portfolio's gaps? Walk me through why.",
    },
    {
      label: "Explain the top pick",
      message: "Walk me through the #1 ranked opportunity. What's the bull case, bear case, and what would you watch?",
    },
    {
      label: "Fill my sector gaps",
      message: "Show me opportunities in sectors I'm underweight. Rank by conviction.",
    },
    {
      label: "Find dividend plays",
      message: "Find high-quality dividend stocks I don't already own. Piotroski 7 or above, yield over 2%.",
    },
  ];
}

// ─── Deploy-tab chips (the "I have $X — what now?" moment) ──────────
// Framed around the deployment decision — the regime read, the plan, portfolio
// fit, entry timing. Research, not advice: Dawo supplies the case + names; the
// allocation call stays the user's.
function deployChips(holdings: Holding[]): SuggestionChip[] {
  const sector = biggestSector(holdings);
  const out: SuggestionChip[] = [
    {
      label: "Where to lean now?",
      message: "I've got cash to put to work. Which sectors and factors does the current market regime favor right now, and where should I be cautious? Keep it grounded in the regime read.",
    },
    {
      label: "Build a deployment plan",
      message: "Build me a deployment plan for new capital — screen for high-quality names in the sectors the regime favors, size them by conviction, and show your work. Research, not advice — the call is mine.",
    },
  ];
  if (sector) {
    out.push({
      label: `Diversify out of ${sector}`,
      message: `My portfolio leans heavily into ${sector}. If I'm adding new capital, which underweight sectors should it fill to cut that concentration without selling — and what quality names fit?`,
    });
  } else {
    out.push({
      label: "Fill my sector gaps",
      message: "If I'm adding new capital, which underweight sectors should it fill to improve diversification? Suggest quality names that fit.",
    });
  }
  out.push({
    label: "Now or phase in?",
    message: "Given current valuations and the regime, should I deploy all at once or phase in over several tranches? Walk me through the trade-off.",
  });
  return out;
}

// ─── IPO-tab chips ──────────────────────────────────────────────────
// Each message routes to a focused IPO tool (ipo_calendar / ipo_prospectus_risks
// / ipo_verdict / ipo_lockup).
function ipoChips(): SuggestionChip[] {
  return [
    {
      // → ipo_calendar (upcoming)
      label: "IPO calendar",
      message: "What IPOs are coming up in the next few weeks? Show the calendar with price ranges, expected proceeds, and sectors.",
    },
    {
      // → ipo_prospectus_risks
      label: "Scan an S-1's risks",
      message: "Scan the S-1 for an IPO I'll name and pull out the most serious risk factors — concentration, dilution, governance, and cash runway.",
    },
    {
      // → ipo_verdict (carries valuation_vs_peers)
      label: "Is this IPO fairly priced?",
      message: "Give me your IPO verdict on a ticker I'll name — is it fairly priced? Compare its implied valuation to peers and call it cheap, fair, or expensive.",
    },
    {
      // → ipo_lockup
      label: "Lockup expiry risk",
      message: "When does the lockup expire on an IPO I'll name, and how much does the float expand? Flag the selling-pressure risk.",
    },
    {
      // → ipo_calendar (recent)
      label: "Recent IPO performance",
      message: "Which IPOs priced in the last 90 days, and how are they trading versus their offer price?",
    },
  ];
}

// ─── Workflow stage detection ──────────────────────────────────────

const _STAGE_TOOLS: [string, string[]][] = [
  ["sizing", ["position_sizing", "portfolio_what_if"]],
  ["risks", ["stress_test", "monte_carlo_simulation", "historical_scenario_replay"]],
  ["deep_dive", ["get_la_verdict", "valuation_deep_dive", "peer_comparison", "compare_symbols", "forensic_check"]],
  ["idea_generation", ["natural_language_screen", "get_opportunities", "estimate_momentum"]],
  ["strategy", ["portfolio_summary", "factor_attribution", "concentration_analysis"]],
];

function detectCurrentStage(completedTools: Set<string>): string {
  for (const [stage, tools] of _STAGE_TOOLS) {
    if (tools.some((t) => completedTools.has(t))) return stage;
  }
  return "strategy";
}

// ─── Post-analysis "what next" chips (stage-aware) ────────────────

function postAnalysisChips(
  completedTools: Set<string>,
  holdings: Holding[],
  lastToolResults?: Map<string, Record<string, unknown>>,
): SuggestionChip[] {
  const stage = detectCurrentStage(completedTools);

  if (stage === "strategy") {
    const conc = lastToolResults?.get("concentration_analysis") as Record<string, unknown> | undefined;
    const concData = conc?.concentration as Record<string, unknown> | undefined;
    const topPos = concData?.top_position as Record<string, unknown> | undefined;
    const w = Number(topPos?.weight ?? 0);
    const sym = String(topPos?.symbol ?? "");
    const out: SuggestionChip[] = [];
    if (w > 0.20 && sym) {
      out.push({
        label: `Stress-test ${sym}`,
        message: `Stress-test a 30% drop in ${sym} — it's ${(w * 100).toFixed(0)}% of my portfolio. How bad could it get?`,
      });
    }
    out.push({
      label: "Find opportunities",
      message: "Based on my portfolio's gaps, screen for the best opportunities to improve it.",
    });
    out.push({
      label: "Deep dive on weakest holding",
      message: "Which of my holdings rates weakest on quality + valuation? Deep dive on it.",
    });
    return out.slice(0, 4);
  }

  if (stage === "idea_generation") {
    return [
      { label: "Deep dive on top pick", message: "Deep dive on the top result — fundamentals, valuation, and competitive position. Does the thesis hold up?" },
      { label: "Compare the finalists", message: "Compare the top candidates head to head across quality, valuation, and momentum." },
    ];
  }

  if (stage === "deep_dive") {
    return [
      { label: "Stress-test the downside", message: "Now stress-test the downside — what happens in a bear scenario? Run stress tests and Monte Carlo." },
      { label: "Check accounting quality", message: "Run forensic checks on this stock. Any red flags in the accounting?" },
      { label: "Compare to peers", message: "How does this stock compare to its closest peers on valuation and quality?" },
    ];
  }

  if (stage === "risks") {
    return [
      { label: "Play devil's advocate", message: "What's the contrarian case? Play devil's advocate — try to kill this idea." },
      { label: "What breaks the thesis?", message: "What specific events or data would flip this thesis? Be specific about triggers to watch." },
    ];
  }

  if (stage === "sizing") {
    return [
      { label: "Bottom line", message: "Give me the bottom line — summarize everything and set watch triggers for what to monitor." },
      { label: "Stress-test the new allocation", message: "Stress-test the adjusted portfolio. Does the risk profile still look acceptable?" },
    ];
  }

  // Fallback: generic "what next" chips for stages not covered above
  const out: SuggestionChip[] = [];
  if (!completedTools.has("stress_test") && !completedTools.has("monte_carlo_simulation")) {
    out.push({
      label: "Crash-test my portfolio",
      message: "Now crash-test my portfolio — run stress tests and Monte Carlo simulation. What's my worst case?",
    });
  }
  if (!completedTools.has("natural_language_screen")) {
    out.push({
      label: "Find stocks to add",
      message: "Based on what you just found, screen for stocks that would improve my portfolio. Rank by fit.",
    });
  }
  out.push({
    label: "What else should I know?",
    message: "What else should I be paying attention to that we haven't covered? Any blind spots?",
  });
  return out.slice(0, 4);
}

// ─── Public entry ──────────────────────────────────────────────────

export function contextualSuggestions(ctx: SuggestionContext): SuggestionChip[] {
  const mc = ctx.messageCount ?? 0;
  const tools = ctx.completedTools ?? new Set<string>();

  // Mid-analysis: streaming or tools running — hide static chips entirely,
  // let [SUGGEST:] from LLM take over
  if (ctx.streaming && mc > 0) {
    return [];
  }

  // Symbol-context overrides screen
  if (ctx.currentSymbol) {
    return symbolChips(ctx.currentSymbol);
  }

  const holdings = Array.isArray(ctx.holdings) ? ctx.holdings : [];

  // Per-view chips take priority — show each tab its OWN prompts. This now
  // applies in demo too: previously demo short-circuited to the generic
  // DEMO_CHIPS on every tab, so Ideas / Sectors / Positions all showed the same
  // portfolio-focused set. The sample portfolio populates `holdings`, so the
  // tab-specific chips work fine in demo.
  if (ctx.screen === "ipo") return ipoChips();
  if (ctx.screen === "sectors") return sectorChips();
  if (ctx.screen === "positions") return positionsChips(holdings);
  if (ctx.screen === "strategy") return planChips(holdings, ctx.planAssistantContext);
  if (ctx.screen === "opportunities") return opportunitiesChips(holdings);
  if (ctx.screen === "deploy") return deployChips(holdings);
  if (ctx.screen === "updates") return updatesChips(holdings);

  // Post-analysis: tools have run and we're on portfolio/analysis — show "what next"
  if (tools.size > 0 && !ctx.streaming && mc > 2) {
    return postAnalysisChips(tools, holdings, ctx.lastToolResults);
  }

  // Portfolio tab: holdings-derived chips for everyone, demo included — the
  // sample portfolio behaves like a real one, so demo gets the same per-tab
  // experience as a signed-in session (just with a slim sample banner).
  if (ctx.screen === "portfolio") return portfolioChips(holdings);
  if (ctx.screen === "analysis") return analysisChips(holdings);
  if (ctx.screen === "research") return researchChips(holdings);

  return ctx.isDemoSession ? DEMO_CHIPS : portfolioChips(holdings);
}

// ─── Positions-specific chips ────────────────────────────────────

function positionsChips(holdings: Holding[]): SuggestionChip[] {
  const top = topHoldingsByWeight(holdings, 1)[0];
  const out: SuggestionChip[] = [];

  if (top) {
    out.push({
      label: `Deep dive on ${top.symbol}`,
      message: `Deep dive on ${top.symbol} — my largest holding at ${((top.weight ?? 0) * 100).toFixed(1)}%. Is the position justified?`,
    });
  }

  out.push(
    {
      label: "Which position is weakest?",
      message: "Which of my positions has the weakest outlook right now? Consider valuation, momentum, and quality. Rank them.",
    },
    {
      label: "Concentration impact of rebalancing?",
      message: "If I wanted to rebalance my portfolio, what changes would the math suggest? Show me the concentration impact.",
    },
    {
      label: "Tax-loss opportunities",
      message: "Are any of my positions at a loss that I could harvest for tax purposes? Show unrealized losses ranked by size.",
    },
  );

  return out.slice(0, 4);
}

// ─── Today / Updates-specific chips ──────────────────────────────
// The Today tab is about the day's updates — frame the chat around what
// changed, what to act on, thesis pressure, and the market, not the generic
// portfolio diagnostic the Portfolio tab already covers.
function updatesChips(holdings: Holding[]): SuggestionChip[] {
  const out: SuggestionChip[] = [
    {
      label: "What changed today?",
      message: "Catch me up on what changed across my holdings today — earnings, ratings, filings, and big price moves. Lead with what actually matters and skip the noise.",
    },
    {
      label: "Anything I should act on?",
      message: "Across today's updates on my portfolio, is there anything that actually warrants action versus just noise? Rank by importance and explain why.",
    },
    {
      label: "Any thesis at risk?",
      message: "Which of my holdings' theses are under pressure right now, and what's the specific trigger? Tell me what would confirm or break each one.",
    },
    {
      label: "What's moving the market?",
      message: "What's driving the broad market today — indices, sectors, rates, risk appetite — and does any of it affect my portfolio?",
    },
  ];
  const top = topHoldingsByWeight(holdings, 1)[0];
  if (top) {
    out.push({
      label: `Latest on ${top.symbol}`,
      message: `What's the latest on ${top.symbol}, my biggest holding — any news, rating changes, or events today, and does it change the thesis?`,
    });
  } else {
    out.push({
      label: "An idea worth a look",
      message: "Show me today's most relevant new opportunity for my portfolio. Why does it fit, and what's the bull and bear case?",
    });
  }
  return out.slice(0, 5);
}

// ─── Sector-specific chips ───────────────────────────────────────

function sectorChips(): SuggestionChip[] {
  return [
    {
      label: "Best sector right now?",
      message: "Which sector has the strongest outlook right now? Consider valuation, earnings momentum, and macro positioning.",
    },
    {
      label: "Sector rotation signals",
      message: "Are there any sector rotation signals? Which sectors are gaining momentum and which are losing it?",
    },
    {
      label: "My sector exposure",
      message: "How is my portfolio positioned across sectors? Am I overweight or underweight anywhere that matters?",
    },
    {
      label: "Macro impact on sectors",
      message: "How would rising rates / slowing growth / inflation affect each sector? Map the macro risks to my holdings.",
    },
    {
      // → sector_whatif
      label: "Reprice a sector under a scenario",
      message: "Apply a macro scenario across a sector's top names and show which move most — e.g. financials if rates rise 200bp, or semiconductors if a demand drop hits. Tell me the sector and the scenario.",
    },
  ];
}
