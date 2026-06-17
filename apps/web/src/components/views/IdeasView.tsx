"use client";

import React, { useState, useEffect, useCallback } from "react";
import { opportunities } from "@/lib/client";
import { useChat } from "@/providers/ChatProvider";
import { useWatchlist } from "@/providers/WatchlistProvider";
import { OpportunityCard } from "@/components/opportunities/OpportunityCard";

type Props = {
  onOpenSymbol: (symbol: string) => void;
};

export function IdeasView({ onOpenSymbol }: Props) {
  const [opps, setOpps] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const { sendMessage } = useChat();
  const { isWatched, toggle: toggleWatch } = useWatchlist();

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    opportunities(50)
      .then((r: any) => {
        if (!cancelled) setOpps(r?.opportunities || []);
      })
      .catch(() => {})
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  const askDawo = useCallback((prompt: string) => {
    sendMessage(prompt, { screen: "opportunities" });
  }, [sendMessage]);

  if (loading) return <div style={{ padding: 20, color: "var(--muted)" }}>Loading ideas...</div>;
  if (opps.length === 0) return <div style={{ padding: 20, color: "var(--muted)" }}>No ideas yet. Ask Dawo to screen for opportunities.</div>;

  return (
    <div style={{ padding: "8px 12px" }}>
      {/* The shared "Ideas" ViewHeader titles this view — keep just a plain,
          non-uppercase count caption (no duplicate ALL-CAPS title). */}
      <div style={{ fontSize: "0.72rem", color: "var(--muted)", padding: "4px 0 8px" }}>
        {opps.length} ranked by upside
      </div>
      <div className="researchCardGrid">
        {opps.map((o: any) => (
          <OpportunityCard
            key={o.symbol}
            opportunity={o}
            onOpenResearch={onOpenSymbol}
            isWatched={isWatched(o.symbol)}
            onToggleWatchlist={(sym, e) => { e.stopPropagation(); toggleWatch(sym); }}
            onAskDawo={askDawo}
          />
        ))}
      </div>
    </div>
  );
}
