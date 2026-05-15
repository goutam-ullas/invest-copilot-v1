"use client";

/**
 * <RichText> — universal narrative-string renderer.
 *
 * 2026-05-15 — built to fix the long-standing bug that LLM-emitted
 * narrative text (thesis prose, primary_risk, caveat descriptions,
 * opportunity mechanisms, etc.) was rendered as raw `{string}` JSX —
 * dropping markdown links, leaving citation markers as literal text,
 * and showing bare URLs as un-clickable strings.
 *
 * Handles, in a single pass:
 *   1. Markdown links: `[label](https://example.com)`
 *      → <a href={url} target="_blank">label ↗</a>
 *   2. Bare URLs:      `Check https://sec.gov/edgar/...`
 *      → auto-linkified, trailing sentence punctuation kept outside
 *        the anchor so "see https://x.com/y." doesn't link the dot.
 *   3. Citation markers: `[^1]`, `[^1, ^2]`
 *      → superscript chips. If a `citations` lookup is provided, each
 *        chip becomes a clickable <a> pointing at the citation's URL
 *        (or scrolls to its anchor in a bibliography). Otherwise the
 *        chip renders as a styled superscript without a click target.
 *
 * Intentionally simpler than a full markdown engine — it does NOT
 * handle **bold**, `code`, tables, lists, etc. Those live in
 * ChatMessage's `renderInlineFormatting`. The contract here is "make
 * the citations and links work everywhere we render narrative text."
 */

import React from "react";

// [label](url) — capture label, url, optional title. Greedy-but-bounded.
const MARKDOWN_LINK_RE =
  /\[([^\]\n]+?)\]\((https?:\/\/[^\s)]+?)(?:\s+"([^"\n]*)")?\)/g;

// Bare http(s) URL. We re-check inside the loop to skip any URL that
// happens to sit immediately inside a markdown-link `(...)` — handled
// by tokenizing markdown links first.
const BARE_URL_RE = /https?:\/\/[^\s<>"'`)\]]+/g;

// [^N] or [^1, ^2, ^3]
const CITATION_RE = /\[\^(\d+(?:\s*,\s*\^?\d+)*)\]/g;

/** Strip trailing sentence punctuation off a URL so "see https://x.com." doesn't
 *  swallow the period into the link. Returns the cleaned URL plus the trailing
 *  characters that should render as plain text after the anchor. */
function splitTrailingPunctuation(url: string): { url: string; trail: string } {
  // Conservative: only strip ASCII punctuation that's basically never URL-final.
  // (Many CMSes do put `/` at end of URLs, so we don't strip it.)
  const m = url.match(/[.,;:!?)\]]+$/);
  if (!m) return { url, trail: "" };
  return { url: url.slice(0, -m[0].length), trail: m[0] };
}

type Token =
  | { kind: "text"; value: string }
  | { kind: "mdlink"; label: string; url: string; title?: string }
  | { kind: "url"; url: string; trail: string }
  | { kind: "cite"; refs: number[] };

/** Single-pass tokenizer. Order of precedence at any character position:
 *    1. Markdown link `[..](..)`
 *    2. Citation marker `[^N]`
 *    3. Bare URL
 *  Anything outside these is emitted as a `text` token. */
function tokenize(input: string): Token[] {
  // Collect all matches first, sorted by start index, with priorities.
  type M = { start: number; end: number; tok: Token; prio: number };
  const matches: M[] = [];

  for (const m of input.matchAll(MARKDOWN_LINK_RE)) {
    if (m.index == null) continue;
    matches.push({
      start: m.index,
      end: m.index + m[0].length,
      tok: { kind: "mdlink", label: m[1], url: m[2], title: m[3] },
      prio: 0,
    });
  }
  for (const m of input.matchAll(CITATION_RE)) {
    if (m.index == null) continue;
    const refs = m[1]
      .split(",")
      .map((s) => s.trim().replace(/^\^/, ""))
      .map((s) => Number.parseInt(s, 10))
      .filter((n) => Number.isInteger(n) && n > 0);
    if (!refs.length) continue;
    matches.push({
      start: m.index,
      end: m.index + m[0].length,
      tok: { kind: "cite", refs },
      prio: 1,
    });
  }
  for (const m of input.matchAll(BARE_URL_RE)) {
    if (m.index == null) continue;
    const { url, trail } = splitTrailingPunctuation(m[0]);
    if (!url) continue;
    matches.push({
      start: m.index,
      end: m.index + m[0].length,
      tok: { kind: "url", url, trail },
      prio: 2,
    });
  }

  // Sort by start; on tie, the higher-precedence (lower prio) wins.
  matches.sort((a, b) => (a.start - b.start) || (a.prio - b.prio));

  // Walk the input, dropping any match whose start lies inside a
  // previously-accepted match.
  const tokens: Token[] = [];
  let cursor = 0;
  for (const m of matches) {
    if (m.start < cursor) continue; // overlaps an accepted match
    if (m.start > cursor) {
      tokens.push({ kind: "text", value: input.slice(cursor, m.start) });
    }
    tokens.push(m.tok);
    cursor = m.end;
  }
  if (cursor < input.length) {
    tokens.push({ kind: "text", value: input.slice(cursor) });
  }
  return tokens;
}

