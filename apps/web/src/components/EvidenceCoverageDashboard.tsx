"use client";

import React from "react";
import { useFormat } from "@/lib/useFormat";
import type { DocCoverageResponse } from "@/lib/types";

type Props = {
  coverage: DocCoverageResponse | null;
  loading?: boolean;
  error?: string | null;
  onRefresh: () => Promise<void>;
};

export default function EvidenceCoverageDashboard({
  coverage,
  loading,
  error,
  onRefresh,
}: Props) {
  const { fmtDT } = useFormat();

  function fmt(ts?: string | null) {
    if (!ts) return "\u2014";
    const d = new Date(ts);
    if (Number.isNaN(d.getTime())) return ts;
    return fmtDT(d);
  }

  return (
    <div className="rounded-xl border bg-white p-4 shadow-sm">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="text-sm font-semibold">Evidence coverage (Top 50 screener)</div>
          <div className="text-xs text-zinc-600">
            Tracks which screener names have filings/news chunks loaded into the RAG layer.
          </div>
        </div>
        <button
          className="rounded-lg border px-3 py-2 text-sm hover:bg-zinc-50 disabled:opacity-50"
          disabled={!!loading}
          onClick={() => onRefresh()}
        >
          {loading ? "Refreshing…" : "Refresh coverage"}
        </button>
      </div>

      {error ? <div className="mt-3 text-sm text-rose-700">{error}</div> : null}

      <div className="mt-4 flex flex-wrap gap-3 text-xs text-zinc-700">
        <div className="rounded-lg border bg-zinc-50 px-3 py-2">
          Screener run: <span className="font-medium">{fmt(coverage?.target_run_ts)}</span>
        </div>
        <div className="rounded-lg border bg-zinc-50 px-3 py-2">
          With docs:{" "}
          <span className="font-medium">
            {coverage?.summary?.with_docs ?? "—"} / {coverage?.summary?.symbols ?? "—"}
          </span>
        </div>
        <div className="rounded-lg border bg-zinc-50 px-3 py-2">
          Coverage:{" "}
          <span className="font-medium">
            {coverage?.summary?.pct != null
              ? `${Math.round(coverage.summary.pct * 100)}%`
              : "—"}
          </span>
        </div>
      </div>

      <div className="mt-4 overflow-auto rounded-lg border">
        <table className="min-w-[900px] w-full text-sm">
          <thead className="bg-zinc-50 text-left">
            <tr>
              <th className="p-2">Symbol</th>
              <th className="p-2">Name</th>
              <th className="p-2">Chunks</th>
              <th className="p-2">Latest published</th>
              <th className="p-2">Doc types</th>
              <th className="p-2">Status</th>
            </tr>
          </thead>
          <tbody>
            {(coverage?.rows || []).map((r) => (
              <tr key={r.symbol} className="border-t">
                <td className="p-2 font-mono">{r.symbol}</td>
                <td className="p-2">{r.name ?? "—"}</td>
                <td className="p-2">{r.chunks}</td>
                <td className="p-2">{fmt(r.latest_published_at)}</td>
                <td className="p-2">{(r.doc_types || []).join(", ") || "—"}</td>
                <td className="p-2">
                  {r.has_docs ? (
                    <span className="inline-flex rounded-full border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-xs text-emerald-800">
                      Covered
                    </span>
                  ) : (
                    <span className="inline-flex rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs text-amber-900">
                      Missing
                    </span>
                  )}
                </td>
              </tr>
            ))}
            {!coverage?.rows?.length ? (
              <tr>
                <td className="p-3 text-zinc-600" colSpan={6}>
                  No coverage data yet. Rebuild Universe → Refresh Screening → Refresh Filings.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </div>
  );
}
