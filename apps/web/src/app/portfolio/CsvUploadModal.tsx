"use client";

import { useCallback, useRef, useState } from "react";
import { DemoPortfolios } from "@/components/beta/DemoPortfolios";
import { trackEvent } from "@/providers/PostHogProvider";
import { portfolioExtractScreenshot } from "@/lib/client";

// ─── Types ────────────────────────────────────────────────────────────────────

type ParsedRow = {
  line: number;
  symbol: string;
  qty: number | null;
  avg_cost: number | null;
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

type ImportMode = "merge" | "replace" | "append" | "new_account" | "existing_account";

const IMPORT_MODES: { id: ImportMode; label: string; desc: string; advisorOnly?: boolean }[] = [
  { id: "merge", label: "Merge", desc: "Update existing positions, add new ones" },
  { id: "replace", label: "Replace", desc: "Delete all existing, start fresh" },
  { id: "append", label: "Append", desc: "Only add positions not already in portfolio" },
  { id: "existing_account", label: "Existing account", desc: "Import into a specific client account", advisorOnly: true },
  { id: "new_account", label: "New account", desc: "Import as a separate client account", advisorOnly: true },
];

// ─── CSV parser ───────────────────────────────────────────────────────────────

const SYMBOL_KEYS = ["symbol", "ticker", "stock"];
const QTY_KEYS = ["qty", "quantity", "shares", "units"];
const COST_KEYS = ["avg_cost", "cost", "price", "avg_price", "cost_basis", "average_cost"];

function parseCsvText(text: string): ParseResult {
  const lines = text.trim().split(/\r?\n/).filter((l) => l.trim());
  if (lines.length === 0) return { rows: [], headerError: "Empty CSV", format: "unknown" };

  // Try to detect header row
  const rawHeader = lines[0].split(",").map((h) => h.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, ""));
  const symbolIdx = rawHeader.findIndex((h) => SYMBOL_KEYS.includes(h));
  const qtyIdx = rawHeader.findIndex((h) => QTY_KEYS.includes(h));
  const costIdx = rawHeader.findIndex((h) => COST_KEYS.includes(h));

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

    if (!rawSymbol) {
      return { line: lineNum, symbol: "", qty: null, avg_cost: null, raw: line, error: "Missing symbol" };
    }

    const qty = rawQty ? parseFloat(rawQty.replace(/[$,]/g, "")) : null;
    const avg_cost = rawCost ? parseFloat(rawCost.replace(/[$,]/g, "")) : null;

    if (rawQty && (isNaN(qty!) || qty! <= 0)) {
      return { line: lineNum, symbol: rawSymbol, qty: null, avg_cost: null, raw: line, error: `Invalid quantity "${rawQty}"` };
    }
    if (rawCost && (isNaN(avg_cost!) || avg_cost! < 0)) {
      return { line: lineNum, symbol: rawSymbol, qty, avg_cost: null, raw: line, error: `Invalid avg_cost "${rawCost}"` };
    }

    return { line: lineNum, symbol: rawSymbol, qty: qty ?? null, avg_cost: avg_cost ?? null, raw: line, error: null };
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

interface Props {
  busy: boolean;
  onUpload: (file: File, mode?: string, accountId?: string | null) => Promise<void>;
  onClose: () => void;
  planTier?: string;
  accounts?: string[];
}

type ImportTab = "holdings" | "transactions";

const TEMPLATE_CSV = "symbol,qty,avg_cost\nAAPL,10,180.50\nMSFT,5,340.00\nNVDA,8,780.25\nGOOGL,15,155.00\nHSBA.L,200,6.45\n";
const TEMPLATE_TXN_CSV = "symbol,action,qty,price,trade_date\nAAPL,buy,10,180.50,2024-01-15\nMSFT,buy,5,340.00,2024-02-10\nAAPL,sell,3,195.00,2024-06-20\n";

export default function CsvUploadModal({ busy, onUpload, onClose, planTier, accounts }: Props) {
  const [importTab, setImportTab] = useState<ImportTab>("holdings");
  const [mode, setMode] = useState<"file" | "paste" | "demo" | "screenshot">("file");
  const [dragging, setDragging] = useState(false);
  const [pasteText, setPasteText] = useState("");
  const [preview, setPreview] = useState<ParseResult | null>(null);
  const [txnPreview, setTxnPreview] = useState<TransactionParseResult | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [importMode, setImportMode] = useState<ImportMode>("merge");
  const [accountName, setAccountName] = useState("");
  const [selectedAccount, setSelectedAccount] = useState("");
  const [screenshotFile, setScreenshotFile] = useState<File | null>(null);
  const [extracting, setExtracting] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const screenshotInputRef = useRef<HTMLInputElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const isAdvisor = planTier === "advisor";
  const filteredModes = IMPORT_MODES.filter(m => !m.advisorOnly || isAdvisor);
  // Non-MAIN accounts for the existing_account picker
  const clientAccounts = (accounts ?? []).filter(a => a !== "MAIN");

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
    setSelectedFile(file);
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
      } else {
        setPreview(parseCsvText(text));
        setTxnPreview(null);
      }
    } else {
      setPreview(null);
      setTxnPreview(null);
    }
  }

  async function handleScreenshot(file: File) {
    setScreenshotFile(file);
    setExtractError(null);
    setExtracting(true);
    setPreview(null);
    setTxnPreview(null);
    try {
      const result = await portfolioExtractScreenshot(file);
      if (!result.ok || !result.rows || result.rows.length === 0) {
        setExtractError(result.error || "Could not extract portfolio data. Try a clearer screenshot.");
        setExtracting(false);
        return;
      }
      if (result.format === "transactions") {
        setImportTab("transactions");
        setTxnPreview({
          headerError: null,
          format: "transactions",
          rows: result.rows.map((r: any, i: number) => ({
            line: i + 1,
            symbol: r.symbol || "",
            action: r.action || "buy",
            qty: r.qty ?? null,
            price: r.price ?? null,
            trade_date: r.trade_date || "",
            raw: `${r.symbol},${r.action},${r.qty},${r.price},${r.trade_date}`,
            error: !r.symbol ? "Missing symbol" : r.qty == null ? "Missing qty" : null,
          })),
        });
      } else {
        setImportTab("holdings");
        setPreview({
          headerError: null,
          format: "positions",
          rows: result.rows.map((r: any, i: number) => ({
            line: i + 1,
            symbol: r.symbol || "",
            qty: r.qty ?? null,
            avg_cost: r.avg_cost ?? null,
            raw: `${r.symbol},${r.qty},${r.avg_cost ?? 0}`,
            error: !r.symbol ? "Missing symbol" : r.qty == null ? "Missing qty" : null,
          })),
        });
      }
      trackEvent("screenshot_extracted", { format: result.format, row_count: result.row_count });
    } catch (e: any) {
      setExtractError(e?.message || "Screenshot extraction failed");
    } finally {
      setExtracting(false);
    }
  }

  async function handleSubmit() {
    setError(null);
    if (!isTransactions && importMode === "new_account" && !accountName.trim()) {
      setError("Enter an account name for the new account.");
      return;
    }
    if (!isTransactions && importMode === "existing_account" && !selectedAccount) {
      setError("Select an account to import into.");
      return;
    }
    let file: File;
    if (mode === "screenshot") {
      // Convert extracted preview data back to CSV for the import pipeline
      if (isTransactions && txnPreview) {
        const validRows = txnPreview.rows.filter((r) => !r.error);
        if (validRows.length === 0) { setError("No valid rows to import."); return; }
        const csv = "symbol,action,qty,price,trade_date\n" + validRows.map((r) => `${r.symbol},${r.action},${r.qty},${r.price},${r.trade_date}`).join("\n");
        file = new File([csv], "screenshot_transactions.csv", { type: "text/csv" });
      } else if (preview) {
        const validRows = preview.rows.filter((r) => !r.error);
        if (validRows.length === 0) { setError("No valid rows to import."); return; }
        const csv = "symbol,qty,avg_cost\n" + validRows.map((r) => `${r.symbol},${r.qty ?? 0},${r.avg_cost ?? 0}`).join("\n");
        file = new File([csv], "screenshot_import.csv", { type: "text/csv" });
      } else {
        setError("No extracted data. Upload a screenshot first."); return;
      }
    } else if (mode === "paste") {
      if (!pasteText.trim()) { setError("Paste your CSV content first."); return; }
      if (isTransactions) {
        const result = parseTransactionCsv(pasteText);
        if (result.headerError) { setError(result.headerError); return; }
        if (result.rows.filter((r) => !r.error).length === 0) { setError("No valid rows found. Fix errors above."); return; }
      } else {
        const result = parseCsvText(pasteText);
        if (result.headerError) { setError(result.headerError); return; }
        if (result.rows.filter((r) => !r.error).length === 0) { setError("No valid rows found. Fix errors above."); return; }
      }
      const filename = isTransactions ? "transactions.csv" : "portfolio.csv";
      file = new File([pasteText], filename, { type: "text/csv" });
    } else {
      if (!selectedFile) { setError("Select a CSV file first."); return; }
      file = selectedFile;
    }
    try {
      const backendMode = isTransactions ? "merge" : (importMode === "new_account" || importMode === "existing_account" ? "merge" : importMode);
      const accountId = !isTransactions && importMode === "new_account"
        ? accountName.trim().toUpperCase().replace(/\s+/g, "_")
        : !isTransactions && importMode === "existing_account"
          ? selectedAccount
          : null;
      await onUpload(file, backendMode, accountId);
      trackEvent("portfolio_uploaded", { mode: importMode, type: importTab });
      onClose();
    } catch (e: any) {
      setError(e?.message || "Upload failed");
    }
  }

  const activePreview = isTransactions ? txnPreview : preview;
  const validCount = activePreview?.rows.filter((r: any) => !r.error).length ?? 0;
  const errorCount = activePreview?.rows.filter((r: any) => !!r.error).length ?? 0;

  // Button label reflects import mode
  const itemLabel = isTransactions ? "transaction" : "holding";
  const buttonLabel = busy
    ? "Importing..."
    : isTransactions
      ? validCount > 0 ? `Import ${validCount} ${itemLabel}${validCount !== 1 ? "s" : ""}` : "Import transactions"
      : importMode === "new_account"
        ? `Import to "${accountName || "..."}" account`
        : validCount > 0
          ? `Import ${validCount} ${itemLabel}${validCount !== 1 ? "s" : ""} (${importMode})`
          : "Import";

  return (
    <div className="modalBackdrop" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modalCard csvUploadModal">
        {/* Header */}
        <div className="csvUploadHeader">
          <div>
            <div className="csvUploadTitle">Import from CSV</div>
            <div className="csvUploadSub">
              {isTransactions
                ? "Upload your trade history for cost-basis tracking and MWR calculations."
                : "A simple spreadsheet with your holdings. Just 3 columns:"}
            </div>
          </div>
          <button className="csvUploadClose" onClick={onClose} aria-label="Close">✕</button>
        </div>

        {/* Holdings / Transactions tab */}
        <div className="csvTabSelector">
          <button className={`csvTab ${importTab === "holdings" ? "csvTabActive" : ""}`} onClick={() => switchImportTab("holdings")}>
            Holdings
          </button>
          <button className={`csvTab ${importTab === "transactions" ? "csvTabActive" : ""}`} onClick={() => switchImportTab("transactions")}>
            Transaction History
          </button>
        </div>

        {/* Format guide */}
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
        </div>

        {/* Transaction info */}
        {isTransactions && (
          <div style={{ padding: "10px 12px", background: "rgba(51,136,204,0.06)", borderRadius: 6, marginBottom: 12, fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
            Transactions are added to your existing history. This enables money-weighted return (MWR) calculations and cost-basis tracking.
          </div>
        )}

        {/* Import mode selector — holdings tab only */}
        {!isTransactions && (
          <>
            <div className="csvModeSelector">
              {filteredModes.map(m => (
                <label key={m.id} className={`csvModeOption ${importMode === m.id ? "csvModeOptionSelected" : ""}`}>
                  <input type="radio" className="csvModeRadio" checked={importMode === m.id} onChange={() => setImportMode(m.id)} />
                  <span className="csvModeLabel">{m.label}</span>
                </label>
              ))}
            </div>

            {importMode === "replace" && (
              <div className="csvModeWarning">
                ⚠ This will remove all existing positions before importing.
              </div>
            )}

            {importMode === "existing_account" && clientAccounts.length > 0 && (
              <div style={{ margin: "0 0 12px" }}>
                <label style={{ fontSize: "0.78rem", color: "var(--muted)", display: "block", marginBottom: 6 }}>
                  Select account
                </label>
                <select
                  className="hdEditInput"
                  value={selectedAccount}
                  onChange={e => setSelectedAccount(e.target.value)}
                  style={{ width: "100%" }}
                >
                  <option value="">Choose an account...</option>
                  {clientAccounts.map(a => (
                    <option key={a} value={a}>{a}</option>
                  ))}
                </select>
              </div>
            )}
            {importMode === "existing_account" && clientAccounts.length === 0 && (
              <div style={{ margin: "0 0 12px", fontSize: "0.78rem", color: "var(--muted)" }}>
                No client accounts yet. Use &quot;New account&quot; to create one.
              </div>
            )}

            {importMode === "new_account" && (
              <div style={{ margin: "0 0 12px" }}>
                <label style={{ fontSize: "0.78rem", color: "var(--muted)", display: "block", marginBottom: 6 }}>
                  Account name
                </label>
                <input
                  type="text"
                  className="hdEditInput"
                  placeholder="e.g. Client Name, Roth IRA"
                  value={accountName}
                  onChange={e => setAccountName(e.target.value)}
                  style={{ width: "100%" }}
                />
                <p style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>
                  This creates a separate client account you can view individually or combined.
                </p>
              </div>
            )}
          </>
        )}

        {/* Tabs */}
        <div className="csvUploadTabs">
          <button
            className={`csvUploadTab ${mode === "file" ? "csvUploadTabActive" : ""}`}
            onClick={() => { setMode("file"); setPreview(selectedFile ? preview : null); }}
          >
            Upload file
          </button>
          <button
            className={`csvUploadTab ${mode === "paste" ? "csvUploadTabActive" : ""}`}
            onClick={() => { setMode("paste"); }}
          >
            Paste CSV
          </button>
          <button
            className={`csvUploadTab ${mode === "demo" ? "csvUploadTabActive" : ""}`}
            onClick={() => { setMode("demo"); }}
          >
            Demo Portfolio
          </button>
          <button
            className={`csvUploadTab ${mode === "screenshot" ? "csvUploadTabActive" : ""}`}
            onClick={() => { setMode("screenshot"); }}
          >
            Screenshot
          </button>
        </div>

        {/* File upload */}
        {mode === "file" && (
          <div
            className={`csvDropZone ${dragging ? "csvDropZoneDragging" : ""} ${selectedFile ? "csvDropZoneHasFile" : ""}`}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              const f = e.dataTransfer.files[0];
              if (f) handleFile(f);
            }}
            onClick={() => fileInputRef.current?.click()}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,text/csv"
              style={{ display: "none" }}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) handleFile(f);
                e.currentTarget.value = "";
              }}
            />
            {selectedFile ? (
              <div className="csvDropZoneFileInfo">
                <span className="csvDropZoneFileIcon">📄</span>
                <div>
                  <div className="csvDropZoneFileName">{selectedFile.name}</div>
                  <div className="csvDropZoneFileMeta">{(selectedFile.size / 1024).toFixed(1)} KB · click to change</div>
                </div>
              </div>
            ) : (
              <div className="csvDropZonePlaceholder">
                <div className="csvDropZoneIcon">↑</div>
                <div className="csvDropZoneLabel">Drop CSV here or click to select</div>
                <div className="csvDropZoneHint">{isTransactions ? "symbol, action, qty, price, trade_date" : "symbol, qty, avg_cost · any order · headers optional"}</div>
              </div>
            )}
          </div>
        )}

        {/* Paste input */}
        {mode === "paste" && (
          <div>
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
          </div>
        )}

        {/* Demo portfolios */}
        {mode === "demo" && (
          <DemoPortfolios
            loading={busy}
            onSelect={(csv, name) => {
              // Create a File from the CSV string and trigger upload with replace mode
              const blob = new Blob([csv], { type: "text/csv" });
              const file = new File([blob], `demo_${name.toLowerCase().replace(/\s+/g, "_")}.csv`, { type: "text/csv" });
              onUpload(file, "replace", null);
            }}
          />
        )}

        {/* Screenshot upload */}
        {mode === "screenshot" && (
          <div>
            <input
              ref={screenshotInputRef}
              type="file"
              accept="image/*"
              style={{ display: "none" }}
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) handleScreenshot(f);
                e.target.value = "";
              }}
            />
            {!screenshotFile && !extracting && (
              <div
                className={`csvDropZone ${dragging ? "csvDropZoneDragging" : ""}`}
                onClick={() => screenshotInputRef.current?.click()}
                onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
                onDragLeave={(e) => { e.preventDefault(); setDragging(false); }}
                onDrop={(e) => {
                  e.preventDefault(); setDragging(false);
                  const f = e.dataTransfer.files?.[0];
                  if (f && f.type.startsWith("image/")) handleScreenshot(f);
                }}
              >
                <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="var(--muted)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" style={{ marginBottom: 8 }}>
                  <rect x="3" y="3" width="18" height="18" rx="2" ry="2"/>
                  <circle cx="8.5" cy="8.5" r="1.5"/>
                  <polyline points="21 15 16 10 5 21"/>
                </svg>
                <span style={{ fontSize: "0.85rem", fontWeight: 600, color: "var(--text)" }}>
                  Drop a screenshot here or click to browse
                </span>
                <span style={{ fontSize: "0.75rem", color: "var(--muted)", marginTop: 4 }}>
                  Screenshot of your broker, spreadsheet, or any table with holdings or trades
                </span>
              </div>
            )}
            {extracting && (
              <div className="csvDropZone" style={{ cursor: "default" }}>
                <div className="skeletonLine" style={{ width: 200, height: 16, marginBottom: 8 }} />
                <span style={{ fontSize: "0.85rem", color: "var(--muted)" }}>Extracting portfolio data from screenshot...</span>
              </div>
            )}
            {screenshotFile && !extracting && (
              <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "8px 0" }}>
                <span style={{ fontSize: "0.82rem", color: "var(--text)" }}>{screenshotFile.name}</span>
                <button
                  style={{ background: "none", border: "none", color: "var(--muted)", cursor: "pointer", fontSize: "0.78rem", textDecoration: "underline" }}
                  onClick={() => { setScreenshotFile(null); setPreview(null); setTxnPreview(null); setExtractError(null); }}
                >
                  Clear
                </button>
              </div>
            )}
            {extractError && (
              <div className="csvUploadError" style={{ marginTop: 8 }}>
                {extractError}
                <button
                  style={{ marginLeft: 12, background: "none", border: "1px solid var(--border)", borderRadius: 6, color: "var(--text)", padding: "3px 10px", cursor: "pointer", fontSize: "0.78rem" }}
                  onClick={() => { setScreenshotFile(null); setExtractError(null); }}
                >
                  Try again
                </button>
              </div>
            )}
          </div>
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
                      <td>{row.symbol || <em style={{ opacity: 0.4 }}>—</em>}</td>
                      <td>{row.qty ?? <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td>{row.avg_cost != null ? `$${row.avg_cost.toFixed(2)}` : <span style={{ opacity: 0.4 }}>—</span>}</td>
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
                      <td>{row.symbol || <em style={{ opacity: 0.4 }}>—</em>}</td>
                      <td>{row.action ?? <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td>{row.qty ?? <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td>{row.price != null ? `$${row.price.toFixed(2)}` : <span style={{ opacity: 0.4 }}>—</span>}</td>
                      <td>{row.trade_date ?? <span style={{ opacity: 0.4 }}>—</span>}</td>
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

        {/* Error */}
        {error && <div className="csvUploadError">{error}</div>}

        {/* Accepted formats hint */}
        {mode !== "demo" && (
          <div className="csvUploadTemplateHint">
            {isTransactions
              ? <>We also accept headers like <code>type</code>, <code>side</code>, <code>settlement_date</code> — or no headers (columns in order: symbol, action, qty, price, trade_date).</>
              : <>We also accept headers like <code>ticker</code>, <code>shares</code>, <code>cost_basis</code> — or no headers at all (columns in order: symbol, qty, avg_cost).</>
            }
          </div>
        )}

        {/* Actions */}
        <div className="csvUploadActions">
          <button className="btn" onClick={onClose} disabled={busy}>Cancel</button>
          {mode !== "demo" && (
            <button
              className="btn btnPrimary"
              onClick={handleSubmit}
              disabled={busy || (mode === "file" && !selectedFile) || (mode === "paste" && !pasteText.trim()) || (!isTransactions && importMode === "new_account" && !accountName.trim()) || (!isTransactions && importMode === "existing_account" && !selectedAccount)}
            >
              {buttonLabel}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
