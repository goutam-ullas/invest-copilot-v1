"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import { portfolioImportCsv } from "@/lib/client";
import type { Screen } from "@/components/layout/AppLayout";
import type { PlanAssistantContext } from "@/components/plan/assistantContext";

type Holding = { symbol: string; sector?: string; weight?: number | null };

type Card = {
  icon: string;
  label: string;
  subtitle: string;
  message?: string;
  action?: "upload";
};

/** Today tab subjective read: a one-liner + the symbols it's about, each with a
 *  short WHY (rendered as clickable rows so the user can see the reason and act),
 *  tagged by kind so the row prompt fits. */
export type TodayInsight = {
  text: string;
  items: { symbol: string; reason?: string }[];
  kind: "thesis" | "mover" | "quiet";
};

function insightSymPrompt(sym: string, kind: TodayInsight["kind"]): string {
  if (kind === "thesis") {
    return `Why is ${sym}'s thesis under pressure right now? What's the trigger, and what would confirm or break it?`;
  }
  return `What's the latest on ${sym} — what changed today, is the thesis still intact, and what would I consider doing?`;
}

type Props = {
  screen: Screen;
  currentSymbol?: string | null;
  holdings: Holding[];
  hasPortfolio: boolean;
  isDemoSession?: boolean;
  /** Today tab: a short subjective read of the day (Dawo's take on YOUR book),
   *  distinct from the market-news headline the Today hero already shows. */
  updatesInsight?: TodayInsight | null;
  /** Today tab: a one-line pulse teaser (pulse + top mover + at-risk count) that
   *  taps through to the full Today brief. Rendered only on the `updates` screen. */
  todaySnapshot?: { pulse?: string; headline?: string; mover?: { symbol?: string; change_pct?: number } | null; atRisk: number } | null;
  /** Plan tab: lets the empty-state cards follow the stage the user is actually on. */
  planAssistantContext?: PlanAssistantContext | null;
  onOpenToday?: () => void;
  onSend: (message: string) => void;
  onUpload: () => void;
  setArtifact?: (a: any) => void;
};

const PULSE_LABEL: Record<string, string> = { strong: "On track", steady: "Steady", attention: "Needs a look" };
const fmtPct = (n: number) => `${n >= 0 ? "+" : ""}${n.toFixed(1)}%`;

