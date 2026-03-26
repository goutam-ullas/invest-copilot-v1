"use client";

import { useState } from "react";
import { portfolioImportCsv } from "@/lib/client";

type Props = {
  onDone: () => void;
};

const MODES = [
  { id: "merge" as const, label: "Merge", desc: "Update existing positions, add new ones" },
  { id: "replace" as const, label: "Replace", desc: "Delete all existing, start fresh with this CSV" },
  { id: "append" as const, label: "Append", desc: "Only add positions not already in portfolio" },
];

export function CsvImportPanel({ onDone }: Props) {
  const [mode, setMode] = useState<"merge" | "replace" | "append">("merge");
  const [file, setFile] = useState<File | null>(null);
  const [importing, setImporting] = useState(false);
  const [result, setResult] = useState<any>(null);

  const handleImport = async () => {
    if (!file) return;
    setImporting(true);
    try {
      const r = await portfolioImportCsv(file, null, mode);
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
        disabled={!file || importing}
        style={{ width: "100%", padding: "12px" }}
      >
        {importing ? "Importing..." : `Import portfolio (${mode})`}
      </button>

      {/* Result feedback */}
      {result && (
        <div style={{
          marginTop: 12, padding: "10px 12px", borderRadius: 6, fontSize: "0.82rem",
          background: result.ok ? "rgba(74,222,128,0.08)" : "rgba(248,113,113,0.08)",
          color: result.ok ? "var(--tone-good)" : "#f87171",
        }}>
          {result.ok
            ? `✓ Imported ${result.imported} positions (${result.mode})`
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
