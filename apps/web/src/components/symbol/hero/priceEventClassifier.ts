/**
 * priceEventClassifier — Phase J2.
 *
 * Pure helpers that turn raw `earnings_events` rows + a guidance-direction
 * sequence into typed event markers ready for plotting on the price line.
 *
 * Three concerns:
 *
 *   1. Beat/miss/in-line classification from actual EPS vs consensus EPS.
 *      Threshold ±5% by default (a 5% surprise is the conventional cutoff
 *      for a "beat" call in sell-side commentary). Falls back to a neutral
 *      "reported" classification when consensus is missing.
 *
 *   2. Fiscal-quarter labeling. Many companies' fiscal calendars don't
 *      align with the ISO calendar (Apple Q3 = Apr-Jun); when
 *      `actual_json.fiscal_period` carries the issuer's own label that
 *      wins. Otherwise we fall back to ISO calendar quarter from the
 *      report_date as a safe approximation.
 *
 *   3. "Weeks ago" formatting for the legend. V3 mockup shows `w8`,
 *      `w17`, etc. — distance from today in trading-week units. Computed
 *      at render time so it stays current as the page is left open.
 */

export type EarningsClassification = "beat" | "in_line" | "miss" | "reported";

export type PriceEvent = {
  /** Stable id for React keying — `<kind>:<date>`. */
  id: string;
  /** ISO date "YYYY-MM-DD". The event is plotted at the closest priceSeries point. */
  date: string;
  /** Event family — drives color and which legend bucket it lands in. */
  kind: "earnings" | "guidance";
  /** For earnings: beat/in_line/miss/reported. For guidance: raised/lowered. */
  classification: EarningsClassification | "raised" | "lowered";
  /** Human label rendered in legend + tooltip (e.g. "Q3 FY26: beat"). */
  label: string;
  /** Tooltip detail (e.g. "Reported $2.18 vs consensus $2.10 — +3.8%"). */
  detail?: string | null;
  /** Market-adjusted price reaction to this event (chart_narrative). */
  reactionPct?: number | null;
  reactionClass?: "drove" | "muted" | "modest" | null;
};

const BEAT_THRESHOLD_PCT = 0.02; // > +2% surprise → "beat"
const MISS_THRESHOLD_PCT = -0.02; // < -2% surprise → "miss"

export function classifyEarningsSurprise(
  actualEps: number | null | undefined,
  consensusEps: number | null | undefined,
): EarningsClassification {
  if (
    typeof actualEps !== "number" ||
    !Number.isFinite(actualEps) ||
    typeof consensusEps !== "number" ||
    !Number.isFinite(consensusEps) ||
    consensusEps === 0
  ) {
    return "reported";
  }
  const surprise = (actualEps - consensusEps) / Math.abs(consensusEps);
  if (surprise >= BEAT_THRESHOLD_PCT) return "beat";
  if (surprise <= MISS_THRESHOLD_PCT) return "miss";
  return "in_line";
}

/**
 * Resolve the most useful "Q3 FY26" style label.
 *
 * Order of preference:
 *   1. `actual_json.fiscal_period` (e.g. "Q3 2026" — issuer's own label)
 *   2. Construct from explicit `actual_json.fiscal_quarter` + `fiscal_year`
 *   3. ISO-calendar fallback derived from the report_date (Q1=Jan-Mar, etc.)
 */
export function fiscalQuarterLabel(
  reportDate: string,
  actualJson: any | null | undefined,
): string {
  const fp = actualJson?.fiscal_period;
  if (typeof fp === "string" && fp.trim()) return fp.trim();

  const fq = actualJson?.fiscal_quarter ?? actualJson?.fiscalQuarter;
  const fy = actualJson?.fiscal_year ?? actualJson?.fiscalYear;
  if (typeof fq === "number" && typeof fy === "number") {
    return `Q${fq} FY${String(fy).slice(-2)}`;
  }
  if (typeof fq === "string" && /^Q[1-4]$/.test(fq) && typeof fy === "number") {
    return `${fq} FY${String(fy).slice(-2)}`;
  }

  // ISO fallback.
  try {
    const [yStr, mStr] = reportDate.split("-");
    const y = Number(yStr);
    const m = Number(mStr);
    if (Number.isFinite(y) && Number.isFinite(m) && m >= 1 && m <= 12) {
      const q = Math.floor((m - 1) / 3) + 1;
      return `Q${q} ${y}`;
    }
  } catch {
    /* fall through */
  }
  return reportDate;
}

