"use client";

import "@/app/app.css";
import { Suspense, useEffect } from "react";
import { useRouter } from "next/navigation";
import { AuthProvider, useAuth } from "@/providers/AuthProvider";
import { ChatProvider } from "@/providers/ChatProvider";
import { PlanProvider } from "@/components/chat/PlanContext";
import { PostHogProvider } from "@/providers/PostHogProvider";
import { AppLayout } from "@/components/layout/AppLayout";
import { AuthExpiredBanner } from "@/components/AuthExpiredBanner";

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
  const router = useRouter();
  const { ready, email, isDemoSession, onboardingDone } = useAuth();

  const isAuthenticated = ready && (!!email || isDemoSession);
  const showApp = isAuthenticated && (isDemoSession || onboardingDone === true);

  // Redirect first-time users to full-page onboarding wizard
  useEffect(() => {
    if (isAuthenticated && !isDemoSession && onboardingDone === false) {
      router.replace("/onboarding");
    }
  }, [isAuthenticated, isDemoSession, onboardingDone, router]);

  // Lock body scroll when app is visible so landing page underneath can't be scrolled
  useEffect(() => {
    if (!showApp) return;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = ""; };
  }, [showApp]);

  if (!showApp) return null;

  // Authenticated + onboarding complete — show the app (covers the landing page)
  return (
    <div style={{ position: "fixed", inset: 0, zIndex: 9999, background: "var(--bg)" }}>
      <PlanProvider>
        <ChatProvider>
          <AuthExpiredBanner />
          <AppLayout />
        </ChatProvider>
      </PlanProvider>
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
