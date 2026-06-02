/**
 * sanitize — strip raw HTML from text that must render as plain text.
 *
 * News/RSS-derived fields (Google News descriptions, GlobeNewswire press-release
 * bodies) arrive with raw markup — `<a href="…">…</a>`, `<p>`, `&nbsp;` — stored
 * un-stripped in news_articles_raw.{headline,body_excerpt}. When such a value
 * lands in a UI label (evidence source name, excerpt, event title) React escapes
 * it, so the user sees literal `<a href="…long-url…">Text` that overflows the
 * card. Run these fields through stripHtml() before rendering.
 */

/** Strip HTML tags + decode the common entities, collapse whitespace. */
export function stripHtml(s: string | null | undefined): string {
  if (s == null) return "";
  let out = String(s).replace(/<[^>]*>/g, " "); // drop all complete tags
  // An UNTERMINATED tag running to end-of-string — a Google News
  // `…<a href="https://…` description truncated before its closing `>`. The
  // rule above can't match it (no `>`). Require a tag-like first char so a
  // stray comparison "<" ("rev < cost", "P<0.05") is left untouched.
  out = out.replace(/<[a-zA-Z/!][^>]*$/, " ");
  out = out
    .replace(/&nbsp;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&quot;/gi, '"')
    .replace(/&(?:#0*39|apos);/gi, "'")
    .replace(/&#\d+;/g, ""); // drop any remaining numeric entities
  return out.replace(/\s+/g, " ").trim();
}

/** True when a string contains anything that looks like HTML markup. */
export function looksLikeHtml(s: string | null | undefined): boolean {
  return !!s && /<[a-z!/][^>]*>|&(?:[a-z]+|#\d+);/i.test(String(s));
}
