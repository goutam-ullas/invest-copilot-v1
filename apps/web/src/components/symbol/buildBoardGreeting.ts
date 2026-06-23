/**
 * buildBoardGreeting — the templated, network-free analyst opener the chat rail
 * posts when a symbol board opens. Turns a cold board into a started
 * conversation: the call, the one thing the Street is missing, the next
 * catalyst, and a few suggested moves. When the user arrived from an idea, it
 * leads with the pitch (why_now) so the deep-dive opens mid-thread.
 *
 * Pure — reads only the already-loaded verdict fields. No LLM call.
 */

import type { ResearchContext } from "@/components/opportunities/OpportunityCard";

export function buildBoardGreeting(
  symbol: string,
  research: any,
  context?: ResearchContext | null,
): { text: string; chips: string[] } | null {
  if (!research) return null;
  const view = String(research.analyst_view || research.view || "").toUpperCase();
  const ck = research.checklist_json || {};
  const conviction = research.conviction;
  const variant = ck.variant_perception || research.variant_perception || "";
  const ttc = ck.time_to_catalyst_days;

  const verdictPhrase =
    view === "POSITIVE" ? "I'm constructive"
    : view === "NEGATIVE" ? "I'm cautious"
    : view ? "I land balanced"
    : "Here's my read";
  const convPhrase =
    typeof conviction === "number"
      ? ` — ${conviction >= 70 ? "high" : conviction >= 45 ? "medium" : "low"} conviction`
      : "";

  const lines: string[] = [];
  if (context?.source === "opportunity" && context?.why_now) {
    lines.push(`You opened **${symbol}** from your ideas — ${context.why_now}`);
  }
  lines.push(`${verdictPhrase} on **${symbol}**${convPhrase}.`);
  if (variant) lines.push(`What I think consensus is missing: ${variant}`);
  if (typeof ttc === "number" && ttc > 0) lines.push(`Next catalyst is ~${ttc} days out.`);
  lines.push(
    "Ask me anything, push back on the call, or play with the model — I'll show how the fair value moves.",
  );

  const chips = [
    `What's the bear case for ${symbol}?`,
    `What would flip you to NEGATIVE on ${symbol}?`,
    `Test a scenario on ${symbol} and reprice the fair value`,
  ];

  return { text: lines.join("\n\n"), chips };
}
