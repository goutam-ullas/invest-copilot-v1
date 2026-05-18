"use client";

/**
 * NewsEventStrip — recent material macro / policy / geopolitical events
 * surfaced above the regime header in the Macro tab.
 *
 * Reads /engines/news/macro-stream (filter: severity in (high,severe),
 * event_type in (macro_pivot, geopolitical, regulatory_action)). Renders
 * severity-coded pills with a click-to-expand detail drawer.
 *
 * Empty state: hides entirely (the strip should not occupy real estate
 * when nothing is happening — the Macro tab's regular sections still
 * carry the picture).
 */

import React, { useEffect, useState } from "react";
import { fetchMacroNewsStream } from "@/lib/client";
import type { NewsEvent, NewsEventSeverity } from "@/lib/types";
import { Jargon } from "@/components/shared/Jargon";

type Props = {
  region: string;
  onSelect?: (event: NewsEvent) => void;
};

const SEVERITY_TONE: Record<
  string,
  { fg: string; bg: string; border: string; label: string }
> = {
  severe: { fg: "#f87171", bg: "rgba(248,113,113,0.12)", border: "#f8717155", label: "SEVERE" },
  high:   { fg: "#fbbf24", bg: "rgba(251,191,36,0.10)",  border: "#fbbf2455", label: "HIGH" },
  medium: { fg: "#94a3b8", bg: "rgba(148,163,184,0.10)", border: "#94a3b855", label: "MED" },
  low:    { fg: "#6b7280", bg: "rgba(107,114,128,0.06)", border: "#6b728044", label: "LOW" },
};

const EVENT_TYPE_LABEL: Record<string, string> = {
  macro_pivot:       "Macro pivot",
  geopolitical:      "Geopolitical",
  regulatory_action: "Regulatory",
  supply_disruption: "Supply",
  m_and_a:           "M&A",
  litigation:        "Litigation",
};

function timeAgo(iso: string): string {
  try {
    const ms = Date.now() - new Date(iso).getTime();
    const h = Math.floor(ms / 3_600_000);
    if (h < 1) return "just now";
    if (h < 24) return `${h}h ago`;
    const d = Math.floor(h / 24);
    return `${d}d ago`;
  } catch {
    return "";
  }
}

export function NewsEventStrip({ region, onSelect }: Props) {
  const [events, setEvents] = useState<NewsEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetchMacroNewsStream(region, 72, "high")
      .then((s) => {
        if (cancelled) return;
        setEvents(s.events || []);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(String(e?.message || e));
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [region]);

  if (loading || error || events.length === 0) {
    // Quietly hide when nothing material has happened. The Macro tab's
    // panels still render the broader picture.
    return null;
  }

  return (
    <div
      style={{
        background: "var(--card, #16181c)",
        border: "1px solid var(--border, rgba(255,255,255,0.08))",
        borderRadius: 12,
        padding: "12px 16px",
        display: "flex",
        flexDirection: "column",
        gap: 8,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          fontSize: "0.66rem",
          textTransform: "uppercase",
          letterSpacing: "0.08em",
          fontWeight: 700,
          color: "var(--muted)",
        }}
      >
        Recent macro events · last 72h
        <Jargon term="news_event_severity" iconOnly />
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        {events.slice(0, 6).map((e) => {
          const tone =
            SEVERITY_TONE[(e.severity || "medium") as NewsEventSeverity] ||
            SEVERITY_TONE.medium;
          return (
            <button
              key={e.article_id}
              type="button"
              onClick={() => onSelect?.(e)}
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                padding: "8px 10px",
                background: "rgba(255,255,255,0.02)",
                border: "1px solid rgba(255,255,255,0.06)",
                borderRadius: 8,
                cursor: onSelect ? "pointer" : "default",
                textAlign: "left",
                fontFamily: "inherit",
                color: "var(--text)",
                transition: "border-color 0.15s ease",
              }}
              onMouseEnter={(ev) => {
                if (onSelect) ev.currentTarget.style.borderColor = "var(--accent, #1A8FD4)";
              }}
              onMouseLeave={(ev) => {
                ev.currentTarget.style.borderColor = "rgba(255,255,255,0.06)";
              }}
            >
              <span
                style={{
                  padding: "2px 8px",
                  fontSize: "0.62rem",
                  fontWeight: 700,
                  letterSpacing: "0.05em",
                  color: tone.fg,
                  background: tone.bg,
                  border: `1px solid ${tone.border}`,
                  borderRadius: 4,
                  flexShrink: 0,
                }}
              >
                {tone.label}
              </span>
              {e.event_type && (
                <span
                  style={{
                    fontSize: "0.66rem",
                    color: "var(--muted)",
                    fontWeight: 600,
                    flexShrink: 0,
                  }}
                >
                  {EVENT_TYPE_LABEL[e.event_type] || e.event_type}
                </span>
              )}
              <span
                style={{
                  fontSize: "0.84rem",
                  color: "var(--text)",
                  flex: 1,
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                {e.headline}
              </span>
              <span style={{ fontSize: "0.66rem", color: "var(--muted)", flexShrink: 0 }}>
                {timeAgo(e.classified_at)}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
