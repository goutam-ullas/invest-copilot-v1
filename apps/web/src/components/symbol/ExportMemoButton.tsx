"use client";

/**
 * ExportMemoButton — "save to your world" affordance on a symbol page.
 * One artifact per use case (no more "which .xlsx do I pick?"):
 *   • Memo — the writeup: Markdown (.md, edit in Word/Notion/Obsidian) or PDF
 *     (print-ready HTML that auto-opens the print dialog).
 *   • Model — the numbers: a single live-formula valuation workbook (.xlsx),
 *     editable in Excel and round-trippable via "Import edited ↑". The same
 *     model can be edited live in-app (valuation panel → "Compare to Dawo").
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

  const run = useCallback(async (format: "md" | "pdf") => {
    setStatus({ kind: "working" });
    try {
      await exportMemo(symbol, format);
      setStatus({ kind: "idle" });
    } catch (e: any) { handle(e); }
  }, [symbol, handle]);

  // Full Damodaran-style model workbook — always the live-formula (editable)
  // build: it's the superset (a static snapshot is just this without formulas)
  // and it's what the round-trip Import edits.
  const runModel = useCallback(async () => {
    setStatus({ kind: "working" });
    try {
      await exportFullModel(symbol, true);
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
    {/* Legibility pass 2 (S12): one "Export" control; the four formats open beneath it. */}
    <details data-testid="export-menu" style={{ position: "relative" }}>
      <summary style={{ cursor: "pointer", listStyle: "none", display: "inline-flex", alignItems: "center", gap: 6, background: "var(--card2)", color: "var(--text)", border: "1px solid var(--border)", borderRadius: 8, padding: "7px 14px", fontSize: "0.82rem", fontWeight: 600 }}>
        Export ▾
      </summary>
    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", marginTop: 8, padding: "8px 10px", borderRadius: 8, border: "1px solid var(--border-soft)", background: "var(--card)" }}>
      <span style={{ fontSize: "0.7rem", fontWeight: 600, color: "var(--text-2)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
        Memo
      </span>
      <button type="button" onClick={() => run("md")} disabled={working} style={btnStyle(working)} title="The writeup as Markdown — edit in Word, Notion, Obsidian">
        {working ? "…" : "Markdown"}
      </button>
      <button type="button" onClick={() => run("pdf")} disabled={working} style={btnStyle(working)} title="The writeup as a print-ready page — save as PDF from the print dialog">
        {working ? "…" : "PDF"}
      </button>
      <span style={{ width: 1, height: 16, background: "var(--border)", margin: "0 2px" }} aria-hidden />
      <span style={{ fontSize: "0.7rem", fontWeight: 600, color: "var(--text-2)", textTransform: "uppercase", letterSpacing: "0.04em" }}>
        Model
      </span>
      <button type="button" onClick={() => runModel()} disabled={working} style={btnStyle(working)} title="The full valuation model (.xlsx) — year-by-year DCF, WACC build-up, terminal value, scenarios, sensitivity. Live Excel formulas: edit an assumption and it recomputes. Edit it live in Dawo instead via the valuation panel.">
        {working ? "…" : "Model (Excel)"}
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
    </details>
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
