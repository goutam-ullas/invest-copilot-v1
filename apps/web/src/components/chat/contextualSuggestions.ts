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
import type { ReviewAssistantContext } from "@/lib/reviewAssistantContext";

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
  screen: "strategy" | "portfolio" | "analysis" | "research" | "opportunities" | "saved" | "sectors" | "positions" | "ipo" | "updates" | "deploy";
  isDemoSession?: boolean;
  holdings: Holding[];
  currentSymbol?: string | null;
  messageCount?: number;
  completedTools?: Set<string>;
  streaming?: boolean;
  lastToolResults?: Map<string, Record<string, unknown>>;
  planAssistantContext?: PlanAssistantContext | null;
  reviewAssistantContext?: ReviewAssistantContext | null;
};

// ─── Demo chips — sample portfolio, no real entities ────────────────
const DEMO_CHIPS: SuggestionChip[] = [
  { label: "Review this portfolio", message: "Give me a quick review of this sample portfolio. What stands out?" },
  { label: "Biggest risk?", message: "What is the single biggest risk in this portfolio?" },
  { label: "Stress test: tech crash", message: "What happens to this portfolio if tech stocks drop 30%?" },
  { label: "Hidden exposure?", message: "Where is this portfolio more exposed than it looks: single names, sectors, factors, or funds?" },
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
      message: `Compare my top ${top3.length} holdings (${sym}) across quality, valuation, evidence strength, and concentration impact. What is fragile in each case?`,
    });
  }

  out.push({
    label: "What would cash change?",
    message:
      "If I added $50k as cash first, what would change in concentration, sector mix, factor tilt, and risk before I decide where it belongs?",
  });

  return out.slice(0, 5);
}

