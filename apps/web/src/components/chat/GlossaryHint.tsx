"use client";

/**
 * GlossaryHint — proactive glossary auto-linking for chat prose (2026-06-02).
 *
 * Makes the 130-term glossary proactive: the FIRST occurrence of a known term
 * in a COMPLETED assistant message gets a subtle dotted underline; hover/tap
 * shows the plain-English definition (native title tooltip, mirroring
 * JargonTerm). `wrapGlossaryTerms` is applied ONLY to plain-text slices inside
 * ChatMessage's renderInlineFormatting (never inside links/code/streaming
 * text), with a shared per-message `seen` set for first-occurrence dedupe.
 */

import React from "react";
import { getGlossaryEntry, getChatGlossaryMatcher, type GlossaryTerm } from "@/lib/glossary";

export function GlossaryHint({ termKey, text }: { termKey: GlossaryTerm; text: string }) {
  const entry = getGlossaryEntry(termKey);
  if (!entry) return <>{text}</>;
  const tip = [entry.label, entry.definition, entry.why_it_matters]
    .filter(Boolean)
    .join(" — ");
  return (
    <span className="chatGlossaryTerm" title={tip}>
      {text}
    </span>
  );
}

/**
 * Wrap the first unseen occurrence of each known glossary term in `text` with a
 * GlossaryHint. `ctx.seen` is shared across all slices of one message so each
 * term links at most once. No-op when disabled (streaming) or empty.
 */
export function wrapGlossaryTerms(
  text: string,
  ctx: { seen: Set<string>; enabled: boolean },
): React.ReactNode[] {
  if (!text || !ctx.enabled) return [text];
  const { regex, map } = getChatGlossaryMatcher();
  const out: React.ReactNode[] = [];
  let last = 0;
  regex.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = regex.exec(text)) !== null) {
    const display = m[1];
    const key = map.get(display);
    if (!key || ctx.seen.has(key)) continue; // first-occurrence per message per term
    ctx.seen.add(key);
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(<GlossaryHint key={`g-${m.index}`} termKey={key} text={display} />);
    last = m.index + display.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out.length ? out : [text];
}
