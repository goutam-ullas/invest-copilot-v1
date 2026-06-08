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
    // Demo session (no Supabase token — see lib/client.ts dawo_demo_token).
    if (localStorage.getItem("dawo_demo_token")) return true;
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
    setMaybeAuthed(hasAuthSignal());
  }, []);
  if (!maybeAuthed) return null;
  return <AuthenticatedApp />;
}
