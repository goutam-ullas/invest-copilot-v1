"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";

// Lazy-load the entire authenticated app (Supabase, PostHog, Recharts, all screens)
// so the ~500KB bundle only downloads AFTER the landing page is visible.
const AuthenticatedApp = dynamic(
  () => import("@/components/AuthenticatedApp").then((m) => ({ default: m.AuthenticatedApp })),
  { ssr: false },
);

// Cheap auth probe — same heuristic the theme bootstrap uses: a Supabase
// "-auth-token" key in localStorage (or cookie). It only returns false when NO
// token exists anywhere (a definitively logged-out marketing visitor), so a
// logged-in user always loads the app; AuthGate still does the real validation.
// The win: logged-out visitors never download the app chunk at all.
function hasAuthSignal(): boolean {
  try {
    // OAuth callback in the URL — Supabase PKCE (`?code=`), implicit
    // (`#access_token=`), or a provider `error=`. On the return from Google
    // there is NO `-auth-token` yet (the code hasn't been exchanged), so
    // without this the app never mounts, the Supabase client never runs, the
    // code is never consumed, and the user lands back on the logged-out landing
    // page. Mounting the app lets AuthProvider's getSession() (→
    // detectSessionInUrl) exchange the code and establish the session.
    // (Google-sign-in fix, 2026-06-11.)
    const { search, hash } = window.location;
    if (/[?&](code|error|error_description)=/.test(search) ||
        /(access_token|error|error_description)=/.test(hash)) {
      return true;
    }
  } catch {}
  try {
    // Demo session (no Supabase token — see lib/client.ts dawo_demo_token).
    // It is active only for this tab. A token by itself may be stale after
    // exiting the demo; treating token-only state as authenticated remounts the
    // app overlay on "/" and makes "Exit demo" look like it returned to demo.
    if (sessionStorage.getItem("dawo_demo_active") && localStorage.getItem("dawo_demo_token")) return true;
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k && k.indexOf("-auth-token") !== -1) return true;
    }
  } catch {
    return true; // localStorage blocked → load the app (safe default)
  }
  return typeof document !== "undefined" && document.cookie.indexOf("-auth-token") !== -1;
}

export default function AuthenticatedAppLoader() {
  const [maybeAuthed, setMaybeAuthed] = useState(false);
  useEffect(() => {
    const landing = document.getElementById("dawo-public-landing-root");
    if (!landing) return;
    if (maybeAuthed) {
      landing.setAttribute("aria-hidden", "true");
      landing.setAttribute("inert", "");
    } else {
      landing.removeAttribute("aria-hidden");
      landing.removeAttribute("inert");
    }
  }, [maybeAuthed]);
  useEffect(() => {
    const refreshAuthSignal = () => setMaybeAuthed(hasAuthSignal());
    window.addEventListener("dawo-demo-ended", refreshAuthSignal);
    if (hasAuthSignal()) {
      setMaybeAuthed(true);
    } else if (process.env.NEXT_PUBLIC_DEV_AUTO_DEMO === "1") {
      // Dev convenience: auto-start a demo session so preview tools
      // land in the logged-in app without manual login.
      window.location.href = "/demo";
    }
    return () => window.removeEventListener("dawo-demo-ended", refreshAuthSignal);
  }, []);
  if (!maybeAuthed) return null;
  return <AuthenticatedApp />;
}