export function weeksAgo(dateIso: string, now: Date = new Date()): number | null {
  try {
    const d = new Date(dateIso.slice(0, 10));
    if (Number.isNaN(d.getTime())) return null;
    const ms = now.getTime() - d.getTime();
    if (ms < 0) return null; // future date — shouldn't happen in past-event lists
    return Math.max(0, Math.round(ms / (1000 * 60 * 60 * 24 * 7)));
  } catch {
    return null;
  }
}

const CLASSIFICATION_LABEL: Record<PriceEvent["classification"], string> = {
  beat: "beat",
  in_line: "in-line",
  miss: "miss",
  reported: "reported",
  raised: "guide raise",
  lowered: "guide cut",
};

/**
 * Build the legend label like "Q3 FY26: beat".
 */
export function legendLabelFor(event: PriceEvent): string {
  const tag = CLASSIFICATION_LABEL[event.classification] ?? String(event.classification);
  if (event.kind === "guidance") {
    return tag.charAt(0).toUpperCase() + tag.slice(1);
  }
  return `${event.label}: ${tag}`;
}

/**
 * Pull the actual + consensus EPS out of an `earnings_events` row.
 *
 * The shape of `actual_json` varies by upstream provider. Common fields:
 *   - epsActual, epsEstimate (Finnhub)
 *   - actualEPS, estimatedEPS (FMP)
 *   - reported_eps, eps_estimate (some normalized rows)
 * Returns null on either side when not found.
 */
export function extractEpsPair(actualJson: any | null | undefined): {
  actual: number | null;
  consensus: number | null;
} {
  if (!actualJson || typeof actualJson !== "object") return { actual: null, consensus: null };
  const numericOrNull = (v: any): number | null =>
    typeof v === "number" && Number.isFinite(v) ? v : null;
  const actual =
    numericOrNull(actualJson.epsActual) ??
    numericOrNull(actualJson.actualEPS) ??
    numericOrNull(actualJson.reported_eps) ??
    numericOrNull(actualJson.eps_actual) ??
    null;
  const consensus =
    numericOrNull(actualJson.epsEstimate) ??
    numericOrNull(actualJson.estimatedEPS) ??
    numericOrNull(actualJson.eps_estimate) ??
    numericOrNull(actualJson.consensus_eps) ??
    null;
  return { actual, consensus };
}

/**
 * Build a list of past PriceEvent[] from earnings_events rows + an
 * optional guidance-direction sequence. Earnings come first, then
 * guidance (raise/cut only — "maintained" is omitted to avoid dot-spam).
 *
 * Guidance directions are paired against earnings rows by index — i.e.
 * directions[0] is paired with the most-recent earnings row, directions[1]
 * with the second-most-recent, and so on. This mirrors how
 * guidance_trajectory is produced server-side (most-recent first), so the
 * dates align without needing per-direction timestamps from the backend.
 */
export function buildPriceEvents(
  earningsRows: any[] | null | undefined,
  guidanceDirections: string[] | null | undefined,
): PriceEvent[] {
  const out: PriceEvent[] = [];
  if (!Array.isArray(earningsRows)) return out;

  // Sort newest first (the API already returns DESC, but enforce it).
  const sorted = [...earningsRows]
    .filter((r) => typeof r?.report_date === "string")
    .sort((a, b) => String(b.report_date).localeCompare(String(a.report_date)));

  for (let i = 0; i < sorted.length; i++) {
    const row = sorted[i];
    const date = String(row.report_date).slice(0, 10);
    const aj = row.actual_json || row.actualJson || null;
    const { actual, consensus } = extractEpsPair(aj);
    const classification = classifyEarningsSurprise(actual, consensus);
    const label = fiscalQuarterLabel(date, aj);
    let detail: string | null = null;
    if (actual != null && consensus != null && consensus !== 0) {
      const surprisePct = ((actual - consensus) / Math.abs(consensus)) * 100;
      detail = `Reported $${actual.toFixed(2)} vs consensus $${consensus.toFixed(2)} (${surprisePct >= 0 ? "+" : ""}${surprisePct.toFixed(1)}%)`;
    } else if (actual != null) {
      detail = `Reported $${actual.toFixed(2)} (no consensus)`;
    }
    out.push({
      id: `earnings:${date}`,
      date,
      kind: "earnings",
      classification,
      label,
      detail,
    });

    // Pair guidance direction at the same index, when present and not "maintained".
    if (Array.isArray(guidanceDirections) && i < guidanceDirections.length) {
      const dir = String(guidanceDirections[i] || "").toLowerCase();
      if (dir === "raised" || dir === "lowered") {
        out.push({
          id: `guidance:${date}`,
          date,
          kind: "guidance",
          classification: dir,
          label: `${label} guide`,
          detail: dir === "raised" ? "Forward guidance raised" : "Forward guidance lowered",
        });
      }
    }
  }
  return out;
}
