import type { SymbolCandidate } from "@/lib/types";

function scoreCandidate(query: string, candidate: SymbolCandidate): number {
  const q = query.trim().toUpperCase();
  const ticker = (candidate.ticker || "").trim().toUpperCase();
  if (!q || !ticker) return 10_000;
  if (ticker === q) return -1_000;
  const tier = Number(candidate.match_tier || 4);
  const confidence = Number(candidate.confidence || 0);
  return tier * 100 - confidence * 10 + ticker.localeCompare(q) / 1000;
}

export function rankSymbolCandidates(query: string, candidates: SymbolCandidate[] | undefined | null): SymbolCandidate[] {
  const rows = Array.isArray(candidates) ? candidates.filter((c) => !!c?.ticker) : [];
  return [...rows].sort((a, b) => {
    const sa = scoreCandidate(query, a);
    const sb = scoreCandidate(query, b);
    if (sa !== sb) return sa - sb;
    return (a.ticker || "").localeCompare(b.ticker || "");
  });
}
