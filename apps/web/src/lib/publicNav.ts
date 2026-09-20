export type PublicNavPage = "home" | "methodology" | "ledger" | "trust" | "blog";

export type PublicNavLink = {
  href: string;
  label: string;
  page?: PublicNavPage;
};

export const PUBLIC_NAV_LINKS: PublicNavLink[] = [
  { href: "/methodology", label: "Methodology", page: "methodology" },
  { href: "/ledger", label: "Ledger", page: "ledger" },
  { href: "/trust", label: "Data & access", page: "trust" },
  { href: "/blog", label: "Blog", page: "blog" },
];

export const PUBLIC_SECONDARY_LINKS: PublicNavLink[] = [
  { href: "/login", label: "Sign in" },
  { href: "/contact", label: "Get in touch" },
];

export const PUBLIC_PRIMARY_CTA: PublicNavLink = {
  href: "/demo",
  label: "See it live",
};

export const PUBLIC_FOOTER_LINKS: PublicNavLink[] = [
  { href: "/demo", label: "Demo" },
  { href: "/read", label: "Reads" },
  { href: "/ledger", label: "Ledger", page: "ledger" },
  { href: "/trust", label: "Data & access", page: "trust" },
  { href: "/methodology", label: "Methodology", page: "methodology" },
  { href: "/blog", label: "Blog", page: "blog" },
  { href: "/glossary", label: "Glossary" },
  { href: "/contact", label: "Contact" },
  { href: "/terms", label: "Terms" },
  { href: "/privacy", label: "Privacy" },
];