const linkStyle: React.CSSProperties = {
  color: "var(--accent, #1A8FD4)",
  textDecoration: "underline",
  textDecorationColor: "rgba(26,143,212,0.4)",
  textUnderlineOffset: 2,
};

const citeStyle: React.CSSProperties = {
  fontSize: "0.7em",
  verticalAlign: "super",
  lineHeight: 0,
  color: "var(--accent, #1A8FD4)",
  textDecoration: "none",
  marginLeft: 1,
  cursor: "pointer",
  fontWeight: 600,
};

export type CitationLookup = Record<number, { url?: string; label?: string; anchorId?: string }>;

export type RichTextProps = {
  /** Source text to render — can be undefined / empty (renders null then). */
  text: string | null | undefined;
  /** Optional citation lookup. When provided, `[^N]` markers become
   *  clickable. Citations can resolve either to an external URL (opens
   *  in new tab) or an in-page anchor (`anchorId`, scrolls into view). */
  citations?: CitationLookup;
  /** Override the wrapper element. Defaults to <span> so RichText can
   *  drop into an existing `<p>` without nesting block elements. */
  as?: "span" | "div" | "p";
};

export function RichText({ text, citations, as }: RichTextProps) {
  if (typeof text !== "string" || !text) return null;
  const tokens = tokenize(text);
  const Wrap: "span" | "div" | "p" = as ?? "span";

  return (
    <Wrap>
      {tokens.map((t, i) => {
        if (t.kind === "text") return <React.Fragment key={i}>{t.value}</React.Fragment>;
        if (t.kind === "mdlink") {
          return (
            <a
              key={i}
              href={t.url}
              target="_blank"
              rel="noopener noreferrer"
              title={t.title}
              style={linkStyle}
            >
              {t.label}
              <span aria-hidden="true" style={{ marginLeft: 2, opacity: 0.7 }}>↗</span>
            </a>
          );
        }
        if (t.kind === "url") {
          return (
            <React.Fragment key={i}>
              <a
                href={t.url}
                target="_blank"
                rel="noopener noreferrer"
                style={linkStyle}
              >
                {t.url}
              </a>
              {t.trail}
            </React.Fragment>
          );
        }
        // citation
        return (
          <span key={i} style={{ display: "inline" }}>
            {t.refs.map((n, j) => {
              const c = citations?.[n];
              const sep = j > 0 ? "," : "";
              if (c?.url) {
                return (
                  <React.Fragment key={j}>
                    {sep}
                    <a
                      href={c.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      title={c.label}
                      style={citeStyle}
                    >
                      [{n}]
                    </a>
                  </React.Fragment>
                );
              }
              if (c?.anchorId) {
                return (
                  <React.Fragment key={j}>
                    {sep}
                    <a
                      href={`#${c.anchorId}`}
                      title={c.label}
                      style={citeStyle}
                    >
                      [{n}]
                    </a>
                  </React.Fragment>
                );
              }
              // No lookup — render as a non-clickable styled superscript.
              return (
                <React.Fragment key={j}>
                  {sep}
                  <sup style={{ color: "var(--muted)", fontSize: "0.7em" }}>[{n}]</sup>
                </React.Fragment>
              );
            })}
          </span>
        );
      })}
    </Wrap>
  );
}
