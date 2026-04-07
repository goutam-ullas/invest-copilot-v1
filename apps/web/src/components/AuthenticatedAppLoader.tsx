"use client";

import dynamic from "next/dynamic";

// Lazy-load the entire authenticated app (Supabase, PostHog, Recharts, all screens)
// so the ~500KB bundle only downloads AFTER the landing page is visible.
const AuthenticatedApp = dynamic(
  () => import("@/components/AuthenticatedApp").then((m) => ({ default: m.AuthenticatedApp })),
  { ssr: false },
);

export default function AuthenticatedAppLoader() {
  return <AuthenticatedApp />;
}
