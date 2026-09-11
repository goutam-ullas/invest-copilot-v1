/**
 * Paste-your-holdings (connector plan, lever 4, 2026-09-11).
 *
 * A person who already has their holdings in ChatGPT, a note, a broker
 * statement or an email should be able to paste them and get an import
 * without a broker link. This turns free text into the CSV the existing
 * importer already accepts (symbol, quantity, avg_cost), deterministically
 * and with no model in the loop, so the result is a parse the person can
 * check on the confirmation table before anything is imported.
 *
 * Shapes handled: CSV with a header (passed through untouched); markdown
 * tables ("| NVDA | 120 | $95.50 |"); tab- or space-separated tables with
 * a header row; "NVDA 120 shares", "120 x NVDA @ 95.5", "NVDA: 120 @ $95.50",
 * "NVDA - 120 sh, avg cost 95.5", bullets and numbering. A line with no
 * ticker and quantity is skipped and named, never guessed.
 */

export type PastedHolding = { symbol: string; quantity: number; avg_cost: number | null; line: string };
export type PasteResult = { csv: string; rows: PastedHolding[]; skipped: string[]; changed: boolean };

const HEADER_WORDS = /\b(symbol|ticker|qty|quantity|shares?|units?|avg|average|cost|price|basis|value|weight|name|holding|position)\b/i;
const NOISE = /\b(shares?|shs?|sh|units?|of|x|at|avg|average|cost|basis|price|@)\b/gi;
const TICKER = /^[A-Z]{1,6}(?:[.\-][A-Z]{1,3})?$/;
const NUMBER = /^[-+]?\$?\d{1,3}(?:,\d{3})*(?:\.\d+)?%?$|^[-+]?\$?\d+(?:\.\d+)?%?$/;
const STOPWORDS = new Set(["i", "a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "my", "me", "we", "you", "it", "is", "are", "some", "note", "notes", "about", "for", "with", "from", "total", "cash", "usd", "eur", "gbp", "inc", "corp", "ltd", "plc", "co", "class", "stock", "fund", "etf", "hold", "holds", "have", "mostly", "also"]);

function isCsvWithHeader(text: string): boolean {
  const first = text.split(/\r?\n/).find((l) => l.trim());
  if (!first || !first.includes(",")) return false;
  const cells = first.split(",").map((c) => c.trim().toLowerCase());
  return cells.some((c) => /^(symbol|ticker)$/.test(c)) && cells.some((c) => /^(qty|quantity|shares|units)$/.test(c));
}

function toNumber(tok: string): number | null {
  const t = tok.replace(/[$,%]/g, "");
  if (!/^[-+]?\d+(?:\.\d+)?$/.test(t)) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

/** Split a line on pipes, tabs, commas, semicolons or two-plus spaces, then on
 *  single spaces, dropping empties. "@" and "x" survive as tokens. */
function tokens(line: string): string[] {
  const cleaned = line
    .replace(/^\s*[-*•\d]+[.)]?\s+(?=[A-Za-z$\d])/, "")     // bullets and numbering
    .replace(/[|\t;]/g, " ")
    .replace(/,(?=\s)/g, " ")                                // commas between fields, not thousands
    .replace(/:/g, " ")
    .replace(/\(|\)/g, " ");
  return cleaned.split(/\s+/).map((t) => t.trim()).filter(Boolean);
}

function parseLine(line: string): PastedHolding | null {
  if (!line.trim() || /^\s*\|?\s*[-:| ]+\s*\|?\s*$/.test(line)) return null;      // markdown separator rows
  const toks = tokens(line);
  if (toks.length === 0) return null;
  // A header row: words from the header vocabulary and no number.
  if (!toks.some((t) => NUMBER.test(t)) && toks.some((t) => HEADER_WORDS.test(t))) return null;
  let symbol: string | null = null;
  const nums: number[] = [];
  let costHint: number | null = null;
  for (let i = 0; i < toks.length; i++) {
    const t = toks[i];
    if (t === "@" || /^(avg|average|cost|basis|price|at)$/i.test(t)) {
      // the next number is the cost
      const nxt = toks.slice(i + 1).find((x) => NUMBER.test(x));
      const n = nxt ? toNumber(nxt) : null;
      if (n !== null) costHint = n;
      continue;
    }
    if (NUMBER.test(t)) {
      const n = toNumber(t);
      if (n !== null) nums.push(n);
      continue;
    }
    // A ticker is written in capitals ("NVDA") or, in a lowercase note, as a
    // short lowercase word ("nvda 120"); a mixed-case word ("Apple") is a name,
    // not a ticker, and common English words are never tickers.
    const mixed = /[a-z]/.test(t) && /[A-Z]/.test(t);
    const up = t.toUpperCase();
    if (!symbol && !mixed && TICKER.test(up) && !NOISE.test(t) && !STOPWORDS.has(t.toLowerCase())) symbol = up;
    NOISE.lastIndex = 0;
  }
  if (!symbol || nums.length === 0) return null;
  // Quantity: the first number that is not the cost hint; a "$" number is never the quantity.
  const dollarNums = new Set(toks.filter((t) => t.startsWith("$") || t.startsWith("+$")).map((t) => toNumber(t)));
  let quantity: number | null = null;
  let cost: number | null = costHint;
  for (const n of nums) {
    if (quantity === null && n !== costHint && !dollarNums.has(n) && n > 0 && Number.isInteger(n * 1000) ) { quantity = n; continue; }
    if (cost === null && n !== quantity && n > 0) cost = n;
  }
  if (quantity === null) return null;
  return { symbol, quantity, avg_cost: cost, line: line.trim() };
}

export function normalizePastedHoldings(text: string): PasteResult {
  const raw = text ?? "";
  if (isCsvWithHeader(raw)) return { csv: raw, rows: [], skipped: [], changed: false };
  const rows: PastedHolding[] = [];
  const skipped: string[] = [];
  for (const line of raw.split(/\r?\n/)) {
    if (!line.trim()) continue;
    const r = parseLine(line);
    if (r) rows.push(r);
    else if (!/^\s*\|?\s*[-:| ]+\s*\|?\s*$/.test(line) && !(tokens(line).some((t) => HEADER_WORDS.test(t)) && !tokens(line).some((t) => NUMBER.test(t)))) skipped.push(line.trim());
  }
  if (rows.length === 0) return { csv: raw, rows: [], skipped, changed: false };
  // One row per symbol: repeated lines add up (two lots pasted separately).
  const merged = new Map<string, PastedHolding>();
  for (const r of rows) {
    const m = merged.get(r.symbol);
    if (!m) { merged.set(r.symbol, { ...r }); continue; }
    const q = m.quantity + r.quantity;
    const cost = m.avg_cost != null && r.avg_cost != null ? (m.avg_cost * m.quantity + r.avg_cost * r.quantity) / q : (m.avg_cost ?? r.avg_cost);
    merged.set(r.symbol, { symbol: r.symbol, quantity: q, avg_cost: cost, line: `${m.line} + ${r.line}` });
  }
  const out = [...merged.values()];
  const csv = ["symbol,quantity,avg_cost", ...out.map((r) => `${r.symbol},${r.quantity},${r.avg_cost != null ? r.avg_cost : ""}`)].join("\n");
  return { csv, rows: out, skipped, changed: true };
}
