"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { DemoPortfolios } from "@/components/beta/DemoPortfolios";
import { trackEvent } from "@/providers/PostHogProvider";
import { normalizePastedHoldings, type PasteResult } from "@/lib/pasteHoldings";
import { portfolioExtractScreenshot } from "@/lib/client";

// ─── Types ────────────────────────────────────────────────────────────────────

type ParsedRow = {
  line: number;
  symbol: string;
  qty: number | null;
  avg_cost: number | null;
  // Phase 7.33 — optional purchase date (ISO YYYY-MM-DD). Used by the
  // backend to split-adjust cost basis. Column name aliases handled by
  // the parser: `purchase_date`, `acquired_at`, `date_acquired`, etc.
  purchase_date: string | null;
  raw: string;
  error: string | null;
};

type TransactionRow = {
  line: number;
  symbol: string;
  action: string | null;
  qty: number | null;
  price: number | null;
  trade_date: string | null;
  raw: string;
  error: string | null;
};

type ParseResult = {
  rows: ParsedRow[];
  headerError: string | null;
  format: "positions" | "unknown";
};

type TransactionParseResult = {
  rows: TransactionRow[];
  headerError: string | null;
  format: "transactions";
};

type ImportMode = "merge" | "replace" | "append";
type AccountTarget = "primary" | "existing" | "new";

const IMPORT_MODES: { id: ImportMode; label: string; desc: string }[] = [
  { id: "merge", label: "Merge", desc: "Update existing positions, add new ones" },
  { id: "replace", label: "Replace", desc: "Delete all existing, start fresh" },
  { id: "append", label: "Append", desc: "Only add positions not already in portfolio" },
];

/* ── Name → account type inference (matches AccountCreateModal) ──────── */
const NAME_TYPE_MAP: [RegExp, string][] = [
  [/\broth\b/i, "roth_ira"],
  [/\b401\s*\(?k\)?\b/i, "401k"],
  [/\b403\s*\(?b\)?\b/i, "403b"],
  [/\bhsa\b/i, "hsa"],
  [/\b529\b/i, "529"],
  [/\btrad(itional)?\s*ira\b/i, "traditional_ira"],
  [/\bira\b/i, "traditional_ira"],
  [/\blisa\b/i, "lisa"],
  [/\bisa\b/i, "isa"],
  [/\bsipp\b/i, "sipp"],
  [/\bgia\b/i, "gia"],
  [/\bpea\b/i, "pea"],
  [/\btrust\b/i, "trust"],
  [/\bjoint\b/i, "joint"],
  [/\bcustodial\b|\bugma\b|\butma\b/i, "custodial"],
];

function inferAccountType(name: string): string | null {
  for (const [re, type] of NAME_TYPE_MAP) {
    if (re.test(name)) return type;
  }
  return null;
}

/* ── Tax classification helpers ──────────────────────────────────────── */
const TAX_FREE_TYPES = new Set(["roth_ira", "hsa", "529", "isa", "lisa", "tax_free_intl"]);
const TAX_DEFERRED_TYPES = new Set(["traditional_ira", "401k", "403b", "sipp", "tax_deferred_intl"]);

function getTaxInfo(accountType: string) {
  const cls = TAX_FREE_TYPES.has(accountType) ? "tax_free" : TAX_DEFERRED_TYPES.has(accountType) ? "tax_deferred" : "taxable";
  return {
    tax_free: { color: "#22c55e", label: "Tax-free", desc: "No tax on gains or qualified withdrawals" },
    tax_deferred: { color: "#eab308", label: "Tax-deferred", desc: "Tax paid on withdrawal, not on gains" },
    taxable: { color: "#888", label: "Taxable", desc: "Capital gains tax applies to realized gains" },
  }[cls]!;
}

// ─── CSV parser ───────────────────────────────────────────────────────────────

const SYMBOL_KEYS = ["symbol", "ticker", "stock"];
const QTY_KEYS = ["qty", "quantity", "shares", "units"];
const COST_KEYS = ["avg_cost", "cost", "price", "avg_price", "cost_basis", "average_cost"];
// Phase 7.33 — purchase date column aliases (must match the backend
// parser's _POSITIONS_COL_ALIASES to stay consistent).
const PURCHASE_DATE_KEYS = [
  "purchase_date", "acquired_at", "acquired_on", "acquired",
  "date_acquired", "date", "trade_date", "buy_date", "open_date",
];

