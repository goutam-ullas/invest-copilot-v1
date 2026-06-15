/**
 * todayInsight — derive a short, subjective "what's worth a look in YOUR book
 * today" read from the morning brief, plus the per-symbol items it's about.
 *
 * Shared by the chat empty-state insight surface (which thesis to revisit /
 * what's carrying vs dragging the book). Pure + deterministic — no I/O.
 * Mirrors the web CopilotPanel logic so both surfaces read identically.
 */
import type { MorningBrief, ThesisHealthItem, TopMover } from "../types";

export type TodayInsight = {
  text: string;
  items: { symbol: string; reason?: string }[];
  kind: "thesis" | "mover" | "quiet";
};

function thesisReason(t: ThesisHealthItem): string {
  const r = (t.reason || "").trim();
  if (r && r.toLowerCase() !== "mixed signals" && r.toLowerCase() !== "no recent signals") {
    return r;
  }
  return t.status === "threatened" ? "Thesis under pressure" : "Worth watching";
}

function pctLabel(n: number): string {
  return `${n >= 0 ? "+" : ""}${n.toFixed(1)}%`;
}

export function deriveTodayInsight(b: MorningBrief | null | undefined): TodayInsight | null {
  if (!b || !b.ok || b.empty || b.skipped) return null;

  const td = Array.isArray(b.thesis_dashboard) ? b.thesis_dashboard : [];
  const atRisk = td.filter(
    (t): t is ThesisHealthItem =>
      !!(t && (t.status === "threatened" || t.status === "watch") && t.symbol),
  );
  if (atRisk.length === 1) {
    return {
      text: `${atRisk[0].symbol}'s thesis is the one to revisit today.`,
      items: [{ symbol: atRisk[0].symbol, reason: thesisReason(atRisk[0]) }],
      kind: "thesis",
    };
  }
  if (atRisk.length > 1) {
    return {
      text: `${atRisk.length} of your theses are worth a second look today.`,
      items: atRisk.slice(0, 6).map((t) => ({ symbol: t.symbol, reason: thesisReason(t) })),
      kind: "thesis",
    };
  }

  const movers = ((b.portfolio_recap?.top_movers || []) as TopMover[]).filter(
    (m): m is TopMover =>
      !!(m && m.symbol && typeof m.change_pct === "number" && Number.isFinite(m.change_pct)),
  );
  const up = movers.find((m) => m.change_pct > 0);
  const down = movers.find((m) => m.change_pct < 0);
  if (up && down) {
    return {
      text: `${up.symbol} is carrying you today; ${down.symbol} is the drag.`,
      items: [
        { symbol: up.symbol, reason: pctLabel(up.change_pct) },
        { symbol: down.symbol, reason: pctLabel(down.change_pct) },
      ],
      kind: "mover",
    };
  }
  if (up) {
    return {
      text: `${up.symbol} is leading your book today.`,
      items: [{ symbol: up.symbol, reason: pctLabel(up.change_pct) }],
      kind: "mover",
    };
  }
  if (down) {
    return {
      text: `${down.symbol} is weighing on you today.`,
      items: [{ symbol: down.symbol, reason: pctLabel(down.change_pct) }],
      kind: "mover",
    };
  }

  return {
    text: "Quiet on your holdings — a good day to look at what you're missing.",
    items: [],
    kind: "quiet",
  };
}

/** The chat prompt sent when a user taps an insight symbol. */
export function insightSymPrompt(sym: string, kind: TodayInsight["kind"]): string {
  if (kind === "thesis") {
    return `Why is ${sym}'s thesis under pressure right now? What's the trigger, and what would confirm or break it?`;
  }
  return `What's the latest on ${sym} — what changed today, is the thesis still intact, and what would I consider doing?`;
}
