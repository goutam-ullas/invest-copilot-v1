"use client";

/**
 * ExportMemoButton — "save to your world" affordance on a symbol page.
 * Exports the Lead Analyst verdict as a portable investment memo:
 *   • Markdown (.md) — opens in Word / Notion / Obsidian, edit & share
 *   • PDF — print-ready HTML that auto-opens the browser print dialog
 *
 * Server-side Pro-gated. Follows show-don't-hide: always visible; a Starter
 * click surfaces an inline upgrade nudge (403), and "no analysis yet" (404)
 * is explained rather than failing silently.
 */

import { useState, useCallback, useRef } from "react";
import { exportMemo, exportFullModel, importModel } from "@/lib/client";
import { ModelDiffCard } from "@/components/chat/ModelDiffCard";

type Status = { kind: "idle" | "working" | "pro" | "none" | "error"; msg?: string };

export function ExportMemoButton({ symbol }: { symbol: string }) {
  const [status, setStatus] = useState<Status>({ kind: "idle" });
  const [diff, setDiff] = useState<any | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const handle = useCallback((e: any) => {
    const code = e?.status;
    if (code === 403) setStatus({ kind: "pro", msg: "This is a Pro feature." });
    else if (code === 404) setStatus({ kind: "none", msg: "Run an analysis on this stock first, then export." });
    else if (code === 400) setStatus({ kind: "error", msg: "Couldn't read an Inputs sheet — export the model, edit it, then re-upload." });
    else setStatus({ kind: "error", msg: "Export failed — please try again." });
  }, []);

  const run = useCallback(async (format: "md" | "pdf" | "xlsx") => {
    setStatus({ kind: "working" });
    try {
      await exportMemo(symbol, format);
      setStatus({ kind: "idle" });
    } catch (e: any) { handle(e); }
  }, [symbol, handle]);

  // Full Damodaran-style model workbook — static values or live Excel formulas.
  const runModel = useCallback(async (formulas: boolean) => {
    setStatus({ kind: "working" });
    try {
      await exportFullModel(symbol, formulas);
      setStatus({ kind: "idle" });
    } catch (e: any) { handle(e); }
  }, [symbol, handle]);

  // Round-trip: re-upload the edited model → reprice + diff vs Dawo's base case.
  const onUpload = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (e.target) e.target.value = "";  // allow re-selecting the same file
    if (!file) return;
    setStatus({ kind: "working" }); setDiff(null);
    try {
      const result = await importModel(symbol, file);
      setDiff(result);
      setStatus({ kind: "idle" });
    } catch (err: any) { handle(err); }
  }, [symbol, handle]);

  const working = status.kind === "working";

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
      <span style={{ fontSize: "0.7rem", fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
        Export memo
      </span>
      <button type="button" onClick={() => run("md")} disabled={working} style={btnStyle(working)} title="Download as Markdown — opens in Word, Notion, Obsidian">
        {working ? "…" : "Markdown"}
      </button>
      <button type="button" onClick={() => run("xlsx")} disabled={working} style={btnStyle(working)} title="Download an editable Excel model — tweak the assumptions and re-import to reprice">
        {working ? "…" : "Excel"}
      </button>
      <button type="button" onClick={() => run("pdf")} disabled={working} style={btnStyle(working)} title="Open a print-ready page — save as PDF from the print dialog">
        {working ? "…" : "PDF"}
      </button>
      <span style={{ width: 1, height: 16, background: "var(--border)", margin: "0 2px" }} aria-hidden />
      <span style={{ fontSize: "0.7rem", fontWeight: 600, color: "var(--muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
        Full model
      </span>
      <button type="button" onClick={() => runModel(false)} disabled={working} style={btnStyle(working)} title="Download the full multi-sheet valuation model — year-by-year DCF, WACC build-up, terminal value, scenarios, sensitivity">
        {working ? "…" : "Spreadsheet"}
      </button>
      <button type="button" onClick={() => runModel(true)} disabled={working} style={btnStyle(working)} title="Download a live-formula model — edit an assumption and the valuation recomputes in Excel">
        {working ? "…" : "Editable (live)"}
      </button>
      <button type="button" onClick={() => fileRef.current?.click()} disabled={working} style={btnStyle(working)} title="Re-upload the model after editing its Inputs sheet — Dawo reprices and shows the diff vs its base case">
        {working ? "…" : "Import edited ↑"}
      </button>
      <input
        ref={fileRef}
        type="file"
        accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        onChange={onUpload}
        style={{ display: "none" }}
      />
      {status.msg && (
        <span
          style={{
            fontSize: "0.7rem",
            color: status.kind === "error" ? "var(--tone-bad, #f87171)" : "var(--text-2, var(--muted))",
          }}
        >
          {status.msg}
          {status.kind === "pro" && (
            <a href="#pricing" style={{ marginLeft: 6, color: "var(--accent, #1A8FD4)", textDecoration: "none" }}>
              Upgrade →
            </a>
          )}
        </span>
      )}
    </div>
    {diff && <ModelDiffCard result={diff} />}
    </div>
  );
}

function btnStyle(disabled: boolean): React.CSSProperties {
  return {
    fontSize: "0.72rem",
    fontWeight: 600,
    color: "var(--text-2, var(--text))",
    background: "var(--card2, var(--card))",
    border: "1px solid var(--border)",
    borderRadius: 6,
    padding: "3px 10px",
    cursor: disabled ? "default" : "pointer",
    opacity: disabled ? 0.5 : 1,
    fontFamily: "inherit",
  };
}
