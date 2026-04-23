"use client";

/**
 * CitedProse — Phase 7.26/D5
 *
 * Renders thesis / variant-perception prose with inline `[^N]` markers
 * parsed into superscript anchors, plus a numbered bibliography under
 * the paragraph. Matches the Markdown-footnote style readers already
 * recognize from Wikipedia / academic papers.
 *
 * Input:
 *   prose      — string with `[^N]` or `[^N,^M]` markers
 *   citations  — [{id, kind, label, source_line, source_url}]
 *   symbol     — used to scope anchor hashes (so multiple tabs don't
 *                collide — "#cite-1-NVDA")
 *
 * When `prose` has no markers OR `citations` is empty, degrades to
 * plain rendering — backwards-compatible for legacy rows written
 * before Phase 7.26.
 *
 * Marker -> anchor resolution is LENIENT: a stray `[^99]` with no
 * matching citation entry renders as plain text rather than a broken
 * link. The backend validator (`_validate_narrative`) rejects those
 * cases before persistence, so we should rarely see them — but the
 * UI stays honest if one slips through.
 */

import React from "react";
import { CitationPill } from "../shared/CitationPill";
import { kindLabel } from "@/lib/format";

export type Citation = {
  id: number;
  kind?: string | null;
  label?: string | null;
  source_line?: string | null;
  source_url?: string | null;
};

export type CitedProseProps = {
  prose: string;
  citations?: Citation[];
  symbol: string;
  /** Optional heading above the bibliography. Defaults to "Sources". */
  bibliographyHeading?: string;
};

const MARKER_RE = /\[\^(\d+(?:\s*,\s*\^?\d+)*)\]/g;

function parseMarker(body: string): number[] {
  return body
    .split(",")
    .map((s) => s.trim().replace(/^\^/, "").trim())
    .map((s) => Number.parseInt(s, 10))
    .filter((n) => Number.isInteger(n) && n > 0);
}

function anchorId(symbol: string, id: number): string {
  return `cite-${id}-${symbol.toUpperCase()}`;
}

