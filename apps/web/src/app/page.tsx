"use client";

import { Suspense } from "react";
import { AuthProvider, useAuth } from "@/providers/AuthProvider";
import { ChatProvider } from "@/providers/ChatProvider";
import { AppShell } from "@/components/layout/AppShell";

function LoadingScreen() {
  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      height: "100vh",
      background: "var(--bg)",
      color: "var(--muted)",
      fontSize: "0.95rem",
    }}>
      Loading...
    </div>
  );
}

function AuthGate() {
  const { ready, email } = useAuth();

  if (!ready) return <LoadingScreen />;
  if (!email) return null; // AuthProvider redirects to /login

  return (
    <ChatProvider>
      <AppShell />
    </ChatProvider>
  );
}

export default function Home() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <AuthProvider>
        <AuthGate />
      </AuthProvider>
    </Suspense>
  );
}
