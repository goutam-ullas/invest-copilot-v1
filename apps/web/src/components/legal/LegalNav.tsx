"use client";

import { useEffect, useState } from "react";
import { supabase } from "@/lib/supabase";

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
    // Also check for demo token
    if (typeof window !== "undefined" && localStorage.getItem("dawo_demo_token")) {
      setAuthed(true);
    }
  }, []);

  return (
    <nav className="legalNav">
      <a href="/" className="legalNavBrand">Dawo</a>
      <div className="legalNavLinks">
        {authed ? (
          <>
            <a href="/" className="legalNavLink">Portfolio</a>
            <a href="/benchmarks" className="legalNavLink">Benchmarks</a>
            <a href="/" className="legalNavCta">Go to app</a>
          </>
        ) : (
          <>
            <a href="/#sample" className="legalNavLink">Sample</a>
            <a href="/#pricing" className="legalNavLink">Pricing</a>
            <a href="/login" className="legalNavLink">Sign in</a>
            <a href="/login" className="legalNavCta">Get started</a>
          </>
        )}
      </div>
    </nav>
  );
}
