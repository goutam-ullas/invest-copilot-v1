"use client";

import React from "react";
import type { AnalystChecklist } from "@/lib/types";

type Props = {
  checklist: AnalystChecklist | null | undefined;
};

function Row({ label, ok }: { label: string; ok: boolean | undefined }) {
  const tone =
    ok === true
      ? "border-emerald-300 bg-emerald-50 text-emerald-900"
      : ok === false
      ? "border-rose-300 bg-rose-50 text-rose-900"
      : "border-zinc-300 bg-zinc-50 text-zinc-800";

  return (
    <div className={`flex items-center justify-between rounded-lg border px-3 py-2 text-sm ${tone}`}>
      <span>{label}</span>
      <span className="font-mono text-xs">
        {ok === true ? "PASS" : ok === false ? "FAIL" : "—"}
      </span>
    </div>
  );
}

export default function AnalystChecklistCard({ checklist }: Props) {
  return (
    <div className="rounded-xl border bg-white p-4 shadow-sm">
      <div className="text-sm font-semibold">Analyst checklist</div>
      <div className="mt-1 text-xs text-zinc-600">
        A lightweight guardrail to make the research explainable.
      </div>

      <div className="mt-4 grid grid-cols-1 gap-2 md:grid-cols-2">
        <Row label="Minimum evidence present" ok={checklist?.min_evidence} />
        <Row label="Revenue trend discussed" ok={checklist?.revenue_trend} />
        <Row label="Profitability / FCF discussed" ok={checklist?.profitability_or_fcf} />
        <Row label="Balance sheet risk discussed" ok={checklist?.balance_sheet_risk} />
        <Row label="Guidance / outlook discussed" ok={checklist?.guidance_outlook} />

        <div className="rounded-lg border bg-zinc-50 px-3 py-2 text-sm">
          <div className="text-zinc-700">Evidence chunk count</div>
          <div className="mt-1 font-mono text-xs text-zinc-800">
            {checklist?.evidence_chunk_count ?? "—"}
          </div>
        </div>
      </div>
    </div>
  );
}
