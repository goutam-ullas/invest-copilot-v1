import type { BullBearCase } from "./BullBearEvidence";

/**
 * extractCases — normalise the many shapes a bull/bear case can arrive in
 * into a flat BullBearCase[] for rendering.
 *
 * Source preference (highest → lowest):
 *   1. enriched.items[]          — Phase 7.5+ bull_champion / adversarial_challenge
 *                                  precompute (title + body + peer_analog + filing source)
 *   2. enriched.rebuttals[]      — adversarial_challenge legacy shape
 *   3. enriched.reinforcements[] — bull_champion legacy shape
 *   4. fallback (narrative.bull_cases / bear_cases) — plain {title, body} structs
 *
 * The finalize_report `narrative.bull_cases` / `bear_cases` are frequently
 * EMPTY for Phase 7.5+ rows because the substantive content lives in the
 * `checklist_json.bull_champion` / `adversarial_challenge` precompute
 * structures. Any consumer that reads narrative-only will show blank cards;
 * always feed the enriched checklist source as the first arg.
 */
export function extractCases(enriched: any, fallback: any): BullBearCase[] {
  if (enriched && Array.isArray(enriched.items) && enriched.items.length > 0) {
    return enriched.items.map((it: any) => ({
      title: it.title || null,
      body: it.body || it.description || null,
      peer_analog: it.peer_analog || null,
      source_line: it.source_line || it.filing_evidence || null,
      source_url: it.source_url || null,
      category: it.category || null,
    }));
  }
  if (enriched && Array.isArray(enriched.rebuttals) && enriched.rebuttals.length > 0) {
    return enriched.rebuttals.map((r: any) => ({
      title: r.assumption_targeted || null,
      body: r.rebuttal || null,
      category: r.severity ? `${String(r.severity).toLowerCase()}-severity rebuttal` : "rebuttal",
    }));
  }
  if (enriched && Array.isArray(enriched.reinforcements) && enriched.reinforcements.length > 0) {
    return enriched.reinforcements.map((r: any) => ({
      title: r.assumption_reinforced || null,
      body: r.reinforcement || null,
      category: r.severity ? `${String(r.severity).toLowerCase()}-severity reinforcement` : "reinforcement",
    }));
  }
  if (Array.isArray(fallback)) {
    return fallback.map((c: any) =>
      typeof c === "string"
        ? { title: null, body: c }
        : { title: c?.title, body: c?.body, category: c?.category },
    );
  }
  return [];
}
