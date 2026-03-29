"use client";

import { useCallback, useRef, useState } from "react";

// ─── Types ────────────────────────────────────────────────────────────────────

type ParsedRow = {
  line: number;
  symbol: string;
  qty: number | null;
  avg_cost: number | null;
  raw: string;
  error: string | null;
};

type ParseResult = {
  rows: ParsedRow[];
  headerError: string | null;
  format: "positions" | "unknown";
};

type ImportMode = "merge" | "replace" | "append" | "new_account";

const IMPORT_MODES: { id: ImportMode; label: string; desc: string }[] = [
  { id: "merge", label: "Merge", desc: "Update existing positions, add new ones" },
  { id: "replace", label: "Replace", desc: "Delete all existing, start fresh" },
  { id: "append", label: "Append", desc: "Only add positions not already in portfolio" },
  { id: "new_account", label: "New account", desc: "Import as a separate investment account" },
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

// ─── Component ────────────────────────────────────────────────────────────────

interface Props {
  busy: boolean;
  onUpload: (file: File, mode?: string, accountId?: string | null) => Promise<void>;
  onClose: () => void;
  hasExistingData?: boolean;
}

const TEMPLATE_CSV = "symbol,qty,avg_cost\nAAPL,10,180.50\nMSFT,5,340.00\nNVDA,8,780.25\nGOOGL,15,155.00\nAMZN,12,185.75\n";

export default function CsvUploadModal({ busy, onUpload, onClose, hasExistingData }: Props) {
  const [mode, setMode] = useState<"file" | "paste">("file");
  const [dragging, setDragging] = useState(false);
  const [pasteText, setPasteText] = useState("");
  const [preview, setPreview] = useState<ParseResult | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [importMode, setImportMode] = useState<ImportMode>("merge");
  const [accountName, setAccountName] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);

  const downloadTemplate = useCallback(() => {
    const blob = new Blob([TEMPLATE_CSV], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "portfolio_template.csv";
    a.click();
    URL.revokeObjectURL(url);
  }, []);

  function handleFile(file: File) {
    setError(null);
    setSelectedFile(file);
    setPreview(null);
    // Read for preview
    const reader = new FileReader();
    reader.onload = (e) => {
      const text = e.target?.result as string;
      setPreview(parseCsvText(text));
    };
    reader.readAsText(file);
  }

  function handlePasteChange(text: string) {
    setPasteText(text);
    setSelectedFile(null);
    setError(null);
    if (text.trim()) {
      setPreview(parseCsvText(text));
    } else {
      setPreview(null);
    }
  }

  async function handleSubmit() {
    setError(null);
    if (importMode === "new_account" && !accountName.trim()) {
      setError("Enter an account name for the new account.");
      return;
    }
    let file: File;
    if (mode === "paste") {
      if (!pasteText.trim()) { setError("Paste your CSV content first."); return; }
      const result = parseCsvText(pasteText);
      if (result.headerError) { setError(result.headerError); return; }
      const validRows = result.rows.filter((r) => !r.error);
      if (validRows.length === 0) { setError("No valid rows found. Fix errors above."); return; }
      file = new File([pasteText], "portfolio.csv", { type: "text/csv" });
    } else {
      if (!selectedFile) { setError("Select a CSV file first."); return; }
      file = selectedFile;
    }
    try {
      const backendMode = importMode === "new_account" ? "merge" : importMode;
      const accountId = importMode === "new_account" ? accountName.trim().toUpperCase().replace(/\s+/g, "_") : null;
      await onUpload(file, backendMode, accountId);
      onClose();
    } catch (e: any) {
      setError(e?.message || "Upload failed");
    }
  }

  const validCount = preview?.rows.filter((r) => !r.error).length ?? 0;
  const errorCount = preview?.rows.filter((r) => !!r.error).length ?? 0;

  // Button label reflects import mode
  const buttonLabel = busy
    ? "Importing..."
    : importMode === "new_account"
      ? `Import to "${accountName || "..."}" account`
      : validCount > 0
        ? `Import ${validCount} holding${validCount !== 1 ? "s" : ""}${hasExistingData ? ` (${importMode})` : ""}`
        : "Import";

  return (
    <div className="modalBackdrop" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modalCard csvUploadModal">
        {/* Header */}
        <div className="csvUploadHeader">
          <div>
            <div className="csvUploadTitle">Import portfolio from CSV</div>
            <div className="csvUploadSub">
              A simple spreadsheet with your holdings. Just 3 columns:
            </div>
          </div>
          <button className="csvUploadClose" onClick={onClose} aria-label="Close">✕</button>
        </div>

        {/* Format guide */}
        <div className="csvFormatGuide">
          <div className="csvFormatCols">
            <div className="csvFormatCol">
              <span className="csvFormatColTag csvRequired">required</span>
              <strong>symbol</strong>
              <span className="csvFormatColDesc">Ticker symbol (e.g. AAPL)</span>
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
          <button type="button" className="csvDownloadTemplate" onClick={downloadTemplate}>
            ↓ Download template CSV
          </button>
        </div>

        {/* Import mode selector — only when user has existing data */}
        {hasExistingData && (
          <>
            <div className="csvModeSelector">
              {IMPORT_MODES.map(m => (
                <label key={m.id} className={`csvModeOption ${importMode === m.id ? "csvModeOptionSelected" : ""}`}>
                  <input type="radio" className="csvModeRadio" checked={importMode === m.id} onChange={() => setImportMode(m.id)} />
                  <div>
                    <span className="csvModeLabel">{m.label}</span>
                    <br />
                    <span className="csvModeDesc">{m.desc}</span>
                  </div>
                </label>
              ))}
            </div>

            {importMode === "replace" && (
              <div className="csvModeWarning">
                ⚠ This will remove all existing positions before importing.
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
                  placeholder="e.g. Schwab, Robinhood, Roth IRA"
                  value={accountName}
                  onChange={e => setAccountName(e.target.value)}
                  style={{ width: "100%" }}
                />
                <p style={{ fontSize: "0.68rem", color: "var(--muted)", marginTop: 4 }}>
                  This creates a separate investment account you can view individually or combined.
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
                <div className="csvDropZoneHint">symbol, qty, avg_cost · any order · headers required</div>
              </div>
            )}
          </div>
        )}

        {/* Paste input */}
        {mode === "paste" && (
          <div>
            <textarea
              className="csvPasteArea"
              placeholder={"symbol,qty,avg_cost\nAAPL,10,180\nMSFT,5,340\nNVDA,8,780"}
              value={pasteText}
              onChange={(e) => handlePasteChange(e.target.value)}
              rows={8}
              spellCheck={false}
            />
          </div>
        )}

        {/* Preview */}
        {preview && preview.headerError && (
          <div className="csvUploadError">{preview.headerError}</div>
        )}

        {preview && !preview.headerError && (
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

        {/* Error */}
        {error && <div className="csvUploadError">{error}</div>}

        {/* Accepted formats hint */}
        <div className="csvUploadTemplateHint">
          We also accept headers like <code>ticker</code>, <code>shares</code>, <code>cost_basis</code> — or no headers at all (columns in order: symbol, qty, avg_cost).
        </div>

        {/* Actions */}
        <div className="csvUploadActions">
          <button className="btn" onClick={onClose} disabled={busy}>Cancel</button>
          <button
            className="btn btnPrimary"
            onClick={handleSubmit}
            disabled={busy || (mode === "file" && !selectedFile) || (mode === "paste" && !pasteText.trim()) || (importMode === "new_account" && !accountName.trim())}
          >
            {buttonLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
