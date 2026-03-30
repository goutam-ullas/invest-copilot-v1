"use client";

import { useState } from "react";
import { portfolioImportCsv } from "@/lib/client";

type Props = {
  onDone: () => void;
};

type ImportTab = "holdings" | "transactions";
type ImportMode = "merge" | "replace" | "append" | "new_account";

const MODES: { id: ImportMode; label: string; desc: string }[] = [
  { id: "merge", label: "Merge", desc: "Update existing positions, add new ones" },
  { id: "replace", label: "Replace", desc: "Delete all existing, start fresh" },
  { id: "append", label: "Append", desc: "Only add positions not already in portfolio" },
  { id: "new_account", label: "New account", desc: "Import as a separate investment account" },
];

export function CsvImportPanel({ onDone }: Props) {
  const [tab, setTab] = useState<ImportTab>("holdings");
  const [mode, setMode] = useState<ImportMode>("merge");
  const [accountName, setAccountName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [result, setResult] = useState<any>(null);

  const switchTab = (t: ImportTab) => {
    setTab(t);
    setFile(null);
    setResult(null);
  };

  const handleImport = async () => {
    if (!file) return;
    if (tab === "holdings" && mode === "new_account" && !accountName.trim()) return;

    setImporting(true);
    try {
      const backendMode = tab === "transactions" ? "merge" : (mode === "new_account" ? "merge" : mode);
      const accountId = (tab === "holdings" && mode === "new_account")
        ? accountName.trim().toUpperCase().replace(/\s+/g, "_")
        : null;

      const r = await portfolioImportCsv(file, accountId, backendMode);
      setResult(r);
      const count = r.imported || r.rows_inserted || r.rows_upserted || 0;
      if (r.ok && count > 0) {
        setTimeout(onDone, 1500);
      }
    } catch (e) {
      setResult({ ok: false, error: String(e) });
    } finally {
      setImporting(false);
    }
  };

  const isTransactions = tab === "transactions";
  const resultCount = result?.imported || result?.rows_inserted || result?.rows_upserted || 0;
  const resultLabel = (result?.format === "lots" || isTransactions) ? "transactions" : "positions";

  return (
    <div style={{ padding: "0 4px" }}>
      {/* Tab selector */}
      <div className="csvTabSelector">
        <button className={`csvTab ${tab === "holdings" ? "csvTabActive" : ""}`} onClick={() => switchTab("holdings")}>
          Holdings
        </button>
        <button className={`csvTab ${tab === "transactions" ? "csvTabActive" : ""}`} onClick={() => switchTab("transactions")}>
          Transaction History
        </button>
      </div>

      <p style={{ fontSize: "0.82rem", color: "var(--muted)", marginBottom: 16, lineHeight: 1.5 }}>
        {isTransactions
          ? <>Upload a CSV with your trade history. Format: <strong>symbol, action, qty, price, trade_date</strong></>
          : <>Upload a CSV with your holdings. Format: <strong>symbol, qty, avg_cost</strong> (one row per position).</>
        }
      </p>

      {/* Mode selector — holdings only */}
      {!isTransactions && (
        <>
          <div className="csvModeSelector">
            {MODES.map(m => (
              <label key={m.id} className={`csvModeOption ${mode === m.id ? "csvModeOptionSelected" : ""}`}>
                <input type="radio" className="csvModeRadio" checked={mode === m.id} onChange={() => setMode(m.id)} />
                <div>
                  <span className="csvModeLabel">{m.label}</span>
                  <br />
                  <span className="csvModeDesc">{m.desc}</span>
                </div>
              </label>
            ))}
          </div>

          {mode === "replace" && (
            <div className="csvModeWarning">
              This will remove all existing positions before importing.
            </div>
          )}

          {mode === "new_account" && (
            <div style={{ margin: "12px 0" }}>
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
                This creates a separate investment account.
              </p>
            </div>
          )}
        </>
      )}

      {/* Transaction info */}
      {isTransactions && (
        <div style={{ padding: "10px 12px", background: "rgba(51,136,204,0.06)", borderRadius: 6, marginBottom: 12, fontSize: "0.78rem", color: "var(--muted)", lineHeight: 1.5 }}>
          Transactions are added to your existing history. This enables money-weighted return (MWR) calculations and cost-basis tracking.
        </div>
      )}

      {/* File input */}
      <div style={{ margin: "16px 0" }}>
        <label
          style={{
            display: "flex", alignItems: "center", justifyContent: "center",
            padding: "20px", border: "2px dashed var(--border)", borderRadius: 8,
            cursor: "pointer", transition: "border-color 0.15s",
          }}
        >
          <input
            type="file"
            accept=".csv"
            onChange={e => { if (e.target.files?.[0]) setFile(e.target.files[0]); }}
            style={{ display: "none" }}
          />
          <span style={{ fontSize: "0.85rem", color: file ? "var(--fg)" : "var(--muted)" }}>
            {file ? file.name : "Click to select CSV file"}
          </span>
        </label>
      </div>

      {/* Template hint */}
      <p style={{ fontSize: "0.72rem", color: "var(--muted)", margin: "8px 0 16px" }}>
        Example: <code style={{ background: "var(--card2)", padding: "2px 6px", borderRadius: 4 }}>
          {isTransactions ? "AAPL,buy,10,180.50,2024-01-15" : "AAPL,10,180.50"}
        </code>
      </p>

      {/* Import button */}
      <button
        className="addPositionBtn"
        onClick={handleImport}
        disabled={!file || importing || (!isTransactions && mode === "new_account" && !accountName.trim())}
        style={{ width: "100%", padding: "12px" }}
      >
        {importing
          ? "Importing..."
          : isTransactions
            ? "Import transactions"
            : mode === "new_account"
              ? `Import to "${accountName || "..."}" account`
              : `Import portfolio (${mode})`
        }
      </button>

      {/* Result feedback */}
      {result && (
        <div style={{
          marginTop: 12, padding: "10px 12px", borderRadius: 6, fontSize: "0.82rem",
          background: result.ok ? "rgba(74,222,128,0.08)" : "rgba(248,113,113,0.08)",
          color: result.ok ? "var(--tone-good)" : "#f87171",
        }}>
          {result.ok
            ? `Imported ${resultCount} ${resultLabel}${(!isTransactions && mode === "new_account") ? ` to ${accountName}` : ""}`
            : `${result.error}`}
          {result.skipped?.length > 0 && (
            <div style={{ color: "var(--muted)", marginTop: 4, fontSize: "0.75rem" }}>
              Skipped: {result.skipped.slice(0, 3).join(", ")}
              {result.skipped.length > 3 && ` +${result.skipped.length - 3} more`}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
