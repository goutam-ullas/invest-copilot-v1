import React from "react";

// ── Inline parser ──────────────────────────────────────────────────────────
// Replaces the old parseBold(). Detects bold, colored percentages, verdict
// badges, and dollar amounts in a single regex pass.

// Order matters: a markdown citation link [label](url) must be tried before the
// bare citation-tag bracket so [Source · date](url) becomes a clickable pill,
// not a plain pill + leftover "(url)". A citation tag is a bracket that either
// starts with a known provenance keyword (Dawo Research / 10-K|Q / 8-K / SEC /
// Source / Earlier — "LA verdict" kept for messages saved before the rename) or
// contains the "·" separator the advisor uses in its tags.
const INLINE_RE =
  /(\*\*.*?\*\*)|\[([^\]\n]+?)\]\((https?:\/\/[^\s)]+?)\)|(\[(?:(?:Dawo Research|LA verdict|10-[KQ]|8-K|SEC|Source|Earlier)[^\]\n]*|[^\]\n]*·[^\]\n]*)\])|([+-]\d[\d,.]*%)|\b((?:STRONG )?(?:BUY|SELL|HOLD|TRIM|ADD))\b(?![a-z])|(\$[\d,]+(?:\.\d{1,2})?)/g;

function verdictClass(v: string): string {
  const lower = v.toLowerCase().replace(/\s+/g, "");
  if (lower === "strongbuy") return "chatVerdict chatVerdict--strongbuy";
  if (lower === "buy") return "chatVerdict chatVerdict--buy";
  if (lower === "strongsell") return "chatVerdict chatVerdict--strongsell";
  if (lower === "sell") return "chatVerdict chatVerdict--sell";
  if (lower === "hold") return "chatVerdict chatVerdict--hold";
  if (lower === "trim") return "chatVerdict chatVerdict--trim";
  if (lower === "add") return "chatVerdict chatVerdict--add";
  return "chatVerdict";
}

export function parseInline(text: string): React.ReactNode {
  const parts: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  INLINE_RE.lastIndex = 0;

  while ((match = INLINE_RE.exec(text)) !== null) {
    // Push any text before the match
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }

    const [full, bold, linkLabel, linkUrl, citeTag, pct, verdict, dollar] = match;
    const key = match.index;

    if (bold) {
      parts.push(<strong key={key}>{bold.slice(2, -2)}</strong>);
    } else if (linkUrl) {
      // Markdown citation link, e.g. [Source · 2026-06-13](https://…) — clickable pill.
      parts.push(
        <a
          key={key}
          className="chatCiteLink"
          href={linkUrl}
          target="_blank"
          rel="noopener noreferrer"
        >
          {linkLabel}
        </a>
      );
    } else if (citeTag) {
      // Bare provenance tag, e.g. [Dawo Research · 2026-06-13] — styled pill (brackets stripped).
      parts.push(
        <span key={key} className="chatCite">
          {citeTag.slice(1, -1)}
        </span>
      );
    } else if (pct) {
      const isUp = pct.startsWith("+");
      parts.push(
        <span key={key} className={isUp ? "chatPctUp" : "chatPctDown"}>
          {pct}
        </span>
      );
    } else if (verdict) {
      parts.push(
        <span key={key} className={verdictClass(verdict)}>
          {verdict}
        </span>
      );
    } else if (dollar) {
      parts.push(
        <span key={key} className="chatDollar">
          {dollar}
        </span>
      );
    }

    lastIndex = match.index + full.length;
  }

  // Push remaining text
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }

  return parts.length === 1 && typeof parts[0] === "string" ? parts[0] : parts;
}

// ── Numbered list regex ────────────────────────────────────────────────────
const NUMBERED_RE = /^(\d+)\.\s+(.*)$/;

// ── Line-level parser ──────────────────────────────────────────────────────
// Splits streamed text by newlines and maps each line to a React element.

export function parseMessageContent(
  text: string,
  _isStreaming: boolean
): React.ReactNode[] {
  const lines = text.split("\n");
  const elements: React.ReactNode[] = [];

  for (let i = 0; i < lines.length; i++) {
    const trimmed = lines[i].trim();

    // Skip empty lines
    if (!trimmed) continue;

    // Section divider
    if (trimmed === "---" || trimmed === "***" || trimmed === "___") {
      elements.push(<hr key={i} className="chatDivider" />);
      continue;
    }

    // Headings
    if (trimmed.startsWith("### ")) {
      elements.push(
        <p key={i} className="chatHeading3">
          {parseInline(trimmed.slice(4))}
        </p>
      );
      continue;
    }
    if (trimmed.startsWith("## ")) {
      elements.push(
        <p key={i} className="chatHeading2">
          {parseInline(trimmed.slice(3))}
        </p>
      );
      continue;
    }

    // Bullets
    if (
      trimmed.startsWith("- ") ||
      trimmed.startsWith("• ") ||
      trimmed.startsWith("* ")
    ) {
      elements.push(
        <p key={i} className="chatBullet">
          {parseInline(trimmed.slice(2))}
        </p>
      );
      continue;
    }

    // Numbered lists
    const numMatch = trimmed.match(NUMBERED_RE);
    if (numMatch) {
      elements.push(
        <p key={i} className="chatNumberedItem" data-num={numMatch[1]}>
          {parseInline(numMatch[2])}
        </p>
      );
      continue;
    }

    // Regular paragraph
    elements.push(<p key={i}>{parseInline(trimmed)}</p>);
  }

  return elements;
}
