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
import { SourceCard } from "../shared/SourceCard";
import { kindLabel } from "@/lib/format";
import type { EvidenceItem, EvidenceDatapoint } from "@/lib/symbolTypes";

export type Citation = {
  id: number;
  kind?: string | null;
  label?: string | null;
  source_line?: string | null;
  source_url?: string | null;
  // ── Evidence Ledger v2 — rich source fields. Present on rows analyzed with
  // EVIDENCE_LEDGER_V2_ENABLED; absent on legacy rows (UI degrades to the
  // kind + source_line one-liner). ──
  source_name?: string | null;
  source_type?: string | null;
  provenance_class?: string | null;
  as_of?: string | null;
  excerpt?: string | null;
  datapoint?: EvidenceDatapoint | null;
  trust_tier?: number | null;
};

/** True when a citation carries Evidence Ledger v2 richness (a verbatim
 *  excerpt or a concrete datapoint) → render it as a full SourceCard. */
function isRichCitation(c: Citation): boolean {
  return !!(c && (c.excerpt || c.datapoint || c.source_name));
}

/** Map a CitedProse Citation onto the EvidenceItem shape SourceCard expects. */
function toEvidenceItem(c: Citation): EvidenceItem {
  return {
    id: c.id,
    source_name: c.source_name || kindLabel(c.kind),
    source_type: c.source_type ?? c.kind ?? null,
    provenance_class: (c.provenance_class as EvidenceItem["provenance_class"]) ?? null,
    source_url: c.source_url ?? null,
    as_of: c.as_of ?? null,
    excerpt: c.excerpt ?? null,
    datapoint: c.datapoint ?? null,
    trust_tier: c.trust_tier ?? null,
  };
}

