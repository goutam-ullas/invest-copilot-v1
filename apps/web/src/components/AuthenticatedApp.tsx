"use client";

import "@/app/app.css";
import { Suspense, useEffect } from "react";
import { AuthProvider, useAuth } from "@/providers/AuthProvider";
import { ChatProvider } from "@/providers/ChatProvider";
import { PlanProvider } from "@/components/chat/PlanContext";
import { PanelCommandProvider } from "@/providers/PanelCommandProvider";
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
  const { ready, email, isDemoSession } = useAuth();

  // 2026-05-17 — onboarding-gate redirect retired. New users land
  // directly on AppLayout / PortfolioScreen with the WelcomeCard
  // covering the orientation. `onboarding_done` is no longer a gate.
  const isAuthenticated = ready && (!!email || isDemoSession);
  const showApp = isAuthenticated;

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
        <PanelCommandProvider>
          <ChatProvider>
            <AuthExpiredBanner />
            <AppLayout />
          </ChatProvider>
        </PanelCommandProvider>
      </PlanProvider>
    </div>
  );
}

export function AuthenticatedApp() {
  // PostHog now initializes at the root layout (covers anonymous landing
  // traffic too), so it's no longer wrapped here.
  return (
    <Suspense fallback={<LoadingOverlay />}>
      <AuthProvider skipRedirect>
        <AuthGate />
      </AuthProvider>
    </Suspense>
  );
}
