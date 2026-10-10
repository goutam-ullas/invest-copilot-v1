"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import { portfolioImportCsv } from "@/lib/client";
import type { Screen } from "@/components/layout/AppLayout";
import type { PlanAssistantContext } from "@/components/plan/assistantContext";
import type { ReviewAssistantContext } from "@/lib/reviewAssistantContext";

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
  reviewAssistantContext?: ReviewAssistantContext | null;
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

  if (props.reviewAssistantContext) {
    const review = props.reviewAssistantContext;
    const question = review.items.find((item) => item.type === "question" && item.status === "open");
    const commitment = review.items.find((item) => item.type === "commitment" && item.status === "open");
    const proposal = review.proposals.find((item) => item.verificationStatus !== "verified" || item.unresolved);
    if (review.mode === "followup") {
      return {
        heading: review.summary.openCommitments > 0 ? "Close what was agreed" : "Carry the review forward",
        cards: [
          ...(commitment ? [{ icon: "M5 13l4 4L19 7", label: "Check the next follow-up", subtitle: commitment.title, message: `Help me close this review follow-up: ${commitment.title}. Tell me what is known, what is still missing, and the single next step.` }] : []),
          { icon: "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z", label: "Summarize what remains", subtitle: "Open commitments and adviser answers", message: "Summarize the unresolved commitments and adviser follow-ups from this wealth review. Rank them by urgency and tell me the next useful action." },
          { icon: "M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z", label: "Prepare the next review", subtitle: "Carry unresolved work into the agenda", message: "Which unresolved outcome from the last review should become the first agenda item for the next one, and why?" },
        ].slice(0, 3),
      };
    }
    return {
      heading: "Make the review count",
      cards: [
        ...(proposal ? [{ icon: "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z", label: "Verify the proposal", subtitle: "Claims, evidence, and missing inputs", message: `Examine ${proposal.title}. Separate what the document states, what Dawo can verify, and what I still need to ask my adviser.` }] : []),
        ...(question ? [{ icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "Sharpen my top question", subtitle: question.title, message: `Help me prepare this review question: ${question.title}. Show the evidence behind it and draft the clearest version to ask my adviser.` }] : []),
        { icon: "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z", label: "Brief me for the review", subtitle: "Priorities, questions, and unknowns", message: "Brief me for this wealth review. Lead with the most important portfolio issue, then the questions I need answered and what remains unverified." },
      ].slice(0, 3),
    };
  }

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
          { icon: "M5 3v4M3 5h4M6 17v4m-2-2h4m5-16l2.286 6.857L21 12l-5.714 2.143L13 21l-2.286-6.857L5 12l5.714-2.143L13 3z", label: "Research a ticker", subtitle: "Bring a name, get the read", message: "I want to research a ticker I already have in mind. Ask me for the symbol, then show what the price assumes and what evidence matters." },
        ],
      };
    }

    const topU = topHoldings(holdings, 1);
    const cards: Card[] = [
      { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "What changed today?", subtitle: "Earnings, ratings, filings, big moves", message: "Catch me up on what changed across my holdings today — earnings, ratings, filings, and big price moves. Lead with what actually matters and skip the noise." },
      { icon: "M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z", label: "Anything worth reviewing?", subtitle: "Signal vs noise, ranked", message: "Across today's updates on my portfolio, what is decision-relevant versus just noise? Rank by importance and explain why." },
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
    const top = topHoldings(holdings, 1);
    const cards: Card[] = [];
    if (top.length > 0) {
      cards.push({ icon: "M15 12a3 3 0 11-6 0 3 3 0 016 0z", label: `Open ${top[0].symbol}`, subtitle: "Research your largest holding", message: `Open the research read on ${top[0].symbol}, my largest holding. Start with what the price assumes and what evidence supports or weakens it.` });
    } else {
      cards.push({ icon: "M15 12a3 3 0 11-6 0 3 3 0 016 0z", label: "Research a ticker", subtitle: "Bring a name, get the read", message: "I want to research a ticker I already have in mind. Ask me for the symbol, then show what the price assumes and what evidence matters." });
    }
    cards.push(
      { icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "Compare my holdings", subtitle: "Evidence, valuation, concentration", message: "Compare my largest holdings on evidence quality, valuation pressure, and concentration impact. Do not recommend a trade." },
      { icon: "M13 10V3L4 14h7v7l9-11h-7z", label: "What is priced in?", subtitle: "Growth, margin, evidence", message: "For a holding I name, show what growth or margin the market is pricing in and how that compares with dated evidence." },
      { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "Set a watch trigger", subtitle: "What would change the read", message: "Help me turn a holding's thesis into a specific revisit trigger tied to a driver print, date, or policy band." },
    );
    return {
      heading: "Research what you already own",
      cards: cards.slice(0, 4),
    };
  }

  if ((screen as string) === "sectors" || (screen as string) === "markets") {
    return {
      heading: "Sector exposure in your portfolio",
      cards: [
        { icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "My sector exposure", subtitle: "Where concentration hides", message: "How is my portfolio positioned across sectors? Where is concentration higher than it first appears?" },
        { icon: "M13 10V3L4 14h7v7l9-11h-7z", label: "Sector risk to holdings", subtitle: "What would change the read", message: "Which sectors matter most to my current holdings, and what specific macro or earnings print would change that read?" },
        { icon: "M4 6h16M4 12h8m-8 6h16", label: "Fund look-through", subtitle: "Hidden sector overlap", message: "Where do my funds add hidden sector exposure on top of my direct stock positions?" },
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
      heading: "Ask about what Dawo is watching",
      cards: [
        { icon: "M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z", label: "What is still quiet?", subtitle: "Checked records", message: "Summarize the decisions and saved reads Dawo is watching. Tell me what is quiet, what would change that, and which record deserves the next review." },
        { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "What needs a date?", subtitle: "Missing review points", message: "Which saved decisions or reads are missing a concrete review date, print, or event that should bring them back?" },
        { icon: "M15 17h5l-1.405-1.405M19 13V6a2 2 0 00-2-2H7a2 2 0 00-2 2v7m14 4l-5-5m0 0l-5 5m5-5v12", label: "Reopen anything?", subtitle: "Facts vs noise", message: "Based on the current watch records, is anything worth reopening now? Separate facts that changed from things that are just noise." },
      ],
    };
  }

  if ((screen as string) === "ipo") {
    return {
      heading: "IPO research for a name you bring",
      cards: [
        { icon: "M8 7V3m8 4V3m-9 8h10M5 21h14a2 2 0 002-2V7a2 2 0 00-2-2H5a2 2 0 00-2 2v12a2 2 0 002 2z", label: "Research an IPO", subtitle: "Ask for company or ticker", message: "I want to research an IPO I already know about. Ask me for the company or ticker, then show business quality, valuation context, risks, and lockup dates." },
        { icon: "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z", label: "Scan S-1 risks", subtitle: "Red flags in the prospectus", message: "Scan the S-1 for an IPO I'll name and pull out the most serious risk factors — concentration, dilution, governance, and cash runway." },
        { icon: "M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8c1.11 0 2.08.402 2.599 1M12 8V7m0 1v8m0 0v1m0-1c-1.11 0-2.08-.402-2.599-1M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "Valuation context", subtitle: "What the price requires", message: "For an IPO I'll name, compare the implied valuation to peers and explain what the price requires, without telling me whether to buy it." },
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
        heading: "Choose the target to price",
        cards: [
          { icon: "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z", label: "Check this target", subtitle: "Before pricing the route", message: "Stress-test the target I chose before route pricing. What concentration, risk, or tax trade-off should I notice?" },
          { icon: "M4 6h16M4 12h8m-8 6h16", label: "Use a 10% name limit", subtitle: "Price single-name concentration first", message: "Set a 10% single-company limit as a route input and explain what it changes before pricing." },
          { icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "What comes later?", subtitle: "Save & watch", message: "After I price the route, what should I write down in Save & watch so the decision is useful later?" },
          { icon: "M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z", label: "Why target first?", subtitle: "Why the route is gated", message: "Explain why Dawo needs a saved target before it can price the route." },
        ],
      };
    }
    if (plan?.stage === "path") {
      return {
        heading: "Price the path",
        cards: [
          { icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "Which route costs least?", subtitle: "Tax now vs exposure longer", message: "Compare the routes. Which one has the lowest explicit cost, and what exposure risk does it keep?" },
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
          { icon: "M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z", label: "Summarize my policy", subtitle: "One page I can reread", message: "Summarize my decision policy, route and watch conditions as a concise decision record." },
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
    // Legacy route, product-scoped: cash is analyzed against the user's current
    // book and policy. No name generation, no target proposal.
    const sector = biggestSector(holdings);
    const cards: Card[] = [
      { icon: "M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z", label: "What would cash change?", subtitle: "Exposure before action", message: "If I hold new cash for now, what changes in concentration, risk, currency exposure, and policy drift versus my current portfolio?" },
      { icon: "M5 3v4M3 5h4M6 17v4m-2-2h4m5-16l2.286 6.857L21 12l-5.714 2.143L13 21l-2.286-6.857L5 12l5.714-2.143L13 3z", label: "Against my policy", subtitle: "Bands closer or offside", message: "Compare cash against my written target policy. Which bands get closer, which stay offside, and what remains undecided?" },
    ];
    if (sector) {
      const pct = (sector.pct * 100).toFixed(0);
      cards.push({ icon: "M4 6h16M4 12h8m-8 6h16", label: `You're ${pct}% in ${sector.name}`, subtitle: "How cash changes the read", message: `My portfolio is ${pct}% ${sector.name}. Show how much new cash would reduce that concentration if it stayed uninvested first, before I choose a target.` });
    } else {
      cards.push({ icon: "M4 6h16M4 12h8m-8 6h16", label: "Exposure before action", subtitle: "Sectors, factors, currencies", message: "Show my current sector, factor and currency exposure before I decide what this cash is for." });
    }
    cards.push({ icon: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z", label: "Phase vs hold cash", subtitle: "Compare consequences", message: "Compare the consequences of phasing into my existing target versus holding cash: risk, opportunity cost, tax complexity and revisit dates." });
    return { heading: "Place cash inside the plan", cards: cards.slice(0, 4) };
  }

  // Default / research / analysis
  return {
    heading: "Ask Dawo anything",
    cards: [
      { icon: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2", label: "Review my portfolio", subtitle: "Full diagnostic with priorities", message: "Give me a comprehensive portfolio review. Lead with the single most important finding." },
      { icon: "M15 12a3 3 0 11-6 0 3 3 0 016 0z", label: "Deep dive on a stock", subtitle: "Pick any ticker", message: "Give me a deep dive on NVDA. Is the valuation justified, what's the bear case, and what would break the thesis?" },
      { icon: "M13 10V3L4 14h7v7l9-11h-7z", label: "Crash-test my portfolio", subtitle: "What if markets drop?", message: "Run all stress test scenarios on my portfolio (2020 COVID, 2008 crisis, rate shock, tech crash). What's my worst case?" },
      { icon: "M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z", label: "Set watch triggers", subtitle: "What would bring me back", message: "Turn the biggest risks in this review into watch conditions: drift bands, thesis breaks, tax dates and portfolio changes." },
    ],
  };
}

export function EmptyState(props: Props) {
  const { onSend, onUpload, setArtifact } = props;
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const { heading, cards } = useMemo(() => buildCards(props), [
    props.screen, props.currentSymbol, props.holdings, props.hasPortfolio, props.isDemoSession, props.updatesInsight, props.planAssistantContext, props.reviewAssistantContext,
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