export type CitedProseProps = {
  prose: string;
  citations?: Citation[];
  symbol: string;
  /** Optional heading above the bibliography. Defaults to "Sources". */
  bibliographyHeading?: string;
  /** Phase O — hide the bibliography block (e.g. when this CitedProse
   *  instance is the WhyNowCallout body and the main thesis CitedProse
   *  renders the consolidated bibliography below). */
  hideBibliography?: boolean;
  /** Phase O — additional citation ids to include in the bibliography
   *  (typically pre-scanned from a sibling prose block like why_now so
   *  the consolidated bibliography under the main thesis includes its
   *  citations too). */
  extraCitedIds?: number[];
  /** Phase O3 — wrap dollar amounts and percentages in <strong> tags
   *  with tone-coded color so numeric anchors stand out from the flowing
   *  prose. Default false; set true for the main thesis prose. */
  highlightNumbers?: boolean;
  /** Phase O4 — drop bibliography entries whose `kind` is in this set
   *  (e.g. "internal_scenario" — those echo bull/base/bear catalyst
   *  strings already rendered elsewhere on the page). Default empty. */
  excludeKinds?: string[];
  /** Phase O4 — group bibliography entries by `kind` with a small
   *  separator. Default false (flat numbered list). */
  groupBibliographyByKind?: boolean;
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

// Phase O3 + O3b + O3c — regex matching numeric anchors AND verdict words.
//   Numbers: dollar amounts ($100, $1,234.56), signed percentages
//   (+5%, -12.3%, ~7%, 100%, 10%+, 44%), basis points (100bps).
//   Verdicts: POSITIVE / NEUTRAL / NEGATIVE (and legacy BUY / SELL /
//   HOLD), case-sensitive uppercase as a whole word so we don't
//   accidentally color a lower-case "positive earnings surprise".
//
// Phase O3c — the sign-prefix character class is now gated by a
// `(?<![0-9–—])` lookbehind so a `-` between two digits (range
// notation like "2-3%") is NOT treated as a negative sign. Without
// this, "2-3%" matched as `-3%` and rendered red even though the
// range "2-3%" is a positive growth band, not a loss.
const HIGHLIGHT_RE =
  /(?:\$[\d,]+(?:\.\d+)?[KMB]?|(?<![0-9–—])[+−-]?\d+(?:\.\d+)?\s*%(?:\+)?|\d+(?:\.\d+)?\s*bps|\b(?:POSITIVE|NEUTRAL|NEGATIVE|BUY|SELL|HOLD)\b)/g;

function tokenColor(token: string): string {
  // Verdict words — match BEFORE numeric checks so "POSITIVE" doesn't
  // fall through to the % branch.
  if (token === "POSITIVE" || token === "BUY") return "var(--tone-good, #4ade80)";
  if (token === "NEGATIVE" || token === "SELL") return "var(--tone-bad, #f87171)";
  if (token === "NEUTRAL" || token === "HOLD") return "var(--tone-warn, #fbbf24)";
  // Percentage with explicit positive sign or trailing "+" (e.g. "+5%", "10%+")
  if (token.includes("%")) {
    if (/^\+/.test(token) || /\+$/.test(token)) return "var(--tone-good, #4ade80)";
    if (/^[−-]/.test(token)) return "var(--tone-bad, #f87171)";
  }
  // Default: dollar amounts, unsigned percentages, bps — bright text.
  return "var(--text)";
}

function renderTextWithHighlights(
  text: string,
  keyPrefix: string,
): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let last = 0;
  let n = 0;
  HIGHLIGHT_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = HIGHLIGHT_RE.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const token = m[0];
    out.push(
      <strong
        key={`${keyPrefix}-n${n++}`}
        style={{ color: tokenColor(token), fontWeight: 700 }}
      >
        {token}
      </strong>,
    );
    last = m.index + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function CitedProse({
  prose,
  citations,
  symbol,
  bibliographyHeading = "Sources",
  hideBibliography = false,
  extraCitedIds = [],
  highlightNumbers = false,
  excludeKinds = [],
  groupBibliographyByKind = false,
}: CitedProseProps) {
  const safeCitations = Array.isArray(citations) ? citations : [];
  const byId = new Map<number, Citation>();
  for (const c of safeCitations) {
    if (c && typeof c.id === "number") byId.set(c.id, c);
  }
  // Phase O4b — match against BOTH the raw kind enum AND the
  // display-name (kindLabel). The enum side covers {"scenario_base",
  // "scenario_bull", "scenario_bear"} → "Internal scenario"; the label
  // side lets callers pass the human-readable name and have it match
  // any current/future enum that maps to it.
  const excludeSet = new Set(
    (excludeKinds || []).map((k) => String(k || "").toLowerCase()),
  );
  const isExcluded = (c: Citation): boolean => {
    const rawKind = String(c.kind || "").toLowerCase();
    if (excludeSet.has(rawKind)) return true;
    const labelLower = kindLabel(c.kind).toLowerCase();
    if (excludeSet.has(labelLower)) return true;
    // Also support prefix-style matching for the common scenario_* family.
    for (const ex of excludeSet) {
      if (ex.endsWith("_") && rawKind.startsWith(ex)) return true;
    }
    return false;
  };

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
  const pushTextSlice = (slice: string) => {
    if (!slice) return;
    if (highlightNumbers) {
      nodes.push(
        <React.Fragment key={`t${key++}`}>
          {renderTextWithHighlights(slice, `t${key}`)}
        </React.Fragment>,
      );
    } else {
      nodes.push(<React.Fragment key={`t${key++}`}>{slice}</React.Fragment>);
    }
  };
  while ((match = MARKER_RE.exec(text)) !== null) {
    if (match.index > lastIdx) {
      pushTextSlice(text.slice(lastIdx, match.index));
    }
    const ids = parseMarker(match[1]);
    // 2026-05-15 — filter markers by BOTH `byId.has(id)` AND
    // `!isExcluded(c)` so markers and bibliography stay in sync.
    // Previously the marker filter only checked existence, but the
    // bibliography filter dropped citations by `excludeKinds` (e.g.
    // "internal scenario"). Result: clicking an excluded-kind marker
    // updated the URL hash but found no matching <li id="..."> in the
    // DOM — visible as "URL changes, nothing scrolls."
    const validIds = ids.filter((id) => {
      const c = byId.get(id);
      return c != null && !isExcluded(c);
    });
    if (validIds.length === 0) {
      // All ids invalid OR excluded — drop the marker entirely so the
      // prose reads as natural text. Better than a dead anchor.
      lastIdx = match.index + match[0].length;
      continue;
    }
    for (const id of validIds) citedIds.add(id);
    nodes.push(<CiteMarker key={`c${key++}`} ids={validIds} symbol={symbol} citations={byId} />);
    lastIdx = match.index + match[0].length;
  }
  if (lastIdx < text.length) {
    pushTextSlice(text.slice(lastIdx));
  }

  // Phase O — union the locally-cited ids with any extra ids passed in
  // (e.g. why_now-cited ids, so the consolidated bibliography includes
  // them). Then exclude `excludeKinds` (e.g. internal_scenario echoes).
  const includedIds = new Set<number>(citedIds);
  for (const id of extraCitedIds) {
    if (typeof id === "number" && id > 0) includedIds.add(id);
  }
  const bibliography = safeCitations
    .filter((c) => includedIds.has(c.id))
    .filter((c) => !isExcluded(c))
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
      {!hideBibliography && bibliography.length > 0 && (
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
            {bibliographyHeading} · {bibliography.length} evidence
            {bibliography.length === 1 ? " piece" : " pieces"}
          </div>
          {groupBibliographyByKind ? (
            <BibliographyGrouped citations={bibliography} symbol={symbol} />
          ) : (
            <BibliographyFlat citations={bibliography} symbol={symbol} />
          )}
        </div>
      )}
    </div>
  );
}

