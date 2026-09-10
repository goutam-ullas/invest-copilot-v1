/** The hash route for a ticker from a path segment: upper-cased, limited to
 *  the characters a symbol can carry, so an arbitrary path cannot be smuggled
 *  into the hash. Lives outside the page file because a Next.js page may only
 *  export its page, metadata and config. */
export function symbolHash(raw: string): string {
  const t = decodeURIComponent(raw || "").toUpperCase().replace(/[^A-Z0-9.\-]/g, "").replace(/^[.\-]+|[.\-]+$/g, "").slice(0, 12);
  return t ? `/#symbol/${t}` : "/";
}
