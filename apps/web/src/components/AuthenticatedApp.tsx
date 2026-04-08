"use client";

import "@/app/app.css";
import { Suspense, useEffect } from "react";
import { AuthProvider, useAuth } from "@/providers/AuthProvider";
import { ChatProvider } from "@/providers/ChatProvider";
import { PostHogProvider } from "@/providers/PostHogProvider";
import { AppLayout } from "@/components/layout/AppLayout";

function LoadingOverlay() {
  return (
    <div style={{
      position: "fixed",
      inset: 0,
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      background: "var(--bg)",
      color: "var(--muted)",
      fontSize: "0.95rem",
      zIndex: 9999,
    }}>
      Loading...
    </div>
  );
}

function AuthGate() {
  const { ready, email, isDemoSession } = useAuth();

  // Not ready yet — show nothing (landing page is visible underneath via SSR)
  if (!ready) return null;

  // Not authenticated — hide overlay, landing page stays visible
  if (!email && !isDemoSession) return null;

  // Lock body scroll so the landing page underneath can't be scrolled
  useEffect(() => {
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = ""; };
  }, []);

  // Authenticated — show the app (covers the landing page)
  return (
    <div style={{ position: "fixed", inset: 0, zIndex: 9999, background: "var(--bg)" }}>
      <ChatProvider>
        <AppLayout />
      </ChatProvider>
    </div>
  );
}

export function AuthenticatedApp() {
  return (
    <PostHogProvider>
      <Suspense fallback={<LoadingOverlay />}>
        <AuthProvider skipRedirect>
          <AuthGate />
        </AuthProvider>
      </Suspense>
    </PostHogProvider>
  );
}
