"use client";

import React, { useMemo, useState } from "react";
import { useFormat } from "@/lib/useFormat";
import type {
  ScreenerLatestMeta,
  DocLoaderLatestMeta,
  AnalystLatestMeta,
  PortfolioMetricsResponse,
} from "@/lib/types";

type Props = {
  screenerMeta: ScreenerLatestMeta | null;
  docMeta: DocLoaderLatestMeta | null;
  analystMeta: AnalystLatestMeta | null;
  portfolio: PortfolioMetricsResponse | null;

  onRunScreener: () => Promise<void>;
  onRunDocLoader: () => Promise<void>;
  onRunAnalyst: () => Promise<void>;
  onRefreshAll: () => Promise<void>;
};

function badge(status: string, tone: "ok" | "warn" | "bad" | "neutral" = "neutral") {
  const base =
    "inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium";
  const cls =
    tone === "ok"
      ? "border-emerald-300 bg-emerald-50 text-emerald-800"
      : tone === "warn"
      ? "border-amber-300 bg-amber-50 text-amber-900"
      : tone === "bad"
      ? "border-rose-300 bg-rose-50 text-rose-900"
      : "border-zinc-300 bg-zinc-50 text-zinc-800";
  return <span className={`${base} ${cls}`}>{status}</span>;
}

export default function PipelineFreshnessBanner(props: Props) {
  const { fmtDT } = useFormat();
  const [busy, setBusy] = useState<string | null>(null);

  function fmt(ts?: string | null) {
    if (!ts) return "\u2014";
    const d = new Date(ts);
    if (Number.isNaN(d.getTime())) return ts;
    return fmtDT(d);
  }

  const screenerTone = useMemo(() => {
    if (!props.screenerMeta?.run_ts) return "warn";
    return "ok";
  }, [props.screenerMeta?.run_ts]);

  const docTone = useMemo(() => {
    if (!props.docMeta?.run_ts) return "warn";
    if ((props.docMeta.status || "").toLowerCase() === "failed") return "bad";
    if ((props.docMeta.status || "").toLowerCase() === "running") return "warn";
    return "ok";
  }, [props.docMeta?.run_ts, props.docMeta?.status]);

  const analystTone = useMemo(() => {
    if (!props.analystMeta?.run_ts) return "warn";
    return "ok";
  }, [props.analystMeta?.run_ts]);

  const portTone = useMemo(() => {
    if (!props.portfolio?.as_of) return "warn";
    return "ok";
  }, [props.portfolio?.as_of]);

  async function run(label: string, fn: () => Promise<void>) {
    setBusy(label);
    try {
      await fn();
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="rounded-xl border bg-white p-4 shadow-sm">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="text-sm font-semibold">Pipeline freshness</div>
          <div className="text-xs text-zinc-600">
            Quick view of last run timestamps + one-click updates.
          </div>
        </div>

        <button
          className="rounded-lg border px-3 py-2 text-sm hover:bg-zinc-50 disabled:opacity-50"
          disabled={!!busy}
          onClick={() => run("refresh", props.onRefreshAll)}
        >
          {busy === "refresh" ? "Refreshing…" : "Refresh status"}
        </button>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-4">
        <div className="rounded-lg border p-3">
          <div className="flex items-center justify-between">
            <div className="text-sm font-medium">Screener</div>
            {badge(props.screenerMeta?.run_ts ? "Ready" : "Missing", screenerTone as any)}
          </div>
          <div className="mt-1 text-xs text-zinc-600">Last run: {fmt(props.screenerMeta?.run_ts)}</div>
          <div className="mt-2 flex gap-2">
            <button
              className="w-full rounded-lg bg-black px-3 py-2 text-sm text-white disabled:opacity-50"
              disabled={!!busy}
              onClick={() => run("screener", props.onRunScreener)}
            >
              {busy === "screener" ? "Refreshing Screening…" : "Refresh Screening"}
            </button>
          </div>
        </div>

        <div className="rounded-lg border p-3">
          <div className="flex items-center justify-between">
            <div className="text-sm font-medium">Doc Loader</div>
            {badge(
              props.docMeta?.status ? props.docMeta.status : "Missing",
              docTone as any
            )}
          </div>
          <div className="mt-1 text-xs text-zinc-600">Last run: {fmt(props.docMeta?.run_ts)}</div>
          <div className="mt-1 text-xs text-zinc-600">
            Coverage:{" "}
            {props.docMeta?.coverage?.symbols_with_docs ?? "—"} symbols /{" "}
            {props.docMeta?.coverage?.chunks_total ?? "—"} chunks
          </div>
          <div className="mt-2 flex gap-2">
            <button
              className="w-full rounded-lg bg-black px-3 py-2 text-sm text-white disabled:opacity-50"
              disabled={!!busy}
              onClick={() => run("doc", props.onRunDocLoader)}
            >
              {busy === "doc" ? "Running…" : "Run Doc Loader"}
            </button>
          </div>
          {props.docMeta?.error ? (
            <div className="mt-2 text-xs text-rose-700">{props.docMeta.error}</div>
          ) : null}
        </div>

        <div className="rounded-lg border p-3">
          <div className="flex items-center justify-between">
            <div className="text-sm font-medium">Analyst</div>
            {badge(props.analystMeta?.run_ts ? "Ready" : "Missing", analystTone as any)}
          </div>
          <div className="mt-1 text-xs text-zinc-600">Last run: {fmt(props.analystMeta?.run_ts)}</div>
          <div className="mt-1 text-xs text-zinc-600">
            Rows: {props.analystMeta?.rows_written ?? "—"}
          </div>
          <div className="mt-2 flex gap-2">
            <button
              className="w-full rounded-lg bg-black px-3 py-2 text-sm text-white disabled:opacity-50"
              disabled={!!busy}
              onClick={() => run("analyst", props.onRunAnalyst)}
            >
              {busy === "analyst" ? "Refreshing Analysis…" : "Refresh Analysis"}
            </button>
          </div>
        </div>

        <div className="rounded-lg border p-3">
          <div className="flex items-center justify-between">
            <div className="text-sm font-medium">Portfolio</div>
            {badge(props.portfolio?.as_of ? "Ready" : "Missing", portTone as any)}
          </div>
          <div className="mt-1 text-xs text-zinc-600">As of: {fmt(props.portfolio?.as_of)}</div>
          <div className="mt-1 text-xs text-zinc-600">
            Value:{" "}
            {props.portfolio?.total_value != null
              ? props.portfolio.total_value.toLocaleString()
              : "—"}
          </div>
          <div className="mt-2 text-xs text-zinc-600">
            (Portfolio refresh is currently tied to the metrics endpoint.)
          </div>
        </div>
      </div>
    </div>
  );
}