const CSV_TEMPLATE = "symbol,qty,avg_cost\nAAPL,10,180.50\nMSFT,5,340.00\nNVDA,8,780.25\n";
function downloadTemplate() {
  const blob = new Blob([CSV_TEMPLATE], { type: "text/csv" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = "dawo_portfolio_template.csv"; a.click();
  URL.revokeObjectURL(url);
}

function topHoldings(holdings: Holding[], n: number): Holding[] {
  return [...holdings]
    .filter((h) => h.symbol && (h.weight ?? 0) > 0)
    .sort((a, b) => (b.weight ?? 0) - (a.weight ?? 0))
    .slice(0, n);
}

function biggestSector(holdings: Holding[]): { name: string; pct: number } | null {
  const map = new Map<string, number>();
  for (const h of holdings) {
    if (!h.sector) continue;
    const w = h.weight ?? 0;
    if (w <= 0) continue;
    map.set(h.sector, (map.get(h.sector) ?? 0) + w);
  }
  if (map.size === 0) return null;
  let best = { name: "", pct: 0 };
  for (const [s, w] of map.entries()) {
    if (w > best.pct) best = { name: s, pct: w };
  }
  return best;
}

function buildCards(props: Props): { heading: string; cards: Card[] } {
  const { screen, holdings, hasPortfolio, updatesInsight } = props;

  // Demo runs the same per-tab logic as a signed-in session — the sample
  // portfolio (holdings populated, hasPortfolio true) drives the cards. The
  // sample context is conveyed by the slim banner in EmptyState, not by
  // overriding every tab with a generic demo set.
  //
  // NOTE: there's no `currentSymbol` branch here — a symbol board renders the
  // analyst greeting (with the unified chip cards) instead, and EmptyState
  // early-returns null for a symbol. See the guard in the component below.

  if (screen === "updates") {
    // The Today tab is about what's new TODAY — frame the chat around the day's
    // updates (what changed, what to act on, thesis pressure, the market), not
    // the generic portfolio diagnostic.
    if (!hasPortfolio) {
      return {
        heading: "See what's moving today",
        cards: [
          { icon: "M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12", label: "Upload your portfolio", subtitle: "Get updates on your own holdings", action: "upload" },
          { icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "What's moving the market?", subtitle: "Indices, sectors, rates today", message: "What's driving the broad market today — indices, sectors, rates, and risk appetite? Keep it to what matters." },
          { icon: "M5 3v4M3 5h4M6 17v4m-2-2h4m5-16l2.286 6.857L21 12l-5.714 2.143L13 21l-2.286-6.857L5 12l5.714-2.143L13 3z", label: "Today's top idea", subtitle: "A fresh opportunity to research", message: "Show me a timely, high-quality opportunity worth researching today, with the bull and bear case." },
        ],
      };
    }

    const topU = topHoldings(holdings, 1);
    const cards: Card[] = [
      { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "What changed today?", subtitle: "Earnings, ratings, filings, big moves", message: "Catch me up on what changed across my holdings today — earnings, ratings, filings, and big price moves. Lead with what actually matters and skip the noise." },
      { icon: "M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z", label: "Anything to act on?", subtitle: "Signal vs noise, ranked", message: "Across today's updates on my portfolio, is there anything that actually warrants action versus just noise? Rank by importance and explain why." },
      { icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "Any thesis at risk?", subtitle: "What's under pressure + the trigger", message: "Which of my holdings' theses are under pressure right now, and what's the specific trigger? Tell me what would confirm or break each one." },
    ];
    if (topU.length > 0) {
      const sym = topU[0].symbol;
      cards.push({ icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: `Latest on ${sym}`, subtitle: "Today's news on your biggest holding", message: `What's the latest on ${sym}, my biggest holding — any news, rating changes, or events today, and does it change the thesis?` });
    } else {
      cards.push({ icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "What's moving the market?", subtitle: "Indices, sectors, rates → my book", message: "What's driving the broad market today — indices, sectors, rates, risk appetite — and does any of it affect my portfolio?" });
    }
    // Lead with Dawo's subjective read of the user's day when available (e.g.
    // "NVDA is carrying you today; XOM is the drag.") — distinct from the
    // market-news headline the Today hero already shows. Inviting fallback while
    // the brief loads / when there's nothing notable.
    return { heading: (updatesInsight?.text || "").trim() || "Daily brief", cards: cards.slice(0, 4) };
  }

  if (screen === "portfolio") {
    if (!hasPortfolio) {
      return {
        heading: "Upload your portfolio",
        cards: [
          { icon: "M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12", label: "Upload your portfolio", subtitle: "CSV or screenshot — I'll do the rest", action: "upload" },
          { icon: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2", label: "Try a sample portfolio", subtitle: "Explore what Dawo can do", message: "Load the sample portfolio and give me a quick review." },
          { icon: "M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z", label: "Research a stock", subtitle: "Deep dive on any ticker", message: "Give me a deep dive on NVDA. Is the valuation justified?" },
        ],
      };
    }

    const top = topHoldings(holdings, 3);
    const sector = biggestSector(holdings);
    const cards: Card[] = [
      { icon: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2", label: "Quick health check", subtitle: "Concentration, risk, what's working", message: "Walk me through the diagnostic snapshot of my portfolio — concentration, factor tilts, missing sectors, risk. Lead with the most important finding." },
    ];
    if (top.length > 0) {
      const sym = top[0].symbol;
      const pct = ((top[0].weight ?? 0) * 100).toFixed(0);
      cards.push({ icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: `${sym} is ${pct}% of your portfolio`, subtitle: "Is that concentration healthy?", message: `My biggest holding is ${sym} at ${pct}%. Is that concentration healthy? What's the risk if it drops 20%?` });
    }
    if (sector) {
      const pct = (sector.pct * 100).toFixed(0);
      cards.push({ icon: "M13 10V3L4 14h7v7l9-11h-7z", label: `${pct}% in ${sector.name}`, subtitle: "Crash-test this exposure", message: `Stress test my portfolio against a 30% drop in ${sector.name}. Show worst-hit positions and total dollar impact.` });
    }
    cards.push({ icon: "M12 6v6m0 0v6m0-6h6m-6 0H6", label: "What matters most?", subtitle: "The figures that need a look", message: "What are the top 3 things in my portfolio that need a look right now? Rank by impact, with the figures." });

    // Data-derived heading — brief observation, not a greeting
    // holdings can be momentarily empty in demo (the chat's enriched-holdings
    // fetch may lag the sample load); show a clean heading instead of "0 holdings".
    let heading = holdings.length > 0 ? `${holdings.length} holdings` : "Your sample portfolio";
    if (top.length > 0) {
      const topSym = top[0].symbol;
      const topPct = ((top[0].weight ?? 0) * 100).toFixed(0);
      const top5Pct = top.slice(0, 5).reduce((s, h) => s + (h.weight ?? 0), 0) * 100;
      if (top5Pct > 70) {
        heading = `Top 5 are ${top5Pct.toFixed(0)}% of your portfolio — ${topSym} leads at ${topPct}%`;
      } else {
        heading = `${topSym} is your biggest at ${topPct}%`;
      }
    }
    return { heading, cards: cards.slice(0, 4) };
  }

  if (screen === "opportunities") {
    return {
      heading: "Ideas that fit your portfolio",
      cards: [
        { icon: "M5 3v4M3 5h4M6 17v4m-2-2h4m5-16l2.286 6.857L21 12l-5.714 2.143L13 21l-2.286-6.857L5 12l5.714-2.143L13 3z", label: "Best opportunity for me", subtitle: "Matched to your portfolio gaps", message: "Which opportunity from the ideas feed best fits my portfolio's gaps? Walk me through why." },
        { icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "Explain the top pick", subtitle: "Bull case, bear case, what to watch", message: "Walk me through the #1 ranked opportunity. What's the bull case, bear case, and what would you watch?" },
        { icon: "M4 6h16M4 12h8m-8 6h16", label: "Fill my sector gaps", subtitle: "Ideas where I'm underweight", message: "Show me opportunities in sectors I'm underweight. Rank by conviction." },
        { icon: "M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8c1.11 0 2.08.402 2.599 1M12 8V7m0 1v8m0 0v1m0-1c-1.11 0-2.08-.402-2.599-1M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "Find dividend plays", subtitle: "Quality income stocks I don't own", message: "Find high-quality dividend stocks I don't already own. Piotroski 7 or above, yield over 2%." },
      ],
    };
  }

  if ((screen as string) === "sectors" || (screen as string) === "markets") {
    return {
      heading: "Markets — sectors & macro",
      cards: [
        { icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "Best sector right now?", subtitle: "Valuation + momentum + macro", message: "Which sector has the strongest outlook right now? Consider valuation, earnings momentum, and macro positioning." },
        { icon: "M13 10V3L4 14h7v7l9-11h-7z", label: "Sector rotation signals", subtitle: "What's gaining, what's fading", message: "Are there any sector rotation signals? Which sectors are gaining momentum and which are losing it?" },
        { icon: "M4 6h16M4 12h8m-8 6h16", label: "My sector exposure", subtitle: "Where am I overweight?", message: "How is my portfolio positioned across sectors? Am I overweight or underweight anywhere that matters?" },
        { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "Macro impact", subtitle: "Rates, growth, inflation → sectors", message: "How would rising rates, slowing growth, or inflation affect each sector? Map the macro risks to my holdings." },
      ],
    };
  }

  if ((screen as string) === "positions") {
    const top = topHoldings(holdings, 1);
    const cards: Card[] = [];
    if (top.length > 0) {
      cards.push({ icon: "M15 12a3 3 0 11-6 0 3 3 0 016 0z", label: `Deep dive on ${top[0].symbol}`, subtitle: "Your biggest holding", message: `Deep dive on ${top[0].symbol} — my largest holding. Is the position justified by the fundamentals?` });
    }
    cards.push(
      { icon: "M19 14l-7 7m0 0l-7-7m7 7V3", label: "Which position is weakest?", subtitle: "Weakest outlook ranked", message: "Which of my positions has the weakest outlook right now? Consider valuation, momentum, and quality. Rank them." },
      { icon: "M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15", label: "Concentration impact of rebalancing?", subtitle: "Concentration math", message: "If I wanted to rebalance, what changes would the math suggest? Show concentration impact." },
      { icon: "M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8c1.11 0 2.08.402 2.599 1M12 8V7m0 1v8m0 0v1m0-1c-1.11 0-2.08-.402-2.599-1M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "Tax-loss opportunities", subtitle: "Harvest unrealized losses", message: "Are any of my positions at a loss I could harvest for tax purposes? Show unrealized losses ranked by size." },
    );
    return { heading: `${holdings.length} positions`, cards: cards.slice(0, 4) };
  }

  if ((screen as string) === "saved") {
    return {
      heading: "Your research library",
      cards: [
        { icon: "M5 3v4M3 5h4M6 17v4m-2-2h4m5-16l2.286 6.857L21 12l-5.714 2.143L13 21l-2.286-6.857L5 12l5.714-2.143L13 3z", label: "Star a symbol", subtitle: "From Ideas or Board", message: "Show me the top 5 ideas ranked by upside. I'll star the ones I want to track." },
        { icon: "M8 7H5a2 2 0 00-2 2v9a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-3m-1 4l-3 3m0 0l-3-3m3 3V4", label: "Save an analysis", subtitle: "Cmd+S after any tool runs", message: "Diagnose my portfolio so I can save the results with Cmd+S." },
      ],
    };
  }

  if ((screen as string) === "ipo") {
    return {
      heading: "IPO research",
      cards: [
        { icon: "M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z", label: "IPO calendar", subtitle: "What's coming up next", message: "What IPOs are coming up in the next few weeks? Show the calendar with price ranges, expected proceeds, and sectors." },
        { icon: "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z", label: "Scan S-1 risks", subtitle: "Red flags in the prospectus", message: "Scan the S-1 for an IPO I'll name and pull out the most serious risk factors — concentration, dilution, governance, and cash runway." },
        { icon: "M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8c1.11 0 2.08.402 2.599 1M12 8V7m0 1v8m0 0v1m0-1c-1.11 0-2.08-.402-2.599-1M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "Is this IPO fairly priced?", subtitle: "Valuation vs peers", message: "Give me your IPO verdict on a ticker I'll name — is it fairly priced? Compare its implied valuation to peers and call it cheap, fair, or expensive." },
        { icon: "M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z", label: "Lockup expiration", subtitle: "Float expansion risk", message: "When does the lockup expire on an IPO I'll name, and how much does the float expand? Flag the selling-pressure risk." },
      ],
    };
  }

  if ((screen as string) === "strategy" || (screen as string) === "plan") {
    // The Strategy tab is the lab: mixes, the windows they can honestly be
    // measured over, and what they did through regimes someone actually lived
    // through. Every other tab has had its own opener since it shipped; this
    // one never got one and fell through to the generic portfolio cards below
    // — "Crash-test my portfolio" and "Find new stocks" are not questions this
    // surface can answer.
    //
    // Kept in step with `planChips` in ./contextualSuggestions.ts: the cards
    // and the chips sit on the same screen and should not disagree about what
    // it is for.
    // `topHoldings` filters on `weight > 0`, and the holdings CopilotPanel
    // passes often carry no weights — so using it here made this branch dead
    // and the symbol card never appeared, while the chips right beside it
    // said "Why so much NVDA?". Fall back to the first holding the way
    // `planChips` does, so the two surfaces agree.
    const largest = (topHoldings(holdings, 1)[0] ?? holdings[0])?.symbol;
    const plan = props.planAssistantContext;
    if (plan?.stage === "target") {
      return {
        heading: "Write the policy before the trade",
        cards: [
          { icon: "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z", label: "Draft my reason", subtitle: "Turn the target into a durable rule", message: "Help me write a concise reason for this policy that will still make sense in two years. Keep it specific to concentration, risk and taxes." },
          { icon: "M4 6h16M4 12h8m-8 6h16", label: "Use a 10% name limit", subtitle: "Price single-name concentration first", message: "Set a 10% single-company limit in my Plan policy and explain what it changes before the route is priced." },
          { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "Add watch conditions", subtitle: "What would bring me back", message: "Suggest specific revisit conditions for this policy: concentration, tax lot timing, thesis breaks and life changes." },
          { icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "What does policy unlock?", subtitle: "Why the next stage is gated", message: "Explain what Dawo can price after I record a policy, and what cannot be priced before that." },
        ],
      };
    }
    if (plan?.stage === "path") {
      return {
        heading: "Price the path",
        cards: [
          { icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "Which route costs least?", subtitle: "Tax now vs exposure longer", message: "Compare the routes in Getting there. Which one has the lowest explicit cost, and what exposure risk does it keep?" },
          { icon: "M8 7H5a2 2 0 00-2 2v9a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-3", label: "What lot should wait?", subtitle: "Dates that change the math", message: "Look at the tax-aware route and tell me which lots or dates matter most before I act." },
          { icon: "M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8c1.11 0 2.08.402 2.599 1M12 8V7m0 1v8m0 0v1m0-1c-1.11 0-2.08-.402-2.599-1M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "What creates the tax bill?", subtitle: "Gains, wash sales and currency", message: "Explain the largest sources of cost in this transition route: realized gains, wash sale constraints, currency and trading costs." },
          { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "What if I take 2 years?", subtitle: "Slower route trade-off", message: "Compare doing this over two years versus immediately. What tax relief do I get, and what concentration risk remains?" },
        ],
      };
    }
    if (plan?.stage === "tracking") {
      return {
        heading: "Set the conditions that bring you back",
        cards: [
          { icon: "M15 17h5l-1.405-1.405M19 13V6a2 2 0 00-2-2H7a2 2 0 00-2 2v7m14 4l-5-5m0 0l-5 5m5-5v12", label: "What should I watch?", subtitle: "Drift, thesis and tax triggers", message: "Turn this policy into watch conditions: what portfolio drift, thesis change, tax date or life change should make me revisit it?" },
          { icon: "M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z", label: "Which dates matter?", subtitle: "Long-term lots and review cadence", message: "Which lot dates and review dates matter most for this plan, and what should I check when they arrive?" },
          { icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "What would make this wrong?", subtitle: "Pre-commitment check", message: "Stress-test my written policy. What facts would make it wrong or outdated?" },
          { icon: "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z", label: "Summarize my policy", subtitle: "One page I can reread", message: "Summarize my Plan policy, route and watch conditions as a concise decision record." },
        ],
      };
    }
    if (plan?.stage === "lab") {
      return {
        heading: plan.focusTaxCostMap ? "Use the tax-cost map before writing the rule" : "Know concentration, then test a mix",
        cards: [
          { icon: "M4 6h16M4 12h8m-8 6h16", label: "Set a 10% company limit", subtitle: "Make concentration explicit", message: "Use the tax-cost map to set a 10% single-company limit, then show what that would cost before I record a policy." },
          { icon: "M13 10V3L4 14h7v7l9-11h-7z", label: "Add 10% gold", subtitle: "Take it from equity, see what moves", message: "In the strategy lab, add 10% gold to the current mix and take it from equity. What changes — return, volatility, and the worst drawdown?" },
          { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "What happened in 2022?", subtitle: "This mix through the rate shock", message: "What did this mix do through the 2022 inflation and rate shock, and why? Name which sleeve carried the loss." },
          largest
            ? { icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: `Why so much ${largest}?`, subtitle: "Concentration, and what it costs", message: `Why is ${largest} such a large share of what I hold, and what would moving some of it into the target mix cost me?` }
            : { icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "Why is my window short?", subtitle: "What the measurement can honestly cover", message: "Why is the backtest window shorter than the histories of most of my holdings, and what does that mean for the numbers above it?" },
        ],
      };
    }
    const cards: Card[] = [
      { icon: "M13 10V3L4 14h7v7l9-11h-7z", label: "Add 10% gold", subtitle: "Take it from equity, see what moves", message: "In the strategy lab, add 10% gold to the current mix and take it from equity. What changes — return, volatility, and the worst drawdown?" },
      { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "What happened in 2022?", subtitle: "This mix through the rate shock", message: "What did this mix do through the 2022 inflation and rate shock, and why? Name which sleeve carried the loss." },
      { icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "Why is my window short?", subtitle: "What the measurement can honestly cover", message: "Why is the backtest window shorter than the histories of most of my holdings, and what does that mean for the numbers above it?" },
    ];
    if (largest) {
      cards.push({ icon: "M4 6h16M4 12h8m-8 6h16", label: `Why so much ${largest}?`, subtitle: "Concentration, and what it costs", message: `Why is ${largest} such a large share of what I hold, and what would moving some of it into the target mix cost me?` });
    } else {
      cards.push({ icon: "M4 6h16M4 12h8m-8 6h16", label: "One step down the axis", subtitle: "What less risk actually buys", message: "What does moving one step down the risk axis cost in return, and what does it buy in drawdown? Use the century window." });
    }
    return {
      heading: hasPortfolio ? "Test an asset mix against history" : "Build an asset mix and test it",
      cards: cards.slice(0, 4),
    };
  }

  if (screen === "deploy") {
    // The Deploy surface is the "I have $X — what now?" moment. Frame the chat
    // around the deployment decision (the regime read, portfolio fit, the plan,
    // entry timing) — not the generic portfolio diagnostic. Research, not advice:
    // Dawo supplies the case + names; the allocation call stays the user's.
    const sector = biggestSector(holdings);
    const cards: Card[] = [
      { icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "Where should I lean?", subtitle: "What the regime favors now", message: "I've got cash to put to work. Given the current market regime, which sectors and factors does the cycle favor right now — and where does it say to be cautious? Keep it grounded in the regime read." },
      { icon: "M5 3v4M3 5h4M6 17v4m-2-2h4m5-16l2.286 6.857L21 12l-5.714 2.143L13 21l-2.286-6.857L5 12l5.714-2.143L13 3z", label: "Build me a deployment plan", subtitle: "Sized by conviction, work shown", message: "Build me a deployment plan for new capital — screen for high-quality names in the sectors the regime favors, size them by conviction, and show your work. This is research; the call is mine." },
    ];
    if (sector) {
      const pct = (sector.pct * 100).toFixed(0);
      cards.push({ icon: "M4 6h16M4 12h8m-8 6h16", label: `You're ${pct}% in ${sector.name}`, subtitle: "Where new capital diversifies", message: `My portfolio is ${pct}% ${sector.name}. If I'm adding new capital, which underweight sectors should it fill to cut that concentration without selling — and what quality names fit?` });
    } else {
      cards.push({ icon: "M4 6h16M4 12h8m-8 6h16", label: "Quality names to start with", subtitle: "Matched to the regime", message: "I'm putting new capital to work and starting fresh. Screen for high-quality names in the sectors the regime favors right now — show me the top 5 with the bull and bear case." });
    }
    cards.push({ icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "Deploy now or phase in?", subtitle: "Entry timing for this market", message: "Given current valuations and the regime, should I deploy all at once or phase in over several tranches? Walk me through the trade-off." });
    return { heading: "Put new capital to work", cards: cards.slice(0, 4) };
  }

  // Default / research / analysis
  return {
    heading: "Ask Dawo anything",
    cards: [
      { icon: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2", label: "Review my portfolio", subtitle: "Full diagnostic with priorities", message: "Give me a comprehensive portfolio review. Lead with the single most important finding." },
      { icon: "M15 12a3 3 0 11-6 0 3 3 0 016 0z", label: "Deep dive on a stock", subtitle: "Pick any ticker", message: "Give me a deep dive on NVDA. Is the valuation justified, what's the bear case, and what would break the thesis?" },
      { icon: "M13 10V3L4 14h7v7l9-11h-7z", label: "Crash-test my portfolio", subtitle: "What if markets drop?", message: "Run all stress test scenarios on my portfolio (2020 COVID, 2008 crisis, rate shock, tech crash). What's my worst case?" },
      { icon: "M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z", label: "Find new stocks", subtitle: "Quality names I'm missing", message: "Screen for quality stocks in sectors I'm under-exposed to. Show top 5 candidates per missing sector." },
    ],
  };
}

export function EmptyState(props: Props) {
  const { onSend, onUpload, setArtifact } = props;
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const { heading, cards } = useMemo(() => buildCards(props), [
    props.screen, props.currentSymbol, props.holdings, props.hasPortfolio, props.isDemoSession, props.updatesInsight, props.planAssistantContext,
  ]);

  const handleFile = useCallback(async (file: File) => {
    if (!file.name.toLowerCase().endsWith(".csv")) {
      onSend("I tried to upload a file but it wasn't a CSV. Please upload a .csv portfolio file.");
      return;
    }
    setUploading(true);
    try {
      const result = await portfolioImportCsv(file);
      if ((result as any)?.ok) {
        onSend(`I've uploaded my portfolio (${file.name}). Show me a summary.`);
        setArtifact?.({ type: "portfolio_summary" });
      } else {
        onSend(`Portfolio upload failed for ${file.name}. Can you help me fix the format?`);
      }
    } catch {
      onSend(`Portfolio upload failed for ${file.name}. Can you help me troubleshoot?`);
    } finally {
      setUploading(false);
    }
  }, [onSend, setArtifact]);

  const handleCardClick = useCallback((card: Card) => {
    if (card.action === "upload") {
      fileInputRef.current?.click();
    } else if (card.message) {
      onSend(card.message);
    }
  }, [onSend]);

  // A symbol board opens with the analyst greeting (verdict + catalyst + the
  // unified chip cards) posted into the chat as a board_greeting message. The
  // symbol-specific EmptyState used to flash first as a redundant duplicate, so
  // render nothing here for a symbol — the greeting is the single entry surface.
  if (props.currentSymbol) return null;

  return (
    <div className="chatEmpty">
      {props.isDemoSession && (
        <div className="chatEmptyDemoBanner">
          Sample portfolio mode.{" "}
          <a href="/signup">Sign up free</a> to import your own holdings.
        </div>
      )}
      <div className="chatEmptyTitle rd-display">{heading}</div>
      {props.screen === "updates" && props.todaySnapshot?.headline && (
        <div className="chatTodayHeadline">{props.todaySnapshot.headline}</div>
      )}
      {props.screen === "updates" && props.todaySnapshot && props.onOpenToday && (
        <button type="button" className="chatTodayPulse" onClick={props.onOpenToday} aria-label="Open daily brief">
          <span className={`chatTodayPulseDot pulse-${props.todaySnapshot.pulse || "steady"}`} />
          <span className="chatTodayPulseText">
            <strong>{PULSE_LABEL[props.todaySnapshot.pulse || ""] || "Daily brief"}</strong>
            {props.todaySnapshot.mover?.symbol && (
              <span className="chatTodayPulseDim">
                {" · "}
                <span className="chatTodayPulseSym rd-display">{props.todaySnapshot.mover.symbol}</span>{" "}
                <span className={`rd-num ${(props.todaySnapshot.mover.change_pct ?? 0) >= 0 ? "chatTodayUp" : "chatTodayDown"}`}>
                  {fmtPct(props.todaySnapshot.mover.change_pct ?? 0)}
                </span>
              </span>
            )}
            {props.todaySnapshot.atRisk > 0 && (
              <span className="chatTodayPulseDim">{` · ${props.todaySnapshot.atRisk} to review`}</span>
            )}
          </span>
          <span className="chatTodayPulseChevron" aria-hidden="true">›</span>
        </button>
      )}
      {props.screen === "updates" && (props.updatesInsight?.items.length ?? 0) > 0 && (
        <div className="chatEmptyInsightList">
          {props.updatesInsight!.items.map((it) => (
            <button
              key={it.symbol}
              className="chatEmptyInsightRow"
              onClick={() => onSend(insightSymPrompt(it.symbol, props.updatesInsight!.kind))}
              title={`Ask Dawo about ${it.symbol}`}
            >
              <span className="chatEmptyInsightRowSym rd-display">{it.symbol}</span>
              {it.reason && <span className="chatEmptyInsightRowReason rd-num">{it.reason}</span>}
            </button>
          ))}
        </div>
      )}
      <div className="chatEmptyCards">
        {cards.map((c) => (
          <button
            key={c.label}
            className="chatEmptyCard"
            onClick={() => handleCardClick(c)}
            disabled={uploading && c.action === "upload"}
          >
            <svg className="chatEmptyCardIcon" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d={c.icon}/></svg>
            <div className="chatEmptyCardText">
              <div className="chatEmptyCardLabel rd-display">{uploading && c.action === "upload" ? "Uploading..." : c.label}</div>
              <div className="chatEmptyCardSub">{c.subtitle}</div>
            </div>
          </button>
        ))}
      </div>
      {!props.hasPortfolio && !props.isDemoSession && (
        <div className="chatEmptyHint">
          Drop a CSV or screenshot here, or{" "}
          <button className="chatEmptyTemplateLink" onClick={downloadTemplate}>download template</button>
        </div>
      )}
      <input
        ref={fileInputRef}
        type="file"
        accept=".csv,image/*"
        style={{ display: "none" }}
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) handleFile(f);
          e.target.value = "";
        }}
      />
    </div>
  );
}
