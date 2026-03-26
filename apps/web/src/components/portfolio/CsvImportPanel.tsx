"use client";

import { useState } from "react";
import { portfolioImportCsv } from "@/lib/client";

type Props = {
  onDone: () => void;
};

type ImportMode = "merge" | "replace" | "append" | "new_account";

const MODES: { id: ImportMode; label: string; desc: string }[] = [
  { id: "merge", label: "Merge", desc: "Update existing positions, add new ones" },
  { id: "replace", label: "Replace", desc: "Delete all existing, start fresh" },
  { id: "append", label: "Append", desc: "Only add positions not already in portfolio" },
  { id: "new_account", label: "New account", desc: "Import as a separate investment account" },
];

export function CsvImportPanel({ onDone }: Props) {
  const [mode, setMode] = useState<ImportMode>("merge");
  const [accountName, setAccountName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [result, setResult] = useState<any>(null);

  const handleImport = async () => {
    if (!file) return;
    if (mode === "new_account" && !accountName.trim()) return;

    setImporting(true);
    try {
      // For new_account mode, pass the account name as account_id and use "merge" as the backend mode
      const backendMode = mode === "new_account" ? "merge" : mode;
      const accountId = mode === "new_account" ? accountName.trim().toUpperCase().replace(/\s+/g, "_") : null;

      const r = await portfolioImportCsv(file, accountId, backendMode);
      setResult(r);
      if (r.ok && (r.imported || 0) > 0) {
        setTimeout(onDone, 1500);
      }
    } catch (e) {
      setResult({ ok: false, error: String(e) });
    } finally {
      setImporting(false);
    }
  };

  return (
    <div style={{ padding: "0 4px" }}>
      <h2 style={{ fontSize: "1.1rem", fontWeight: 700, marginBottom: 16 }}>Import portfolio</h2>

      <p style={{ fontSize: "0.82rem", color: "var(--muted)", marginBottom: 16, lineHeight: 1.5 }}>
        Upload a CSV with your holdings. Format: <strong>symbol, qty, avg_cost</strong> (one row per position).
      </p>

      {/* Mode selector */}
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
          ⚠ This will remove all existing positions before importing.
        </div>
      )}

      {/* Account name input (only for new_account mode) */}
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
            This creates a separate investment account. You can view it individually or combined with your other holdings.
          </p>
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
          AAPL,10,180.50
        </code>
      </p>

      {/* Import button */}
      <button
        className="addPositionBtn"
        onClick={handleImport}
        disabled={!file || importing || (mode === "new_account" && !accountName.trim())}
        style={{ width: "100%", padding: "12px" }}
      >
        {importing ? "Importing..." : mode === "new_account"
          ? `Import to "${accountName || "..."}" account`
          : `Import portfolio (${mode})`}
      </button>

      {/* Result feedback */}
      {result && (
        <div style={{
          marginTop: 12, padding: "10px 12px", borderRadius: 6, fontSize: "0.82rem",
          background: result.ok ? "rgba(74,222,128,0.08)" : "rgba(248,113,113,0.08)",
          color: result.ok ? "var(--tone-good)" : "#f87171",
        }}>
          {result.ok
            ? `✓ Imported ${result.imported} positions${mode === "new_account" ? ` to ${accountName}` : ""} (${result.mode})`
            : `✗ ${result.error}`}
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