function BibliographyFlat({
  citations,
  symbol,
}: {
  citations: Citation[];
  symbol: string;
}) {
  return (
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
      {citations.map((c) => (
        <BibliographyEntry key={c.id} c={c} symbol={symbol} />
      ))}
    </ol>
  );
}

function BibliographyGrouped({
  citations,
  symbol,
}: {
  citations: Citation[];
  symbol: string;
}) {
  // Group by kindLabel; preserve original id order within each group.
  const groups = new Map<string, Citation[]>();
  for (const c of citations) {
    const k = kindLabel(c.kind) || "Other";
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k)!.push(c);
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {[...groups.entries()].map(([kind, items]) => (
        <div key={kind} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <div
            style={{
              fontSize: "0.56rem",
              textTransform: "uppercase",
              letterSpacing: "0.08em",
              color: "var(--muted)",
              fontWeight: 700,
              opacity: 0.8,
            }}
          >
            {kind}
          </div>
          <ol
            style={{
              margin: 0,
              paddingLeft: 20,
              display: "flex",
              flexDirection: "column",
              gap: 4,
              fontSize: "0.74rem",
              color: "var(--muted)",
              lineHeight: 1.5,
            }}
          >
            {items.map((c) => (
              <BibliographyEntry key={c.id} c={c} symbol={symbol} hideKindPill />
            ))}
          </ol>
        </div>
      ))}
    </div>
  );
}