export function CitedProse({
  prose,
  citations,
  symbol,
  bibliographyHeading = "Sources",
}: CitedProseProps) {
  const safeCitations = Array.isArray(citations) ? citations : [];
  const byId = new Map<number, Citation>();
  for (const c of safeCitations) {
    if (c && typeof c.id === "number") byId.set(c.id, c);
  }

  // Parse markers into a node stream interleaving text + anchors.
  const nodes: React.ReactNode[] = [];
  let lastIdx = 0;
  let key = 0;
  // Also track which ids were actually cited (so the bibliography only
  // shows entries the reader saw an anchor for — no orphan entries).
  const citedIds = new Set<number>();

  const text = prose || "";
  MARKER_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = MARKER_RE.exec(text)) !== null) {
    if (match.index > lastIdx) {
      nodes.push(
        <React.Fragment key={`t${key++}`}>{text.slice(lastIdx, match.index)}</React.Fragment>,
      );
    }
    const ids = parseMarker(match[1]);
    const validIds = ids.filter((id) => byId.has(id));
    if (validIds.length === 0) {
      // All ids invalid — drop the marker entirely (graceful degradation).
      lastIdx = match.index + match[0].length;
      continue;
    }
    for (const id of validIds) citedIds.add(id);
    nodes.push(<CiteMarker key={`c${key++}`} ids={validIds} symbol={symbol} citations={byId} />);
    lastIdx = match.index + match[0].length;
  }
  if (lastIdx < text.length) {
    nodes.push(
      <React.Fragment key={`t${key++}`}>{text.slice(lastIdx)}</React.Fragment>,
    );
  }

  const bibliography = safeCitations
    .filter((c) => citedIds.has(c.id))
    .sort((a, b) => a.id - b.id);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div
        style={{
          fontSize: "0.88rem",
          color: "var(--text)",
          lineHeight: 1.6,
          whiteSpace: "pre-wrap",
        }}
      >
        {nodes.length > 0 ? nodes : text}
      </div>
      {bibliography.length > 0 && (
        <div
          style={{
            padding: "10px 12px",
            background: "var(--card2, #1a1c20)",
            border: "1px solid var(--border, rgba(255,255,255,0.08))",
            borderRadius: 8,
            display: "flex",
            flexDirection: "column",
            gap: 6,
          }}
        >
          <div
            style={{
              fontSize: "0.58rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--muted)",
              fontWeight: 700,
            }}
          >
            {bibliographyHeading}
          </div>
          <ol
            style={{
              margin: 0,
              paddingLeft: 20,
              display: "flex",
              flexDirection: "column",
              gap: 6,
              fontSize: "0.74rem",
              color: "var(--muted)",
              lineHeight: 1.5,
            }}
          >
            {bibliography.map((c) => (
              <li
                key={c.id}
                id={anchorId(symbol, c.id)}
                // Phase 7.32 — tabIndex lets the superscript click handler
                // focus the bibliography entry for keyboard / screen-reader
                // users. `preventScroll:true` is set at focus-time so the
                // focus call doesn't fight smooth-scroll. Outline removed
                // because the card's own border is the visual affordance.
                tabIndex={-1}
                style={{ display: "flex", flexDirection: "column", gap: 3, outline: "none" }}
              >
                <span style={{ color: "var(--text)" }}>
                  {c.label || c.source_line || "Source"}
                </span>
                {c.source_line && c.source_line !== c.label && (
                  <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>
                    {c.source_line}
                  </span>
                )}
                {(c.source_url || c.kind) && (
                  <span>
                    {/* Phase 7.34/Bug 3c — kindLabel maps internal enums
                        ("filing_bull", "scenario_base", etc.) to public
                        names ("SEC filing", "Internal scenario") so the
                        UI never leaks raw enum text. */}
                    <CitationPill
                      label={kindLabel(c.kind)}
                      tooltip={c.source_line || c.label || undefined}
                      url={c.source_url || undefined}
                      compact
                    />
                  </span>
                )}
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}

function CiteMarker({
  ids,
  symbol,
  citations,
}: {
  ids: number[];
  symbol: string;
  citations: Map<number, Citation>;
}) {
  // Build a tooltip listing each cited source's source_line.
  const tooltipLines = ids
    .map((id) => {
      const c = citations.get(id);
      if (!c) return null;
      return `[${id}] ${c.label || c.source_line || c.kind || "source"}`;
    })
    .filter((s): s is string => !!s);
  const tooltip = tooltipLines.join("\n");
  // Phase 7.32 — intercept the anchor navigation so the app-level hash
  // router doesn't see a hashchange event and dump the user back to
  // portfolio. We still keep `href` so middle-/cmd-click preserve the
  // native "open in new tab" + copy-link behaviors. On primary click we
  // manually scroll + pushState (pushState does NOT fire hashchange).
  const onCiteClick = (e: React.MouseEvent<HTMLAnchorElement>, id: number) => {
    // Let browsers handle modified clicks (new tab/window, etc).
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    e.preventDefault();
    if (typeof document === "undefined") return;
    const hash = anchorId(symbol, id);
    const el = document.getElementById(hash);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
      // focus() with preventScroll avoids racing the smooth-scroll above.
      try {
        (el as HTMLElement).focus({ preventScroll: true });
      } catch {
        // Older browsers without FocusOptions — silent fallback.
      }
    }
    if (typeof window !== "undefined" && window.history?.pushState) {
      // pushState keeps the hash in the URL (shareable / Back works) but
      // deliberately does NOT fire hashchange, so AppLayout.onHash never
      // runs — symbol overlay stays open.
      try {
        window.history.pushState(null, "", `#${hash}`);
      } catch {
        // cross-origin / opaque — not fatal.
      }
    }
  };

  return (
    <sup style={{ margin: "0 1px", fontSize: "0.7em", fontWeight: 600 }}>
      {ids.map((id, i) => (
        <React.Fragment key={id}>
          {i > 0 && <span style={{ color: "var(--muted)" }}>,</span>}
          <a
            href={`#${anchorId(symbol, id)}`}
            title={tooltip}
            onClick={(e) => onCiteClick(e, id)}
            style={{
              color: "var(--accent, #4ea1d3)",
              textDecoration: "none",
              padding: "0 2px",
            }}
          >
            {id}
          </a>
        </React.Fragment>
      ))}
    </sup>
  );
}