function analysisChips(holdings: Holding[]): SuggestionChip[] {
  const top = topHoldingsByWeight(holdings, 1)[0];
  const out: SuggestionChip[] = [
    {
      label: "Full portfolio review",
      message:
        "Give me a comprehensive portfolio review. Lead with the single most important diagnostic finding, then the 5 observations worth understanding, with the data behind each.",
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
      label: "Set watch conditions",
      message: "Turn the biggest risks in this review into watch conditions: drift bands, thesis breaks, tax dates and portfolio changes.",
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
      message: `Compare my top ${top3.length} holdings (${sym}) head to head: valuation, quality, evidence strength, and what each would make me watch.`,
    });
  }

  out.push(
    {
      label: "Quality red flags?",
      message: "Run forensic checks on all my holdings. Flag concerning Beneish, Piotroski, or Altman scores and explain why they matter for large positions.",
    },
    {
      label: "Most demanding price?",
      message: "Which holding asks the most from the future price: growth, margins, or multiple? Show the evidence behind that demand.",
    },
    {
      label: "Weak evidence?",
      message: "Which holdings have the weakest evidence behind the current thesis? Give one concrete reason per position.",
    },
    {
      label: "What should I watch?",
      message: "For my largest holdings, name the specific print or event that would make me revisit the thesis.",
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
  const decisionSymbol = context?.symbol || largest;
  const target = context?.targetWeight != null ? `${(context.targetWeight * 100).toFixed(0)}%` : "the target I chose";
  const decisionContext = decisionSymbol ? ` for ${decisionSymbol}` : "";
  if (context?.stage === "target") {
    return [
      { label: "Check this target", message: `Stress-test ${target}${decisionContext} before route pricing. Show the change in dollars, single-name drawdown, related exposure and estimated tax.` },
      { label: "Use 10% name limit", message: `Set a 10% single-company limit${decisionContext} as a route input and explain what that changes before pricing.` },
      { label: "Why target first?", message: "Explain why Dawo needs a saved target before it can price the route." },
      { label: "What comes after route?", message: "After I price the route, what should I write down in Save & watch so the decision is useful later?" },
    ];
  }
  if (context?.stage === "path") {
    return [
      { label: "Which route costs least?", message: `Compare the routes${decisionContext} to reach ${target}. Which has the lowest explicit cost, and what exposure risk does it keep?` },
      { label: "What lot should wait?", message: "Look at the tax-aware route and tell me which lots or dates matter most before I act." },
      { label: "Why this tax bill?", message: "Explain the largest sources of cost in this transition route: realized gains, wash sale constraints, currency and trading costs." },
      { label: "Try 2 years", message: "Compare doing this over two years versus immediately. What tax relief do I get, and what concentration risk remains?" },
    ];
  }
  if (context?.stage === "tracking") {
    return [
      { label: "What should I watch?", message: `Turn this ${decisionSymbol ? `${decisionSymbol} ` : ""}decision into watch conditions: what portfolio drift, thesis change, evidence print or tax date should make me revisit it?` },
      { label: "Which dates matter?", message: "Which lot dates and review dates matter most for this decision, and what should I check when they arrive?" },
      { label: "What makes this wrong?", message: "Stress-test my written policy. What facts would make it wrong or outdated?" },
      { label: "Summarize policy", message: `Summarize my ${decisionSymbol ? `${decisionSymbol} ` : ""}target, route, evidence and watch conditions as a concise decision record.` },
    ];
  }
  if (context?.stage === "lab") {
    const chips: SuggestionChip[] = [
      { label: "Set 10% name limit", message: "Use the tax-cost map to set a 10% single-company limit, then show what that would cost before I save the decision." },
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

function decisionQuestionChips(context: PlanAssistantContext): SuggestionChip[] {
  const symbol = context.symbol?.toUpperCase() ?? "this position";
  const target = context.targetWeight != null
    ? `${(context.targetWeight * 100).toFixed(0)}%`
    : "my selected target";
  const waitDays = context.tax?.waitDays;
  const waitingQuestion = waitDays != null && waitDays > 0
    ? `What am I risking by waiting ${Math.round(waitDays)} days?`
    : "What am I risking by waiting?";
  const chips: SuggestionChip[] = [
    {
      label: "Does this reduce risk?",
      message: `Does moving ${symbol} to ${target} meaningfully reduce my portfolio risk? Lead with the conclusion, show the before-and-after arithmetic, cite the portfolio and research evidence already in this decision, name missing data, and tell me the next useful check.`,
    },
    {
      label: "Which assumption is weakest?",
      message: `Which assumption behind my ${symbol} decision is weakest? Use the research and saved decision, distinguish evidence from inference, and do not invent a missing figure.`,
    },
    {
      label: "What could replace it?",
      message: `Which existing, evidence-backed position could replace this exposure without recreating the same portfolio bet? Consider only existing holdings this decision already identifies as candidates; if none qualify, say that the replacement is still undecided.`,
    },
    {
      label: waitingQuestion,
      message: `${waitingQuestion} Compare any tax benefit with the concentration and evidence risk retained during the wait. Use only known lot timing; do not assume a tax date or cost.`,
    },
  ];
  if (context.hasRecord) {
    chips.unshift({
      label: "What changed since I decided?",
      message: `What changed since I recorded my ${symbol} decision? Compare the saved baseline with current portfolio exposure, research evidence, tax status and watch conditions. Separate a real decision change from noise.`,
    });
  }
  return chips.slice(0, 5);
}

function reviewChips(context: ReviewAssistantContext): SuggestionChip[] {
  const openQuestion = context.items.find((item) => item.type === "question" && item.status === "open");
  const openCommitment = context.items.find((item) => item.type === "commitment" && item.status === "open");
  const unresolvedProposal = context.proposals.find((proposal) => (
    proposal.verificationStatus !== "verified" || Boolean(proposal.unresolved)
  ));

  if (context.mode === "followup") {
    const chips: SuggestionChip[] = [];
    if (openCommitment) {
      chips.push({
        label: "Check the next follow-up",
        message: `Help me close this review follow-up: ${openCommitment.title}. Tell me what is known, what is still missing, and the single next step.`,
      });
    }
    chips.push(
      { label: "What remains open?", message: "Summarize the unresolved commitments and adviser follow-ups from this wealth review. Rank them by urgency and tell me the next useful action." },
      { label: "Prepare the next review", message: "Which unresolved outcome from the last review should become the first agenda item for the next one, and why?" },
    );
    return chips.slice(0, 3);
  }

  const chips: SuggestionChip[] = [];
  if (unresolvedProposal) {
    chips.push({
      label: "Verify the proposal",
      message: `Examine ${unresolvedProposal.title}. Separate what the document states, what Dawo can verify, and what I still need to ask my adviser.`,
    });
  }
  if (openQuestion) {
    chips.push({
      label: "Sharpen my top question",
      message: `Help me prepare this review question: ${openQuestion.title}. Show the evidence behind it and draft the clearest version to ask my adviser.`,
    });
  }
  chips.push({
    label: "Brief me for the review",
    message: "Brief me for this wealth review. Lead with the most important portfolio issue, then the questions I need answered and what remains unverified.",
  });
  return chips.slice(0, 3);
}

function opportunitiesChips(holdings: Holding[]): SuggestionChip[] {
  const top = topHoldingsByWeight(holdings, 1)[0];
  const chips: SuggestionChip[] = [];
  if (top) {
    chips.push({
      label: `Open ${top.symbol}`,
      message: `Open the research read on ${top.symbol}, my largest holding. Start with what the price assumes and what evidence supports or weakens it.`,
    });
  }
  chips.push(
    {
      label: "Research a holding",
      message: "I want to research a holding I already own. Ask me for the ticker, then show price assumptions, evidence, bear case, and watch triggers.",
    },
    {
      label: "Compare my holdings",
      message: "Compare my largest holdings on evidence quality, valuation pressure, and concentration impact. Do not recommend a trade.",
    },
    {
      label: "What is priced in?",
      message: "For a holding I name, show what growth or margin the market is pricing in and how that compares with dated evidence.",
    },
    {
      label: "Set a watch trigger",
      message: "Help me turn a holding's thesis into a specific revisit trigger tied to a driver print, date, or policy band.",
    },
  );
  return chips.slice(0, 5);
}

function watchChips(): SuggestionChip[] {
  return [
    {
      label: "What is still quiet?",
      message: "Summarize the decisions and saved reads Dawo is watching. Tell me what is quiet, what would change that, and which record deserves the next review.",
    },
    {
      label: "Which trigger is weakest?",
      message: "Look across my watch records. Which revisit condition is least specific or hardest to test, and how should I rewrite it?",
    },
    {
      label: "What needs a date?",
      message: "Which saved decisions or reads are missing a concrete review date, print, or event that should bring them back?",
    },
    {
      label: "Reopen anything?",
      message: "Based on the current watch records, is anything worth reopening now? Separate facts that changed from things that are just noise.",
    },
  ];
}

// ─── Deploy-tab chips ───────────────────────────────────────────────
// Legacy route, product-scoped: cash is analyzed against the user's current
// book and policy. No name generation, no target proposal.
function deployChips(holdings: Holding[]): SuggestionChip[] {
  const sector = biggestSector(holdings);
  const out: SuggestionChip[] = [
    {
      label: "What would cash change?",
      message: "If I hold new cash for now, what changes in concentration, risk, currency exposure, and policy drift versus my current portfolio?",
    },
    {
      label: "Against my policy",
      message: "Compare cash against my written target policy. Which bands get closer, which stay offside, and what remains undecided?",
    },
  ];
  if (sector) {
    out.push({
      label: `${sector} concentration`,
      message: `My portfolio leans heavily into ${sector}. Show how much new cash would reduce that concentration if it stayed uninvested first, before I choose a target.`,
    });
  } else {
    out.push({
      label: "Exposure before action",
      message: "Show my current sector, factor and currency exposure before I decide what this cash is for.",
    });
  }
  out.push({
    label: "Phase vs hold cash",
    message: "Compare the consequences of phasing into my existing target versus holding cash: risk, opportunity cost, tax complexity and revisit dates.",
  });
  return out;
}

// ─── IPO-tab chips ──────────────────────────────────────────────────
// Focused IPO research for a named company, not a calendar or discovery feed.
function ipoChips(): SuggestionChip[] {
  return [
    {
      label: "Research an IPO",
      message: "I want to research an IPO I already know about. Ask me for the company or ticker, then show business quality, valuation context, risks, and lockup dates.",
    },
    {
      label: "Scan an S-1's risks",
      message: "Scan the S-1 for an IPO I'll name and pull out the most serious risk factors — concentration, dilution, governance, and cash runway.",
    },
    {
      label: "Valuation context",
      message: "For an IPO I'll name, compare the implied valuation to peers and explain what the price requires, without telling me whether to buy it.",
    },
    {
      label: "Lockup expiry risk",
      message: "When does the lockup expire on an IPO I'll name, and how much does the float expand? Flag the selling-pressure risk.",
    },
    {
      label: "What would I watch?",
      message: "For an IPO I'll name, turn the prospectus risks and first public prints into revisit conditions.",
    },
  ];
}

// ─── Workflow stage detection ──────────────────────────────────────

const _STAGE_TOOLS: [string, string[]][] = [
  ["sizing", ["position_sizing", "portfolio_what_if"]],
  ["risks", ["stress_test", "monte_carlo_simulation", "historical_scenario_replay"]],
  ["deep_dive", ["get_la_verdict", "valuation_deep_dive", "peer_comparison", "compare_symbols", "forensic_check"]],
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
      label: "Set watch triggers",
      message: "Based on the portfolio gaps and concentration, turn the important issues into watch triggers.",
    });
    out.push({
      label: "Deep dive on fragile evidence",
      message: "Which of my holdings has the most fragile evidence behind the thesis? Deep dive on that evidence.",
    });
    return out.slice(0, 4);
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
      label: "Tie it to my holdings",
      message: "Based on what you just found, show which of my current holdings or policy choices it affects.",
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

  if (ctx.reviewAssistantContext) return reviewChips(ctx.reviewAssistantContext);

  // A decision opened from Portfolio remains the subject while the investor
  // verifies its Research or Watch state. An unrelated symbol page still gets
  // the normal company-research prompts.
  const decision = ctx.planAssistantContext;
  const decisionSymbol = decision?.symbol?.toUpperCase() ?? null;
  const currentSymbol = ctx.currentSymbol?.toUpperCase() ?? null;
  if (
    decision &&
    (decision.candidateId || decision.hasTarget || decision.hasRecord) &&
    (!currentSymbol || !decisionSymbol || currentSymbol === decisionSymbol)
  ) {
    return decisionQuestionChips(decision);
  }

  // Symbol-context overrides screen when it is not the active decision.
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
  if (ctx.screen === "saved") return watchChips();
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
      label: "Anything worth reviewing?",
      message: "Across today's updates on my portfolio, what is decision-relevant versus just noise? Rank by importance and explain why.",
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
      label: "What should I revisit?",
      message: "From today's market and company updates, what existing holding or policy condition is most worth revisiting?",
    });
  }
  return out.slice(0, 5);
}

// ─── Sector-specific chips ───────────────────────────────────────

function sectorChips(): SuggestionChip[] {
  return [
    {
      label: "My sector exposure",
      message: "How is my portfolio positioned across sectors? Where is concentration higher than it first appears?",
    },
    {
      label: "Sector risk to holdings",
      message: "Which sectors matter most to my current holdings, and what specific macro or earnings print would change that read?",
    },
    {
      label: "Funds look-through",
      message: "Where do my funds add hidden sector exposure on top of my direct stock positions?",
    },
    {
      label: "Macro impact on sectors",
      message: "How would rising rates / slowing growth / inflation affect each sector? Map the macro risks to my holdings.",
    },
    {
      label: "Set sector triggers",
      message: "Turn my largest sector exposure into monitorable revisit triggers: earnings breadth, rates, spreads, or demand prints.",
    },
  ];
}
