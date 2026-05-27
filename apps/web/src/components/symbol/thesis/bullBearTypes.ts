/**
 * BullBearCase — the shape of a single bull/bear supporting case.
 *
 * Relocated here 2026-05-27 from the now-deleted `BullBearEvidence.tsx`
 * component. The component was dead (only the legacy ThesisTab rendered
 * it), but the TYPE is still consumed by the live scenario walkthrough
 * (ScenariosTab / ScenarioWalkthrough / ScenarioCard / scenarioFilters /
 * extractCases), so it lives in this tiny standalone module.
 */

export type BullBearCase = {
  title?: string | null;
  body?: string | null;
  peer_analog?: string | null;
  source_line?: string | null;
  /** Direct EDGAR link built from the filing's accession_no. When present
   *  the filing-excerpt pill becomes a clickable <a>; otherwise tooltip-only. */
  source_url?: string | null;
  /** Item 1A / Item 7 category tag (technology_risk, regulatory_tailwind, …)
   *  rendered as a small prefix on the filing-excerpt pill. */
  category?: string | null;
};
