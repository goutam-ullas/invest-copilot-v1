/**
 * deployIntent — a deterministic, client-side detector for the "I have $X to
 * put to work" moment in chat. Part of the Deploy wedge (the hybrid entry):
 * when a user types something like "I have $50k to deploy", we surface a
 * non-intrusive affordance that routes into the redesigned Deploy surface
 * pre-filled with the amount. Cheap + pure — NO LLM.
 *
 * Two conditions must BOTH hold to fire (so it doesn't false-fire on an
 * unrelated "$" mention):
 *   1. a parseable dollar amount   (e.g. "$50k", "50,000", "$1.5m", "$10000")
 *   2. deploy intent phrasing      (deploy / invest / put to work / where do
 *                                   I put / what should I do with …)
 *
 * Research-not-advice: detecting the intent only OFFERS the planner; the user
 * still authors the allocation downstream.
 */

// Amount: optional "$", digits with optional thousands-commas + decimals, then
// an optional k/m/thousand/million multiplier. Captured groups: [1]=number,
// [2]=optional unit.
const AMOUNT_RE =
  /\$?\s?(\d[\d,]*(?:\.\d+)?)\s?(k|m|thousand|million|b|billion)?\b/i;

// Intent: deploy phrasing. Kept tight so a bare "$" doesn't trigger. The
// "put … to work" arm allows a short gap (≤24 chars) between "put" and "to
// work" so the amount can sit in between ("put $7,500 to work").
const INTENT_RE =
  /(deploy|invest|put\b.{0,24}?\bto work|where (?:do|should) i put|what (?:do|should) i do with)/i;

/**
 * Parse a matched amount string + optional unit into a number of dollars.
 * Returns null when the result isn't a positive finite number.
 */
export function parseDeployAmount(numStr: string, unit?: string): number | null {
  if (!numStr) return null;
  const base = parseFloat(numStr.replace(/,/g, ""));
  if (!Number.isFinite(base) || base <= 0) return null;
  let mult = 1;
  switch ((unit || "").toLowerCase()) {
    case "k":
    case "thousand":
      mult = 1_000;
      break;
    case "m":
    case "million":
      mult = 1_000_000;
      break;
    case "b":
    case "billion":
      mult = 1_000_000_000;
      break;
    default:
      mult = 1;
  }
  const amount = base * mult;
  return Number.isFinite(amount) && amount > 0 ? Math.round(amount) : null;
}

/**
 * Detect a "I have $X to deploy" intent in an outgoing user message.
 * Returns the parsed dollar amount on a match, or null otherwise.
 */
export function detectDeployIntent(text: string): number | null {
  if (!text || typeof text !== "string") return null;
  const t = text.trim();
  if (!t) return null;
  // Both signals required: deploy phrasing AND a parseable amount.
  if (!INTENT_RE.test(t)) return null;
  const m = AMOUNT_RE.exec(t);
  if (!m) return null;
  return parseDeployAmount(m[1], m[2]);
}

/**
 * Compact human label for an amount, e.g. 50000 → "$50k", 1500000 → "$1.5M",
 * 7500 → "$7,500". Used in the affordance copy ("Open the deploy planner with
 * $50k →").
 */
export function formatDeployAmount(amount: number): string {
  if (!Number.isFinite(amount) || amount <= 0) return "$0";
  if (amount >= 1_000_000) {
    const m = amount / 1_000_000;
    return `$${Number.isInteger(m) ? m : m.toFixed(1)}M`;
  }
  if (amount >= 10_000 && amount % 1_000 === 0) {
    return `$${amount / 1_000}k`;
  }
  return `$${amount.toLocaleString("en-US")}`;
}
