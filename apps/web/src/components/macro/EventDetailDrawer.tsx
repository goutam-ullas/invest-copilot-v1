"use client";

/**
 * EventDetailDrawer — modal sheet over the Macro tab showing one news
 * event's full payload: headline, source, rationale, severity badge,
 * event_type tag, affected symbols, industries, link to the underlying
 * article.
 */

import React, { useEffect } from "react";
import type { NewsEvent } from "@/lib/types";
import { useIsMobile } from "@/lib/useIsMobile";
import { stripHtml } from "@/lib/sanitize";

type Props = {
  event: NewsEvent;
  onClose: () => void;
};

const SEVERITY_TONE: Record<string, { fg: string; bg: string; border: string }> = {
  severe: { fg: "#f87171", bg: "rgba(248,113,113,0.12)", border: "#f8717155" },
  high:   { fg: "#fbbf24", bg: "rgba(251,191,36,0.10)",  border: "#fbbf2455" },
  medium: { fg: "#94a3b8", bg: "rgba(148,163,184,0.10)", border: "#94a3b855" },
  low:    { fg: "#6b7280", bg: "rgba(107,114,128,0.06)", border: "#6b728044" },
};

const EVENT_TYPE_LABEL: Record<string, string> = {
  macro_pivot:        "Macro pivot",
  geopolitical:       "Geopolitical",
  regulatory_action:  "Regulatory action",
  supply_disruption:  "Supply disruption",
  m_and_a:            "M&A",
  litigation:         "Litigation",
  cyber_incident:     "Cyber incident",
  management_change:  "Management change",
  customer_event:     "Customer event",
  product_launch:     "Product launch",
  other:              "Other",
};

function formatTs(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function EventDetailDrawer({ event, onClose }: Props) {
  const isMobile = useIsMobile();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const tone = SEVERITY_TONE[(event.severity || "medium") as string] || SEVERITY_TONE.medium;
  const sevLabel = (event.severity || "medium").toUpperCase();

  return (
    <div
      onClick={onClose}
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(0,0,0,0.55)",
        zIndex: 1100,
        display: "flex",
        justifyContent: "flex-end",
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: "min(540px, 100vw)",
          height: "100vh",
          background: "var(--card, #16181c)",
          borderLeft: "1px solid var(--border, rgba(255,255,255,0.10))",
          padding: isMobile ? "16px 16px" : "20px 24px",
          overflowY: "auto",
          display: "flex",
          flexDirection: "column",
          gap: 14,
        }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <span
            style={{
              padding: "3px 10px",
              fontSize: "0.66rem",
              fontWeight: 700,
              letterSpacing: "0.06em",
              color: tone.fg,
              background: tone.bg,
              border: `1px solid ${tone.border}`,
              borderRadius: 4,
            }}
          >
            {sevLabel}
          </span>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            style={{
              background: "transparent",
              border: "none",
              color: "var(--muted)",
              fontSize: "1.2rem",
              cursor: "pointer",
            }}
          >
            ✕
          </button>
        </div>

        <h2 style={{ margin: 0, fontSize: "1.05rem", fontWeight: 700, lineHeight: 1.35, overflowWrap: "anywhere" }}>
          {stripHtml(event.headline)}
        </h2>

        <div style={{ fontSize: "0.74rem", color: "var(--muted)" }}>
          {EVENT_TYPE_LABEL[event.event_type || ""] || event.event_type || "Event"} ·{" "}
          {event.source} · {formatTs(event.published_at || event.classified_at)}
        </div>

        {event.rationale && (
          <div
            style={{
              padding: "10px 12px",
              background: "rgba(26,143,212,0.05)",
              border: "1px solid rgba(26,143,212,0.18)",
              borderRadius: 6,
              fontSize: "0.84rem",
              color: "var(--text)",
              lineHeight: 1.5,
            }}
          >
            <div
              className="rd-sechead"
              style={{
                fontSize: "0.62rem",
                color: "var(--muted)",
                textTransform: "uppercase",
                letterSpacing: "0.08em",
                fontWeight: 600,
                marginBottom: 4,
              }}
            >
              Why it matters
            </div>
            {event.rationale}
          </div>
        )}

        {event.horizon_impact_days != null && (
          <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>
            Estimated horizon: <strong className="rd-num" style={{ color: "var(--text)" }}>{event.horizon_impact_days} days</strong>
          </div>
        )}

        {event.affected_symbols.length > 0 && (
          <div>
            <div
              className="rd-sechead"
              style={{
                fontSize: "0.62rem",
                color: "var(--muted)",
                textTransform: "uppercase",
                letterSpacing: "0.08em",
                fontWeight: 600,
                marginBottom: 6,
              }}
            >
              Affected symbols
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {event.affected_symbols.slice(0, 20).map((sym) => (
                <span
                  key={sym}
                  style={{
                    padding: "2px 8px",
                    fontSize: "0.72rem",
                    background: "var(--bg-inset)",
                    border: "1px solid var(--border)",
                    borderRadius: 999,
                    color: "var(--text)",
                    fontWeight: 600,
                  }}
                >
                  {sym}
                </span>
              ))}
            </div>
          </div>
        )}

        {event.industries_touched.length > 0 && (
          <div>
            <div
              className="rd-sechead"
              style={{
                fontSize: "0.62rem",
                color: "var(--muted)",
                textTransform: "uppercase",
                letterSpacing: "0.08em",
                fontWeight: 600,
                marginBottom: 6,
              }}
            >
              Industries touched
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {event.industries_touched.slice(0, 10).map((ind) => (
                <span
                  key={ind}
                  style={{
                    padding: "2px 8px",
                    fontSize: "0.72rem",
                    background: "var(--bg-inset)",
                    border: "1px solid var(--border)",
                    borderRadius: 999,
                    color: "var(--muted)",
                  }}
                >
                  {ind}
                </span>
              ))}
            </div>
          </div>
        )}

        {event.url && (
          <a
            href={event.url}
            target="_blank"
            rel="noopener noreferrer"
            style={{
              marginTop: "auto",
              fontSize: "0.82rem",
              color: "var(--accent, #1A8FD4)",
              textDecoration: "none",
            }}
          >
            Read original article →
          </a>
        )}
      </div>
    </div>
  );
}
