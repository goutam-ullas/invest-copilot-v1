const SITE_URL = "https://www.dawo.ai";

const POSTS = [
  {
    slug: "hims-hers-regulatory-bet",
    title: "Hims & Hers at $34: A Regulatory Bet Disguised as a Growth Story",
    description:
      "Wall Street price targets on Hims & Hers run from $12.50 to $60 — a five-fold spread that makes the consensus mean meaningless. Why the regulatory risk and the growth story are the same story.",
    date: "2026-06-29T00:00:00Z",
    author: "Project Owner Mahapatra",
  },
  {
    slug: "nvidia-valuation-decomposition",
    title: "Nvidia at $5 Trillion: A Valuation Decomposition",
    description:
      "A reverse-DCF and scenario-weighted look at Nvidia at $208, where consensus is right, where it's understating the tails, and what would change the view.",
    date: "2026-06-15T00:00:00Z",
    author: "Project Owner Mahapatra",
  },
];

export function GET() {
  const items = POSTS.map(
    (p) => `    <item>
      <title>${escXml(p.title)}</title>
      <link>${SITE_URL}/blog/${p.slug}</link>
      <guid isPermaLink="true">${SITE_URL}/blog/${p.slug}</guid>
      <description>${escXml(p.description)}</description>
      <pubDate>${new Date(p.date).toUTCString()}</pubDate>
      <author>contact@example.com (${p.author})</author>
    </item>`
  ).join("\n");

  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>Dawo Blog</title>
    <link>${SITE_URL}/blog</link>
    <description>Valuation decompositions, research methodology, and market analysis from Dawo.</description>
    <language>en</language>
    <atom:link href="${SITE_URL}/blog/rss.xml" rel="self" type="application/rss+xml" />
${items}
  </channel>
</rss>`;

  return new Response(xml, {
    headers: {
      "Content-Type": "application/rss+xml; charset=utf-8",
      "Cache-Control": "public, max-age=3600, s-maxage=3600",
    },
  });
}

function escXml(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