function BibliographyEntry({
  c,
  symbol,
  hideKindPill,
}: {
  c: Citation;
  symbol: string;
  hideKindPill?: boolean;
}) {
  return (
    <li
      id={anchorId(symbol, c.id)}
      // Phase 7.32 — tabIndex lets the superscript click handler
      // focus the bibliography entry for keyboard / screen-reader
      // users. `preventScroll:true` is set at focus-time so the
      // focus call doesn't fight smooth-scroll. Outline removed
      // because the card's own border is the visual affordance.
      tabIndex={-1}
      style={{ display: "flex", flexDirection: "column", gap: 3, outline: "none" }}
    >
      {isRichCitation(c) ? (
        // Evidence Ledger v2 — render the full source card (excerpt /
        // datapoint + as-of + deep link) instead of the bare one-liner.
        <SourceCard item={toEvidenceItem(c)} compact />
      ) : (
      <>
      <span style={{ color: "var(--text)" }}>
        {c.label || c.source_line || "Source"}
      </span>
      {c.source_line && c.source_line !== c.label && (
        <span style={{ fontSize: "0.68rem", color: "var(--muted)" }}>
          {c.source_line}
        </span>
      )}
      {!hideKindPill && (c.source_url || c.kind) && (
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
      {hideKindPill && c.source_url && (
        <span>
          <CitationPill
            label="Source"
            tooltip={c.source_line || c.label || undefined}
            url={c.source_url}
            compact
          />
        </span>
      )}
      </>
      )}
    </li>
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
  // Point-of-claim hover card (best practice) — preview the source(s)
  // backing this marker without leaving the sentence. Click still scrolls
  // to the bibliography as a fallback.
  const [open, setOpen] = React.useState(false);
  const closeTimer = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  React.useEffect(() => () => { if (closeTimer.current) clearTimeout(closeTimer.current); }, []);
  const cited = ids.map((id) => citations.get(id)).filter((c): c is Citation => !!c);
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

  const cancelClose = () => { if (closeTimer.current) { clearTimeout(closeTimer.current); closeTimer.current = null; } };
  return (
    <sup
      style={{ margin: "0 1px", fontSize: "0.7em", fontWeight: 600, position: "relative" }}
      onMouseEnter={() => { cancelClose(); setOpen(true); }}
      onMouseLeave={() => { cancelClose(); closeTimer.current = setTimeout(() => setOpen(false), 140); }}
    >
      {ids.map((id, i) => {
        const c = citations.get(id);
        const label = c?.label || c?.source_line || c?.source_name || kindLabel(c?.kind);
        return (
          <React.Fragment key={id}>
            {i > 0 && <span style={{ color: "var(--muted)" }}>,</span>}
            <a
              href={`#${anchorId(symbol, id)}`}
              onClick={(e) => onCiteClick(e, id)}
              title={label || undefined}
              style={{
                color: "var(--accent, #4ea1d3)",
                textDecoration: "none",
                padding: "0 2px",
              }}
            >
              {id}
            </a>
          </React.Fragment>
        );
      })}
      {open && cited.length > 0 && (
        <span
          role="tooltip"
          style={{
            position: "absolute",
            top: "calc(100% + 4px)",
            left: 0,
            zIndex: 100,
            width: "max-content",
            maxWidth: 300,
            padding: "8px 10px",
            background: "var(--card2, #1a1c20)",
            border: "1px solid var(--border)",
            borderRadius: 6,
            boxShadow: "0 8px 24px rgba(0,0,0,0.5)",
            fontSize: "0.74rem",
            fontWeight: 400,
            lineHeight: 1.45,
            color: "var(--text)",
            textAlign: "left",
            whiteSpace: "normal",
          }}
        >
          {cited.map((c, k) => (
            <div key={c.id} style={{ marginTop: k > 0 ? 8 : 0 }}>
              <div style={{ fontWeight: 600 }}>
                {c.source_name || kindLabel(c.kind)}
                {c.as_of && (
                  <span style={{ fontWeight: 400, color: "var(--muted)" }}> · as of {c.as_of}</span>
                )}
              </div>
              {/* Evidence Ledger v2 — preview the verbatim excerpt or the
                  concrete datapoint right at the point of claim. */}
              {c.excerpt ? (
                <div style={{ color: "var(--text)", fontStyle: "italic", marginTop: 2 }}>
                  “{c.excerpt.length > 220 ? c.excerpt.slice(0, 219) + "…" : c.excerpt}”
                </div>
              ) : c.datapoint ? (
                <div style={{ color: "var(--muted)", marginTop: 2 }}>
                  <strong style={{ color: "var(--text)" }}>
                    {c.datapoint.unit === "$" ? "$" : ""}
                    {typeof c.datapoint.value === "number"
                      ? c.datapoint.value.toLocaleString()
                      : c.datapoint.value}
                    {c.datapoint.unit && c.datapoint.unit !== "$" ? c.datapoint.unit : ""}
                  </strong>{" "}
                  {c.datapoint.label}
                </div>
              ) : (
                (c.label || c.source_line) && (
                  <div style={{ color: "var(--muted)" }}>{c.label || c.source_line}</div>
                )
              )}
              {c.source_url && (
                <div style={{ color: "var(--accent-text, #1A8FD4)", marginTop: 2 }}>Open source →</div>
              )}
            </div>
          ))}
        </span>
      )}
    </sup>
  );
}
