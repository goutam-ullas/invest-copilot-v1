/**
 * The one public-site nav.
 *
 * Methodology and Blog each carried their own copy of this markup, and both
 * had drifted: they still linked "How it works" to `/#how`, a section that no
 * longer exists, and neither offered Get in touch or See it live. Three
 * hand-maintained copies of a nav is three chances to be wrong about what the
 * site contains, and it was wrong on two of them.
 *
 * `current` dims the link for the page you are already on.
 */

import { MobileMenuToggle } from "./LandingInteractive";
import { PUBLIC_NAV_LINKS, PUBLIC_PRIMARY_CTA, PUBLIC_SECONDARY_LINKS, type PublicNavPage } from "@/lib/publicNav";

export type NavPage = PublicNavPage;

const SIGN_IN_LINK = PUBLIC_SECONDARY_LINKS[0]!;
const CONTACT_LINK = PUBLIC_SECONDARY_LINKS[1]!;
const LINKS = [
  ...PUBLIC_NAV_LINKS.map((link) => ({ ...link, cls: "landingNavLink" })),
  { ...SIGN_IN_LINK, cls: "landingNavLink" },
  { ...CONTACT_LINK, cls: "landingNavGhost" },
  { ...PUBLIC_PRIMARY_CTA, cls: "landingNavCta" },
];

export function LandingNav({ current }: { current?: NavPage }) {
  return (
    <nav className="landingNav">
      <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
        <a href="/" className="landingBrand">
          Dawo
        </a>
        <span
          style={{
            fontSize: "0.6rem", fontWeight: 700, letterSpacing: "0.08em",
            textTransform: "uppercase", color: "var(--accent-text, #1A8FD4)",
            border: "1px solid var(--accent-border, rgba(26,143,212,0.4))", borderRadius: 4,
            padding: "1px 5px", lineHeight: 1.4,
          }}
          title="Dawo is in beta — features and coverage are still evolving."
        >
          Beta
        </span>
      </span>
      <div className="landingNavLinks">
        {LINKS.map((l) => (
          <a
            key={l.href}
            href={l.href}
            className={l.cls}
            aria-current={l.page && l.page === current ? "page" : undefined}
            style={l.page && l.page === current ? { color: "var(--text)" } : undefined}
          >
            {l.label}
          </a>
        ))}
      </div>
      <MobileMenuToggle />
    </nav>
  );
}
