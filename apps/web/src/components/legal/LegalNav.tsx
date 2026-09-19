"use client";

import { useEffect, useState } from "react";
import { supabase } from "@/lib/supabase";
import { PUBLIC_NAV_LINKS, PUBLIC_PRIMARY_CTA } from "@/lib/publicNav";

/**
 * Auth-aware navigation for legal pages (terms, privacy).
 * Shows "Go to portfolio" when logged in, "Sign in / Get started" when not.
 */
export default function LegalNav() {
  const [authed, setAuthed] = useState(false);

  useEffect(() => {
    supabase.auth.getSession().then(({ data: { session } }) => {
      setAuthed(!!session?.access_token);
    });
    // Demo auth is tab-scoped: token + active flag. Token-only state can be
    // stale after exiting demo and must not flip public pages back to app CTAs.
    if (
      typeof window !== "undefined" &&
      sessionStorage.getItem("dawo_demo_active") &&
      localStorage.getItem("dawo_demo_token")
    ) {
      setAuthed(true);
    }
  }, []);

  return (
    <nav className="legalNav">
      <a href="/" className="legalNavBrand">Dawo</a>
      <div className="legalNavLinks">
        {PUBLIC_NAV_LINKS.map((link) => (
          <a key={link.href} href={link.href} className="legalNavLink">{link.label}</a>
        ))}
        {authed ? (
          <>
            <a href="/" className="legalNavLink">Portfolio</a>
            <a href="/" className="legalNavCta">Go to app</a>
          </>
        ) : (
          <>
            <a href="/login" className="legalNavLink">Sign in</a>
            <a href={PUBLIC_PRIMARY_CTA.href} className="legalNavCta">{PUBLIC_PRIMARY_CTA.label}</a>
          </>
        )}
      </div>
    </nav>
  );
}