function parseCsvText(text: string): ParseResult {
  const lines = text.trim().split(/\r?\n/).filter((l) => l.trim());
  if (lines.length === 0) return { rows: [], headerError: "Empty CSV", format: "unknown" };

  // Try to detect header row
  const rawHeader = lines[0].split(",").map((h) => h.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, ""));
  const symbolIdx = rawHeader.findIndex((h) => SYMBOL_KEYS.includes(h));
  const qtyIdx = rawHeader.findIndex((h) => QTY_KEYS.includes(h));
  const costIdx = rawHeader.findIndex((h) => COST_KEYS.includes(h));
  const purchaseDateIdx = rawHeader.findIndex((h) => PURCHASE_DATE_KEYS.includes(h));

  // If no recognisable header, try treating row 0 as data with positional columns (symbol,qty,avg_cost)
  const hasHeader = symbolIdx >= 0 || qtyIdx >= 0 || costIdx >= 0;
  const dataLines = hasHeader ? lines.slice(1) : lines;

  if (!hasHeader && lines.length > 0) {
    // Try positional: col 0 = symbol, col 1 = qty, col 2 = avg_cost
    const firstRow = lines[0].split(",");
    if (firstRow.length < 2) {
      return { rows: [], headerError: "Could not detect columns. Expected: symbol, qty, avg_cost (header row)", format: "unknown" };
    }
  }

  const resolvedSymbolIdx = hasHeader ? (symbolIdx >= 0 ? symbolIdx : 0) : 0;
  const resolvedQtyIdx = hasHeader ? (qtyIdx >= 0 ? qtyIdx : 1) : 1;
  const resolvedCostIdx = hasHeader ? (costIdx >= 0 ? costIdx : 2) : 2;

  const rows: ParsedRow[] = dataLines.map((line, i) => {
    const lineNum = hasHeader ? i + 2 : i + 1;
    const cols = line.split(",").map((c) => c.trim().replace(/^["']|["']$/g, ""));
    const rawSymbol = (cols[resolvedSymbolIdx] ?? "").toUpperCase().replace(/[^A-Z0-9.^-]/g, "");
    const rawQty = cols[resolvedQtyIdx] ?? "";
    const rawCost = cols[resolvedCostIdx] ?? "";
    // Phase 7.33 — purchase_date is always header-detected (never
    // positional), so it's only populated when the CSV has an
    // explicit column. Legacy 3-column files stay null.
    const rawPurchaseDate = hasHeader && purchaseDateIdx >= 0 ? (cols[purchaseDateIdx] ?? "") : "";

    if (!rawSymbol) {
      return { line: lineNum, symbol: "", qty: null, avg_cost: null, purchase_date: null, raw: line, error: "Missing symbol" };
    }

    const qty = rawQty ? parseFloat(rawQty.replace(/[$,]/g, "")) : null;
    const avg_cost = rawCost ? parseFloat(rawCost.replace(/[$,]/g, "")) : null;

    if (rawQty && (isNaN(qty!) || qty! <= 0)) {
      return { line: lineNum, symbol: rawSymbol, qty: null, avg_cost: null, purchase_date: null, raw: line, error: `Invalid quantity "${rawQty}"` };
    }
    if (rawCost && (isNaN(avg_cost!) || avg_cost! < 0)) {
      return { line: lineNum, symbol: rawSymbol, qty, avg_cost: null, purchase_date: null, raw: line, error: `Invalid avg_cost "${rawCost}"` };
    }

    return { line: lineNum, symbol: rawSymbol, qty: qty ?? null, avg_cost: avg_cost ?? null, purchase_date: rawPurchaseDate || null, raw: line, error: null };
  }).filter((r) => r.symbol || r.error); // drop fully blank rows

  return { rows, headerError: null, format: "positions" };
}

// ─── Transaction CSV parser ──────────────────────────────────────────────────

const ACTION_KEYS = ["action", "type", "side", "transaction_type"];
const PRICE_KEYS = ["price", "cost", "amount", "unit_price"];
const DATE_KEYS = ["date", "trade_date", "transaction_date", "settlement_date"];

function parseTransactionCsv(text: string): TransactionParseResult {
  const lines = text.trim().split(/\r?\n/).filter((l) => l.trim());
  if (lines.length === 0) return { rows: [], headerError: "Empty CSV", format: "transactions" };

  const rawHeader = lines[0].split(",").map((h) => h.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, ""));
  const symbolIdx = rawHeader.findIndex((h) => SYMBOL_KEYS.includes(h));
  const actionIdx = rawHeader.findIndex((h) => ACTION_KEYS.includes(h));
  const qtyIdx = rawHeader.findIndex((h) => QTY_KEYS.includes(h));
  const priceIdx = rawHeader.findIndex((h) => PRICE_KEYS.includes(h));
  const dateIdx = rawHeader.findIndex((h) => DATE_KEYS.includes(h));

  const hasHeader = symbolIdx >= 0 || actionIdx >= 0 || dateIdx >= 0;
  const dataLines = hasHeader ? lines.slice(1) : lines;

  // Positional fallback: symbol, action, qty, price, trade_date
  const rSymbol = hasHeader && symbolIdx >= 0 ? symbolIdx : 0;
  const rAction = hasHeader && actionIdx >= 0 ? actionIdx : 1;
  const rQty = hasHeader && qtyIdx >= 0 ? qtyIdx : 2;
  const rPrice = hasHeader && priceIdx >= 0 ? priceIdx : 3;
  const rDate = hasHeader && dateIdx >= 0 ? dateIdx : 4;

  const rows: TransactionRow[] = dataLines.map((line, i) => {
    const lineNum = hasHeader ? i + 2 : i + 1;
    const cols = line.split(",").map((c) => c.trim().replace(/^["']|["']$/g, ""));
    const symbol = (cols[rSymbol] ?? "").toUpperCase().replace(/[^A-Z0-9.^-]/g, "");
    const action = (cols[rAction] ?? "").toLowerCase();
    const rawQty = cols[rQty] ?? "";
    const rawPrice = cols[rPrice] ?? "";
    const rawDate = cols[rDate] ?? "";

    if (!symbol) return { line: lineNum, symbol: "", action: null, qty: null, price: null, trade_date: null, raw: line, error: "Missing symbol" };
    if (!action || !["buy", "sell"].includes(action)) return { line: lineNum, symbol, action, qty: null, price: null, trade_date: null, raw: line, error: `Action must be "buy" or "sell"` };

    const qty = rawQty ? parseFloat(rawQty.replace(/[$,]/g, "")) : null;
    const price = rawPrice ? parseFloat(rawPrice.replace(/[$,]/g, "")) : null;

    if (!qty || isNaN(qty) || qty <= 0) return { line: lineNum, symbol, action, qty: null, price: null, trade_date: null, raw: line, error: "Invalid quantity" };

    return { line: lineNum, symbol, action, qty, price, trade_date: rawDate || null, raw: line, error: null };
  }).filter((r) => r.symbol || r.error);

  return { rows, headerError: null, format: "transactions" };
}

// ─── Component ────────────────────────────────────────────────────────────────

/**
 * Upload response — what the backend returns from POST /portfolio/import-csv.
 * We surface this in the success summary so the user sees "Imported N
 * holdings, K skipped" instead of a silent close.
 */
export type CsvUploadResult = {
  ok?: boolean;
  imported?: number;
  rows_upserted?: number;
  rows_inserted?: number;
  skipped?: string[];
  errors?: string[];
  warnings?: string[];
  format?: string;
};

interface Props {
  /**
   * Optional external busy flag. Most callers should leave this as
   * `false` — the modal manages its own `submitting` state during
   * upload. The prop is kept for callers that want to disable the
   * import button from outside (e.g. while a sibling broker-connect
   * is in flight).
   */
  busy: boolean;
  /**
   * Upload handler. May return the backend response so the modal can
   * render a success summary ("Imported N holdings, K warnings").
   * Returning void is still supported for back-compat.
   */
  onUpload: (file: File, mode?: string, accountId?: string | null, accountType?: string | null) => Promise<CsvUploadResult | void>;
  onClose: () => void;
  planTier?: string;
  accounts?: string[];
  isDemoSession?: boolean;
}

type ImportTab = "holdings" | "transactions";

// Phase 7.33 — template now demonstrates the optional `purchase_date`
// column. Legacy 3-column CSVs still import cleanly (the parser
// detects the header and skips purchase_date when absent).
const TEMPLATE_CSV = "symbol,qty,avg_cost,purchase_date\nAAPL,10,180.50,2020-01-15\nMSFT,5,340.00,\nNVDA,8,780.25,2022-03-10\nGOOGL,15,155.00,\nHSBA.L,200,6.45,\n";
const TEMPLATE_TXN_CSV = "symbol,action,qty,price,trade_date\nAAPL,buy,10,180.50,2024-01-15\nMSFT,buy,5,340.00,2024-02-10\nAAPL,sell,3,195.00,2024-06-20\n";

export default function CsvUploadModal({ busy, onUpload, onClose, planTier, accounts, isDemoSession }: Props) {
  const [importTab, setImportTab] = useState<ImportTab>("holdings");
  const [mode, setMode] = useState<"file" | "paste" | "demo">(isDemoSession ? "demo" : "file");
  const [dragging, setDragging] = useState(false);
  const [pasteTextState, setPasteText] = useState("");
  const pasteText = pasteTextState;
  const [pasteRead, setPasteRead] = useState<PasteResult | null>(null);
  const [preview, setPreview] = useState<ParseResult | null>(null);
  const [txnPreview, setTxnPreview] = useState<TransactionParseResult | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [importMode, setImportMode] = useState<ImportMode>("merge");
  const [accountTarget, setAccountTarget] = useState<AccountTarget>("primary");
  const [accountName, setAccountName] = useState("");
  const [selectedAccount, setSelectedAccount] = useState("");
  const [screenshotFiles, setScreenshotFiles] = useState<File[]>([]);
  // Counter — not a boolean — because the user may drop N screenshots
  // and we fire one extraction per file in parallel. A boolean would
  // flip to `false` as soon as the FIRST one finishes, even though the
  // others were still in flight; the user saw the "X holdings ready"
  // counter tick up silently with no indication of when all images
  // were done. The counter increments at the start of each
  // extraction and decrements in `finally`. `extracting > 0` means at
  // least one image is still being processed.
  const [extracting, setExtracting] = useState(0);
  const [extractingTotal, setExtractingTotal] = useState(0);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [selectedDemo, setSelectedDemo] = useState<{ name: string; csv: string } | null>(null);
  const [accountType, setAccountType] = useState("taxable");
  const [inferredType, setInferredType] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Internal submission state — the modal owns the lifecycle of its
  // own import. Parents may still pass `busy` to lock the button for
  // external reasons (e.g. a sibling broker connect in flight) but
  // the import progress + success summary are local.
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<CsvUploadResult | null>(null);
  // Synthetic progress step that ticks every ~3s during a long
  // upload so the user sees the modal is alive. Backend doesn't
  // stream progress so we cycle through plausible stage labels.
  const [progressStep, setProgressStep] = useState(0);
  useEffect(() => {
    if (!submitting) {
      setProgressStep(0);
      return;
    }
    const t = setInterval(() => setProgressStep((s) => Math.min(s + 1, 4)), 4000);
    return () => clearInterval(t);
  }, [submitting]);

  const PROGRESS_LABELS = [
    "Uploading file…",
    "Parsing rows…",
    "Resolving symbols…",
    "Fetching prices…",
    "Finalizing…",
  ];

  const isAdvisor = planTier === "advisor";
  const isPro = planTier === "pro" || planTier === "investor" || isAdvisor;
  // Non-MAIN accounts for the existing account picker
  const clientAccounts = (accounts ?? []).filter(a => a !== "primary");

  // 2026-05-17 — disclosure state for the redesign. Format guide +
  // Advanced options (account targeting + import mode) are collapsed
  // by default; the drop zone is the visual centerpiece. Auto-open
  // Advanced for Pro users with multi-account so they don't need an
  // extra click to pick a destination.
  const [showFormatDetails, setShowFormatDetails] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState<boolean>(() => isPro && clientAccounts.length > 0);

  // Infer account type from new account name
  useEffect(() => {
    if (accountTarget === "new") {
      const detected = inferAccountType(accountName);
      if (detected) {
        setAccountType(detected);
        setInferredType(true);
      } else {
        setInferredType(false);
      }
    }
  }, [accountName, accountTarget]);

  const isTransactions = importTab === "transactions";

  const switchImportTab = useCallback((t: ImportTab) => {
    setImportTab(t);
    setSelectedFile(null);
    setPreview(null);
    setTxnPreview(null);
    setPasteText("");
    setError(null);
    setMode("file");
  }, []);

  const downloadTemplate = useCallback(() => {
    const csv = isTransactions ? TEMPLATE_TXN_CSV : TEMPLATE_CSV;
    const name = isTransactions ? "transactions_template.csv" : "portfolio_template.csv";
    const blob = new Blob([csv], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  }, [isTransactions]);

  function handleFile(file: File) {
    setError(null);
    // Route image files to screenshot extraction
    const isImage = file.type.startsWith("image/") || /\.(png|jpe?g|webp|gif|bmp|heic)$/i.test(file.name);
    if (isImage) {
      setSelectedFile(null);
      handleScreenshot(file);
      return;
    }
    setSelectedFile(file);
    setScreenshotFiles([]);
    setExtractError(null);
    setPreview(null);
    setTxnPreview(null);
    const reader = new FileReader();
    reader.onload = (e) => {
      const text = e.target?.result as string;
      if (isTransactions) {
        setTxnPreview(parseTransactionCsv(text));
      } else {
        setPreview(parseCsvText(text));
      }
    };
    reader.readAsText(file);
  }

  function handlePasteChange(text: string) {
    setPasteText(text);
    setSelectedFile(null);
    setError(null);
    if (text.trim()) {
      if (isTransactions) {
        setTxnPreview(parseTransactionCsv(text));
        setPreview(null);
        setPasteRead(null);
      } else {
        // Free text (a ChatGPT table, a note, a statement) becomes the
        // importer's CSV first; a CSV with a header passes through untouched.
        const norm = normalizePastedHoldings(text);
        setPasteRead(norm.changed || norm.skipped.length ? norm : null);
        setPreview(parseCsvText(norm.changed ? norm.csv : text));
        setTxnPreview(null);
      }
    } else {
      setPreview(null);
      setTxnPreview(null);
    }
  }

  async function handleScreenshot(file: File) {
    setScreenshotFiles((prev) => [...prev, file]);
    setExtractError(null);
    setExtracting((c) => c + 1);
    setExtractingTotal((t) => t + 1);
    try {
      const result = await portfolioExtractScreenshot(file);
      if (!result.ok || !result.rows || result.rows.length === 0) {
        setExtractError(result.error || "Could not extract portfolio data. Try a clearer screenshot.");
        // Remove the file we just added since extraction failed
        setScreenshotFiles((prev) => prev.filter((f) => f !== file));
        // counter decrement happens in finally
        return;
      }
      const extractedRows = result.rows!;
      if (result.format === "transactions") {
        setImportTab("transactions");
        setTxnPreview((prev) => {
          const existingRows = prev?.rows ?? [];
          const offset = existingRows.length;
          const newRows: TransactionRow[] = extractedRows.map((r: any, i: number) => ({
            line: offset + i + 1,
            symbol: r.symbol || "",
            action: r.action || "buy",
            qty: r.qty ?? null,
            price: r.price ?? null,
            trade_date: r.trade_date || "",
            raw: `${r.symbol},${r.action},${r.qty},${r.price},${r.trade_date}`,
            error: !r.symbol ? "Missing symbol" : r.qty == null ? "Missing qty" : null,
          }));
          return { headerError: null, format: "transactions", rows: [...existingRows, ...newRows] };
        });
      } else {
        setImportTab("holdings");
        setPreview((prev) => {
          const existingRows = prev?.rows ?? [];
          const offset = existingRows.length;
          const newRows: ParsedRow[] = extractedRows.map((r: any, i: number) => ({
            line: offset + i + 1,
            symbol: r.symbol || "",
            qty: r.qty ?? null,
            avg_cost: r.avg_cost ?? null,
            purchase_date: r.purchase_date || null,
            raw: `${r.symbol},${r.qty},${r.avg_cost ?? 0}`,
            error: !r.symbol ? "Missing symbol" : r.qty == null ? "Missing qty" : null,
          }));
          return { headerError: null, format: "positions", rows: [...existingRows, ...newRows] };
        });
      }
      trackEvent("screenshot_extracted", { format: result.format, row_count: result.row_count, total_screenshots: screenshotFiles.length + 1 });
    } catch (e: any) {
      setExtractError(e?.message || "Screenshot extraction failed");
    } finally {
      setExtracting((c) => {
        const next = Math.max(0, c - 1);
        // When the last in-flight extraction finishes, reset the
        // "total kicked off" counter so the next drop starts fresh.
        if (next === 0) setExtractingTotal(0);
        return next;
      });
    }
  }

  async function handleSubmit() {
    setError(null);
    if (!isTransactions && accountTarget === "new" && !accountName.trim()) {
      setError("Enter an account name for the new account.");
      return;
    }
    if (!isTransactions && accountTarget === "existing" && !selectedAccount) {
      setError("Select an account to import into.");
      return;
    }
    let file: File;
    if (mode === "file" && screenshotFiles.length > 0) {
      // Screenshot extraction: convert extracted preview data back to CSV for the import pipeline
      if (isTransactions && txnPreview) {
        const validRows = txnPreview.rows.filter((r) => !r.error);
        if (validRows.length === 0) { setError("All rows have errors. Fix the issues shown in the preview above and try again."); return; }
        const csv = "symbol,action,qty,price,trade_date\n" + validRows.map((r) => `${r.symbol},${r.action},${r.qty},${r.price},${r.trade_date}`).join("\n");
        file = new File([csv], "screenshot_transactions.csv", { type: "text/csv" });
      } else if (preview) {
        const validRows = preview.rows.filter((r) => !r.error);
        if (validRows.length === 0) { setError("All rows have errors. Fix the issues shown in the preview above and try again."); return; }
        // Phase 7.33 — only include purchase_date in the re-emitted
        // CSV when at least one row carries a date. Preserves the
        // 3-column schema for screenshot imports that don't capture
        // dates; adds the 4th column when the user explicitly filled
        // it in the preview grid.
        const hasDates = validRows.some((r) => r.purchase_date);
        const header = hasDates
          ? "symbol,qty,avg_cost,purchase_date\n"
          : "symbol,qty,avg_cost\n";
        const csv = header + validRows.map((r) => {
          const base = `${r.symbol},${r.qty ?? 0},${r.avg_cost ?? 0}`;
          return hasDates ? `${base},${r.purchase_date ?? ""}` : base;
        }).join("\n");
        file = new File([csv], "screenshot_import.csv", { type: "text/csv" });
      } else {
        setError("No extracted data. Upload a screenshot first."); return;
      }
    } else if (mode === "paste") {
      let pasteText = pasteTextState;
      if (!pasteText.trim()) { setError("Paste your holdings first: a table from ChatGPT, a note, or a CSV."); return; }
      if (isTransactions) {
        const result = parseTransactionCsv(pasteText);
        if (result.headerError) { setError(result.headerError); return; }
        if (result.rows.filter((r) => !r.error).length === 0) { setError("All rows have errors. Fix the issues shown in the preview above and try again."); return; }
      } else {
        const norm = normalizePastedHoldings(pasteText);
        if (norm.changed) pasteText = norm.csv;
        const result = parseCsvText(pasteText);
        if (result.headerError) { setError(result.headerError); return; }
        if (result.rows.filter((r) => !r.error).length === 0) { setError("All rows have errors. Fix the issues shown in the preview above and try again."); return; }
      }
      const filename = isTransactions ? "transactions.csv" : "portfolio.csv";
      file = new File([pasteText], filename, { type: "text/csv" });
    } else {
      if (!selectedFile) { setError("Select a CSV file first."); return; }
      file = selectedFile;
    }
    try {
      const backendMode = isTransactions ? "merge" : importMode;
      const accountId = !isTransactions && accountTarget === "new"
        ? accountName.trim().toUpperCase().replace(/\s+/g, "_")
        : !isTransactions && accountTarget === "existing"
          ? selectedAccount
          : null;
      setSubmitting(true);
      setError(null);
      const response = await onUpload(file, backendMode, accountId, accountType || null);
      trackEvent("portfolio_uploaded", { mode: importMode, accountTarget, type: importTab, accountType });

      // If the caller returned the backend payload, show a brief
      // success summary before closing. Otherwise close immediately
      // (back-compat for callers that haven't been migrated).
      if (response && typeof response === "object") {
        setResult(response);
        setSubmitting(false);
        // Auto-close after 2s so the user sees the summary without
        // having to click. They can click Done immediately to close
        // sooner.
        window.setTimeout(() => onClose(), 2000);
      } else {
        setSubmitting(false);
        onClose();
      }
    } catch (e: any) {
      setSubmitting(false);
      setError(e?.message || "Upload failed");
    }
  }

  const activePreview = isTransactions ? txnPreview : preview;
  const validCount = activePreview?.rows.filter((r: any) => !r.error).length ?? 0;
  const errorCount = activePreview?.rows.filter((r: any) => !!r.error).length ?? 0;

  // Button label reflects import mode + account target
  const itemLabel = isTransactions ? "transaction" : "holding";
  const targetLabel = accountTarget === "new" && accountName.trim()
    ? ` to ${accountName.trim()}`
    : accountTarget === "existing" && selectedAccount
      ? ` to ${selectedAccount}`
      : "";
  // Combined "is the import in flight?" flag — true if either an
  // external caller signalled busy OR the modal's own submitting
  // state is active.
  const isBusy = busy || submitting;

  const buttonLabel = isBusy
    ? (PROGRESS_LABELS[progressStep] || "Importing...")
    : extracting > 0
      // While any screenshot is still being processed, the count of
      // valid rows is climbing — clicking Import now would only import
      // what's finished so far. Label tells the user to wait.
      ? extractingTotal > 1
        ? `Reading screenshots · ${extractingTotal - extracting}/${extractingTotal}…`
        : "Reading screenshot…"
      : isTransactions
        ? validCount > 0 ? `Import ${validCount} ${itemLabel}${validCount !== 1 ? "s" : ""}` : "Import transactions"
        : validCount > 0
          ? `Import ${validCount} ${itemLabel}${validCount !== 1 ? "s" : ""}${targetLabel}`
          : "Import";

  // Escape closes the modal — but never during submission, so a mid-
  // upload Escape doesn't dismiss the only window showing the user
  // their import is alive.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape" && !submitting) onClose();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [submitting, onClose]);

  return (
    <div
      className="modalBackdrop"
      onClick={(e) => {
        // Backdrop click closes — UNLESS the upload is in flight.
        // Accidental backdrop clicks mid-upload were dismissing the
        // only window showing the user the import was progressing.
        if (e.target === e.currentTarget && !submitting) onClose();
      }}
    >
      <div className="modalCard csvUploadModal">
        {/* Header */}
        <div className="csvUploadHeader">
          <div>
            <div className="csvUploadTitle rd-display">Import portfolio</div>
            <div className="csvUploadSub">
              {isTransactions
                ? "Upload a CSV of your trade history for cost-basis + MWR calculations."
                : "Drop a CSV file or screenshot from your broker."}
            </div>
          </div>
          <button
            className="csvUploadClose"
            onClick={onClose}
            aria-label="Close"
            disabled={submitting}
            style={submitting ? { opacity: 0.4, cursor: "not-allowed" } : undefined}
          >
            ✕
          </button>
        </div>

        {/* Holdings / Transactions tab — disabled mid-upload so a
            stray tap doesn't wipe the preview while the import is
            in flight. */}
        <div className="csvTabSelector">
          <button
            className={`csvTab ${importTab === "holdings" ? "csvTabActive" : ""}`}
            onClick={() => switchImportTab("holdings")}
            disabled={submitting}
          >
            Holdings
          </button>
          <button
            className={`csvTab ${importTab === "transactions" ? "csvTabActive" : ""}`}
            onClick={() => switchImportTab("transactions")}
            disabled={submitting}
          >
            Transactions
          </button>
        </div>

        {/* Surface what the transactions tab does. Previously this was
            buried inside the Advanced disclosure and many first-time
            users never saw it. */}
        {isTransactions && (
          <div
            style={{
              padding: "10px 12px",
              background: "rgba(51,136,204,0.06)",
              border: "1px solid rgba(51,136,204,0.18)",
              borderRadius: 6,
              fontSize: "0.78rem",
              color: "var(--muted)",
              lineHeight: 1.5,
              marginBottom: 4,
            }}
          >
            Transactions are <strong style={{ color: "var(--text)" }}>added to</strong> your existing history (never replaced). This enables money-weighted return (MWR) calculations and cost-basis tracking.
          </div>
        )}

        {/* ─── INPUT AREA: drop zone (default) / paste / demo ────────────
         *  2026-05-17 — drop zone promoted to be the first thing the
         *  user sees after the tabs. The Format guide + account/mode
         *  controls moved into collapsed disclosures below. */}

        {/* File / Screenshot upload (unified) */}
        {mode === "file" && (
          <>
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,text/csv,image/*"
              multiple
              style={{ display: "none" }}
              onChange={(e) => {
                const files = e.target.files;
                if (files) {
                  for (let i = 0; i < files.length; i++) handleFile(files[i]);
                }
                e.currentTarget.value = "";
              }}
            />
            {/* Screenshot file list */}
            {screenshotFiles.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 4, marginBottom: 8 }}>
                {screenshotFiles.map((f, i) => (
                  <div key={`${f.name}-${i}`} style={{ display: "flex", alignItems: "center", gap: 8, padding: "4px 0" }}>
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="var(--accent)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                      <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/>
                    </svg>
                    <span style={{ fontSize: "0.8rem", color: "var(--text)", flex: 1 }}>{f.name}</span>
                    <button
                      style={{ background: "none", border: "none", color: "var(--muted)", cursor: "pointer", fontSize: "0.72rem", padding: "2px 4px" }}
                      title="Remove this screenshot"
                      onClick={() => {
                        setScreenshotFiles((prev) => prev.filter((_, j) => j !== i));
                        // If removing last screenshot, clear preview
                        if (screenshotFiles.length <= 1) {
                          setPreview(null);
                          setTxnPreview(null);
                        }
                      }}
                    >
                      ✕
                    </button>
                  </div>
                ))}
              </div>
            )}
            {/* Drop zone — shown when no CSV selected and not mid-extraction */}
            {!extracting && !selectedFile && (
              <div
                className={`csvDropZone ${dragging ? "csvDropZoneDragging" : ""}`}
                onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  const files = e.dataTransfer.files;
                  for (let i = 0; i < files.length; i++) handleFile(files[i]);
                }}
                onClick={() => fileInputRef.current?.click()}
                style={screenshotFiles.length > 0 ? { padding: "16px 24px" } : undefined}
              >
                {screenshotFiles.length > 0 ? (
                  <div className="csvDropZonePlaceholder">
                    <div className="csvDropZoneLabel" style={{ fontSize: "0.82rem" }}>+ Add another screenshot</div>
                    <div className="csvDropZoneHint">Drop or click to add more pages</div>
                  </div>
                ) : (
                  <div className="csvDropZonePlaceholder">
                    <div className="csvDropZoneIcon">↑</div>
                    <div className="csvDropZoneLabel">Drop a CSV or screenshot here</div>
                    <div className="csvDropZoneHint">CSV file, or one or more screenshots of your broker, spreadsheet, or any table</div>
                  </div>
                )}
              </div>
            )}
            {/* CSV file selected */}
            {!extracting && selectedFile && (
              <div
                className={`csvDropZone csvDropZoneHasFile`}
                onClick={() => fileInputRef.current?.click()}
                style={{ cursor: "pointer" }}
              >
                <div className="csvDropZoneFileInfo">
                  <span className="csvDropZoneFileIcon">📄</span>
                  <div>
                    <div className="csvDropZoneFileName">{selectedFile.name}</div>
                    <div className="csvDropZoneFileMeta">{(selectedFile.size / 1024).toFixed(1)} KB · click to change</div>
                  </div>
                </div>
              </div>
            )}
            {extracting > 0 && (
              <div className="csvDropZone" style={{ cursor: "default", display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 10, padding: "28px 16px" }}>
                <div
                  style={{
                    width: 24,
                    height: 24,
                    border: "2px solid rgba(26,143,212,0.30)",
                    borderTopColor: "var(--accent, #1A8FD4)",
                    borderRadius: "50%",
                    animation: "spin 0.9s linear infinite",
                  }}
                />
                <div style={{ fontSize: "0.9rem", fontWeight: 600, color: "var(--text)" }}>
                  {extractingTotal > 1
                    ? `Reading screenshots · ${extractingTotal - extracting} of ${extractingTotal} done`
                    : "Reading screenshot…"}
                </div>
                <div style={{ fontSize: "0.74rem", color: "var(--muted)", textAlign: "center" }}>
                  Each takes ~10–30 seconds. {validCount > 0 ? `${validCount} ${isTransactions ? "transaction" : "holding"}${validCount === 1 ? "" : "s"} extracted so far — count will keep climbing until all images finish.` : "We'll show you the rows to review before importing."}
                </div>
              </div>
            )}
            {extractError && (
              <div className="csvUploadError" style={{ marginTop: 8 }}>
                {extractError}
                <button
                  style={{ marginLeft: 12, background: "none", border: "1px solid var(--border)", borderRadius: 6, color: "var(--text)", padding: "3px 10px", cursor: "pointer", fontSize: "0.78rem" }}
                  onClick={() => setExtractError(null)}
                >
                  Dismiss
                </button>
              </div>
            )}
          </>
        )}

        {/* Paste input — inline format hint avoids the two-click
            discovery problem when users land on this tab cold. */}
        {mode === "paste" && (
          <div>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 12,
                marginBottom: 8,
                padding: "8px 10px",
                background: "var(--bg-inset)",
                border: "1px solid var(--border, rgba(255,255,255,0.08))",
                borderRadius: 6,
                fontSize: "0.74rem",
                color: "var(--muted)",
              }}
            >
              <span>
                {isTransactions
                  ? "Required: symbol, action (buy/sell), qty, price, trade_date"
                  : "Paste a CSV, a table from ChatGPT, or lines like “NVDA 120 @ 95.50”; check the rows below before importing"}
              </span>
              <button
                type="button"
                onClick={() => {
                  const csv = isTransactions ? TEMPLATE_TXN_CSV : TEMPLATE_CSV;
                  const blob = new Blob([csv], { type: "text/csv" });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = isTransactions ? "transactions_template.csv" : "portfolio_template.csv";
                  a.click();
                  URL.revokeObjectURL(url);
                }}
                style={{
                  background: "none",
                  border: "none",
                  color: "var(--accent, #1A8FD4)",
                  cursor: "pointer",
                  fontSize: "inherit",
                  fontFamily: "inherit",
                  padding: 0,
                  whiteSpace: "nowrap",
                }}
              >
                Download template
              </button>
            </div>
            <textarea
              className="csvPasteArea"
              placeholder={isTransactions
                ? "symbol,action,qty,price,trade_date\nAAPL,buy,10,180.50,2024-01-15\nMSFT,buy,5,340,2024-02-10"
                : "symbol,qty,avg_cost\nAAPL,10,180\nMSFT,5,340\nNVDA,8,780"}
              value={pasteText}
              onChange={(e) => handlePasteChange(e.target.value)}
              rows={8}
              spellCheck={false}
            />
            {pasteRead && !isTransactions && (
              <div data-testid="paste-read" style={{ marginTop: 8, fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
                {pasteRead.changed
                  ? <>Read {pasteRead.rows.length} holding{pasteRead.rows.length === 1 ? "" : "s"} from your paste: {pasteRead.rows.map((r) => `${r.symbol} ${r.quantity}${r.avg_cost != null ? ` @ ${r.avg_cost}` : ""}`).join(", ")}. Check them in the preview below; nothing is imported until you confirm.</>
                  : <>No holdings could be read from that text.</>}
                {pasteRead.skipped.length > 0 && (
                  <div style={{ marginTop: 4 }}>Skipped, not guessed: {pasteRead.skipped.slice(0, 5).map((l) => `“${l.slice(0, 60)}”`).join("; ")}{pasteRead.skipped.length > 5 ? ` and ${pasteRead.skipped.length - 5} more` : ""}.</div>
                )}
              </div>
            )}
          </div>
        )}

        {/* Demo portfolios */}
        {mode === "demo" && (
          <DemoPortfolios
            loading={busy}
            selected={selectedDemo?.name ?? null}
            onSelect={(name, csv) => setSelectedDemo({ name, csv })}
          />
        )}


        {/* Preview — Holdings */}
        {!isTransactions && preview && preview.headerError && (
          <div className="csvUploadError">{preview.headerError}</div>
        )}
        {!isTransactions && preview && !preview.headerError && (
          <div className="csvPreview">
            <div className="csvPreviewSummary">
              {validCount > 0 && (
                <span className="csvPreviewGood">{validCount} holding{validCount !== 1 ? "s" : ""} ready to import</span>
              )}
              {errorCount > 0 && (
                <span className="csvPreviewBad">{errorCount} row{errorCount !== 1 ? "s" : ""} with errors</span>
              )}
            </div>
            <div className="csvPreviewTable">
              <table>
                <thead>
                  <tr><th>Symbol</th><th>Qty</th><th>Avg Cost</th><th></th></tr>
                </thead>
                <tbody>
                  {preview.rows.slice(0, 20).map((row) => (
                    <tr key={row.line} className={row.error ? "csvPreviewRowErr" : "csvPreviewRowOk"}>
                      <td className="rd-num">{row.symbol || <em style={{ opacity: 0.4 }}>—</em>}</td>
                      <td className="rd-num">{row.qty ?? <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td className="rd-num">{row.avg_cost != null ? `$${row.avg_cost.toFixed(2)}` : <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td>{row.error ? <span className="csvPreviewRowErrMsg">{row.error}</span> : <span className="csvPreviewRowOkMark">✓</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {preview.rows.length > 20 && (
                <div className="csvPreviewMore">+{preview.rows.length - 20} more rows not shown</div>
              )}
            </div>
          </div>
        )}

        {/* Preview — Transactions */}
        {isTransactions && txnPreview && txnPreview.headerError && (
          <div className="csvUploadError">{txnPreview.headerError}</div>
        )}
        {isTransactions && txnPreview && !txnPreview.headerError && (
          <div className="csvPreview">
            <div className="csvPreviewSummary">
              {validCount > 0 && (
                <span className="csvPreviewGood">{validCount} transaction{validCount !== 1 ? "s" : ""} ready to import</span>
              )}
              {errorCount > 0 && (
                <span className="csvPreviewBad">{errorCount} row{errorCount !== 1 ? "s" : ""} with errors</span>
              )}
            </div>
            <div className="csvPreviewTable">
              <table>
                <thead>
                  <tr><th>Symbol</th><th>Action</th><th>Qty</th><th>Price</th><th>Date</th><th></th></tr>
                </thead>
                <tbody>
                  {txnPreview.rows.slice(0, 20).map((row) => (
                    <tr key={row.line} className={row.error ? "csvPreviewRowErr" : "csvPreviewRowOk"}>
                      <td className="rd-num">{row.symbol || <em style={{ opacity: 0.4 }}>—</em>}</td>
                      <td>{row.action ?? <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td className="rd-num">{row.qty ?? <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td className="rd-num">{row.price != null ? `$${row.price.toFixed(2)}` : <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td className="rd-num">{row.trade_date ?? <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td>{row.error ? <span className="csvPreviewRowErrMsg">{row.error}</span> : <span className="csvPreviewRowOkMark">✓</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {txnPreview.rows.length > 20 && (
                <div className="csvPreviewMore">+{txnPreview.rows.length - 20} more rows not shown</div>
              )}
            </div>
          </div>
        )}

        {/* ── Alt-input links + collapsed disclosures ─────────────────
         *  2026-05-17 — the Upload/Paste/Demo tabs that previously sat
         *  ABOVE the input area are now demoted to a single line of
         *  text-links here. The drop zone gets prime visual space; the
         *  alternates are one click away. */}
        <div className="csvUploadAltLinks">
          <button
            type="button"
            className={`csvUploadAltLink ${mode === "file" ? "csvUploadAltLinkActive" : ""}`}
            onClick={() => { setMode("file"); setPreview(selectedFile ? preview : null); }}
          >
            {mode === "file" ? "↑ Upload file" : "Upload file"}
          </button>
          <span className="csvUploadAltSep">·</span>
          <button
            type="button"
            className={`csvUploadAltLink ${mode === "paste" ? "csvUploadAltLinkActive" : ""}`}
            onClick={() => { setMode("paste"); }}
          >
            {isTransactions ? "Paste CSV" : "Paste holdings"}
          </button>
          <span className="csvUploadAltSep">·</span>
          <button
            type="button"
            className={`csvUploadAltLink ${mode === "demo" ? "csvUploadAltLinkActive" : ""}`}
            onClick={() => { setMode("demo"); }}
          >
            Try demo data
          </button>
          <span className="csvUploadAltSep">·</span>
          <button
            type="button"
            className="csvUploadAltLink"
            onClick={() => setShowFormatDetails(v => !v)}
            aria-expanded={showFormatDetails}
          >
            {showFormatDetails ? "Hide format details ▴" : "Show format details ▾"}
          </button>
        </div>

        {/* Format guide — collapsed by default. Same content as before,
         *  just gated behind the Show format details toggle. */}
        {showFormatDetails && (
          <div className="csvFormatGuide">
            {isTransactions ? (
              <div className="csvFormatCols">
                <div className="csvFormatCol">
                  <span className="csvFormatColTag csvRequired">required</span>
                  <strong>symbol</strong>
                  <span className="csvFormatColDesc">Ticker (e.g. AAPL, HSBA.L)</span>
                </div>
                <div className="csvFormatCol">
                  <span className="csvFormatColTag csvRequired">required</span>
                  <strong>action</strong>
                  <span className="csvFormatColDesc">buy or sell</span>
                </div>
                <div className="csvFormatCol">
                  <span className="csvFormatColTag csvRequired">required</span>
                  <strong>qty</strong>
                  <span className="csvFormatColDesc">Number of shares</span>
                </div>
                <div className="csvFormatCol">
                  <span className="csvFormatColTag csvOptional">optional</span>
                  <strong>price</strong>
                  <span className="csvFormatColDesc">Price per share</span>
                </div>
                <div className="csvFormatCol">
                  <span className="csvFormatColTag csvOptional">optional</span>
                  <strong>trade_date</strong>
                  <span className="csvFormatColDesc">YYYY-MM-DD</span>
                </div>
              </div>
            ) : (
              <div className="csvFormatCols">
                <div className="csvFormatCol">
                  <span className="csvFormatColTag csvRequired">required</span>
                  <strong>symbol</strong>
                  <span className="csvFormatColDesc">Ticker (e.g. AAPL, HSBA.L)</span>
                </div>
                <div className="csvFormatCol">
                  <span className="csvFormatColTag csvRequired">required</span>
                  <strong>qty</strong>
                  <span className="csvFormatColDesc">Number of shares</span>
                </div>
                <div className="csvFormatCol">
                  <span className="csvFormatColTag csvOptional">optional</span>
                  <strong>avg_cost</strong>
                  <span className="csvFormatColDesc">Avg price per share</span>
                </div>
              </div>
            )}
            <button type="button" className="csvDownloadTemplate" onClick={downloadTemplate}>
              ↓ Download template CSV
            </button>
            {/* Accepted-headers hint — relocated from the bottom into
                the format-details disclosure since it's reference info. */}
            {mode !== "demo" && (
              <div className="csvUploadTemplateHint" style={{ marginTop: 10 }}>
                {isTransactions
                  ? <>We also accept headers like <code>type</code>, <code>side</code>, <code>settlement_date</code> — or no headers (columns in order: symbol, action, qty, price, trade_date).</>
                  : <>We also accept headers like <code>ticker</code>, <code>shares</code>, <code>cost_basis</code>, <code>purchase_date</code> (or <code>acquired_at</code> / <code>date</code>) — or no headers at all (columns in order: symbol, qty, avg_cost). A purchase date is optional but unlocks accurate split-adjusted cost basis for long holds like NVDA, AAPL, AMZN.</>
                }
              </div>
            )}
          </div>
        )}

        {/* Advanced options — collapsed disclosure. Holds the account
         *  selector + import mode radio + transaction info. Auto-opens
         *  for multi-account Pro users (see useState initializer). */}
        <button
          type="button"
          className="csvUploadAdvancedTrigger"
          onClick={() => setShowAdvanced(v => !v)}
          aria-expanded={showAdvanced}
        >
          {showAdvanced ? "Advanced options ▴" : "Advanced options ▾"}
        </button>
        {showAdvanced && (
          <div className="csvUploadAdvanced">
            {/* Account targeting — holdings tab only */}
            {!isTransactions && (
              <div style={{ margin: "0 0 12px", padding: "10px 12px", background: "var(--bg-inset)", borderRadius: 8, border: "1px solid var(--border-soft, #222)" }}>
                <div className="rd-sechead" style={{ fontSize: "0.72rem", color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.05em", marginBottom: 8, fontWeight: 600 }}>
                  Import to
                </div>

                {isPro ? (
                  <select
                    className="hdEditInput"
                    value={accountTarget === "primary" ? "__primary__" : accountTarget === "new" ? "__new__" : selectedAccount}
                    onChange={e => {
                      const v = e.target.value;
                      if (v === "__primary__") { setAccountTarget("primary"); setSelectedAccount(""); }
                      else if (v === "__new__") { setAccountTarget("new"); setSelectedAccount(""); }
                      else { setAccountTarget("existing"); setSelectedAccount(v); }
                    }}
                    style={{ width: "100%", marginBottom: 8 }}
                  >
                    <option value="__primary__">My Portfolio (primary)</option>
                    {clientAccounts.map(a => (
                      <option key={a} value={a}>{a}</option>
                    ))}
                    <option value="__new__">+ Create new account</option>
                  </select>
                ) : (
                  <div style={{ fontSize: "0.85rem", color: "var(--text)", marginBottom: 8 }}>
                    My Portfolio
                  </div>
                )}

                {accountTarget === "new" && (
                  <div style={{ marginBottom: 8 }}>
                    <input
                      type="text"
                      className="hdEditInput"
                      placeholder="Account name (e.g. Roth IRA, Joint Account)"
                      value={accountName}
                      onChange={e => setAccountName(e.target.value)}
                      style={{ width: "100%", marginBottom: 4 }}
                    />
                    {inferredType && (
                      <span style={{ fontSize: "0.7rem", color: "var(--accent, #1A8FD4)" }}>
                        Detected from name
                      </span>
                    )}
                  </div>
                )}

                {accountTarget !== "existing" && (
                  <div>
                    <label style={{ fontSize: "0.72rem", color: "var(--muted)", display: "block", marginBottom: 4 }}>
                      Account type
                    </label>
                    <select
                      className="hdEditInput"
                      value={accountType}
                      onChange={e => { setAccountType(e.target.value); setInferredType(false); }}
                      style={{ width: "100%" }}
                    >
                      <optgroup label="US Accounts">
                        <option value="taxable">Taxable Brokerage</option>
                        <option value="traditional_ira">Traditional IRA</option>
                        <option value="roth_ira">Roth IRA</option>
                        <option value="401k">401(k)</option>
                        <option value="403b">403(b)</option>
                        <option value="hsa">HSA</option>
                        <option value="529">529 Plan</option>
                      </optgroup>
                      <optgroup label="UK Accounts">
                        <option value="isa">ISA</option>
                        <option value="sipp">SIPP</option>
                        <option value="lisa">Lifetime ISA</option>
                        <option value="gia">General Investment Account</option>
                      </optgroup>
                      <optgroup label="EU Accounts">
                        <option value="pea">PEA</option>
                      </optgroup>
                      <optgroup label="Other">
                        <option value="trust">Trust</option>
                        <option value="joint">Joint</option>
                        <option value="custodial">Custodial</option>
                        <option value="tax_deferred_intl">Tax-Deferred (Intl)</option>
                        <option value="tax_free_intl">Tax-Free (Intl)</option>
                        <option value="other">Other</option>
                      </optgroup>
                    </select>
                    {(() => {
                      const info = getTaxInfo(accountType);
                      return (
                        <div style={{ display: "flex", alignItems: "center", gap: 5, marginTop: 4, fontSize: "0.72rem", color: info.color }}>
                          <span style={{ width: 6, height: 6, borderRadius: "50%", background: info.color, flexShrink: 0 }} />
                          <span style={{ fontWeight: 500 }}>{info.label}</span>
                          <span style={{ color: "var(--muted)", fontWeight: 400 }}>&mdash; {info.desc}</span>
                        </div>
                      );
                    })()}
                  </div>
                )}

                {accountTarget === "existing" && selectedAccount && (
                  <div style={{ display: "flex", alignItems: "center", gap: 5, fontSize: "0.72rem", color: "var(--muted)", marginTop: 2 }}>
                    Importing into existing account &mdash; type already set
                  </div>
                )}
              </div>
            )}

            {/* Import mode — holdings tab only */}
            {!isTransactions && (
              <>
                <div className="csvModeSelector">
                  {IMPORT_MODES.map(m => (
                    <label key={m.id} className={`csvModeOption ${importMode === m.id ? "csvModeOptionSelected" : ""}`} title={m.desc}>
                      <input type="radio" className="csvModeRadio" checked={importMode === m.id} onChange={() => setImportMode(m.id)} />
                      <span className="csvModeLabel">{m.label}</span>
                    </label>
                  ))}
                </div>

                {importMode === "replace" && (
                  <div className="csvModeWarning">
                    This will remove all existing positions{accountTarget !== "primary" && selectedAccount ? ` in ${selectedAccount}` : ""} before importing.
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {/* Error */}
        {error && <div className="csvUploadError">{error}</div>}

        {/* In-flight progress banner — shows during submitting, makes
            the long backend pipeline (parse → resolve → price-fetch →
            persist) visible to the user. Without this the modal looked
            stalled for 30-90s after clicking Import. */}
        {isBusy && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 12,
              padding: "12px 14px",
              background: "rgba(26,143,212,0.08)",
              border: "1px solid rgba(26,143,212,0.30)",
              borderRadius: 8,
              fontSize: "0.84rem",
              color: "var(--text)",
              marginTop: 8,
            }}
          >
            <div
              style={{
                width: 14,
                height: 14,
                border: "2px solid rgba(26,143,212,0.30)",
                borderTopColor: "var(--accent, #1A8FD4)",
                borderRadius: "50%",
                animation: "spin 0.9s linear infinite",
                flexShrink: 0,
              }}
            />
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 600 }}>{PROGRESS_LABELS[progressStep]}</div>
              <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 2 }}>
                Usually takes 30–90 seconds. Please don't close this window.
              </div>
            </div>
          </div>
        )}

        {/* Success summary — surfaces backend response counts so the
            user sees what landed. Auto-closes after 2s; user can click
            Done to close immediately. */}
        {result && !isBusy && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 12,
              padding: "12px 14px",
              background: "rgba(74,222,128,0.08)",
              border: "1px solid rgba(74,222,128,0.35)",
              borderRadius: 8,
              fontSize: "0.84rem",
              color: "var(--text)",
              marginTop: 8,
            }}
          >
            <span style={{ fontSize: "1.1rem" }}>✓</span>
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 600 }}>
                Imported{" "}
                {result.imported ??
                  result.rows_inserted ??
                  result.rows_upserted ??
                  "your"}
                {" "}
                {isTransactions ? "transaction" : "holding"}
                {(result.imported ?? result.rows_inserted ?? result.rows_upserted ?? 0) === 1 ? "" : "s"}
                .
              </div>
              {(result.warnings?.length ?? 0) > 0 && (
                <div style={{ fontSize: "0.74rem", color: "#fbbf24", marginTop: 2 }}>
                  {result.warnings!.length} warning{result.warnings!.length === 1 ? "" : "s"} — check the console
                </div>
              )}
              {(result.skipped?.length ?? 0) > 0 && (
                <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 2 }}>
                  {result.skipped!.length} row{result.skipped!.length === 1 ? "" : "s"} skipped
                </div>
              )}
            </div>
            <button
              type="button"
              onClick={onClose}
              className="btn"
              style={{ fontSize: "0.74rem", padding: "4px 10px" }}
            >
              Done
            </button>
          </div>
        )}

        {/* Actions */}
        <div className="csvUploadActions">
          <button className="btn" onClick={onClose} disabled={isBusy}>Cancel</button>
          {mode === "demo" ? (
            <button
              className="btn btnPrimary"
              disabled={isBusy || !!result || extracting > 0 || !selectedDemo}
              onClick={async () => {
                if (!selectedDemo) return;
                // Route demo imports through the same submit flow as
                // a real upload so the user sees the progress banner
                // and the success summary. Previously the demo path
                // fired onUpload directly and skipped both.
                const blob = new Blob([selectedDemo.csv], { type: "text/csv" });
                const file = new File(
                  [blob],
                  `demo_${selectedDemo.name.toLowerCase().replace(/\s+/g, "_")}.csv`,
                  { type: "text/csv" },
                );
                try {
                  setSubmitting(true);
                  setError(null);
                  const response = await onUpload(file, "replace", null, null);
                  trackEvent("portfolio_uploaded", { mode: "replace", accountTarget: "primary", type: "holdings", demo: selectedDemo.name });
                  if (response && typeof response === "object") {
                    setResult(response);
                    setSubmitting(false);
                    window.setTimeout(() => onClose(), 2000);
                  } else {
                    setSubmitting(false);
                    onClose();
                  }
                } catch (e: any) {
                  setSubmitting(false);
                  setError(e?.message || "Demo import failed");
                }
              }}
            >
              {isBusy ? PROGRESS_LABELS[progressStep] : selectedDemo ? `Import ${selectedDemo.name}` : "Select a demo portfolio"}
            </button>
          ) : (
            <button
              className="btn btnPrimary"
              onClick={handleSubmit}
              disabled={isBusy || !!result || extracting > 0 || (mode === "file" && !selectedFile && screenshotFiles.length === 0) || (mode === "paste" && !pasteText.trim()) || (!isTransactions && accountTarget === "new" && !accountName.trim()) || (!isTransactions && accountTarget === "existing" && !selectedAccount)}
            >
              {buttonLabel}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
