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

function LandingHero() {
  return (
    <div style={{
      display: "flex",
      flexDirection: "column",
      alignItems: "center",
      justifyContent: "center",
      minHeight: "100vh",
      background: "var(--bg)",
      padding: "40px 20px",
      textAlign: "center",
    }}>
      <a href="/" style={{ fontSize: "1.4rem", fontWeight: 800, color: "var(--text)", textDecoration: "none", letterSpacing: "-0.03em", marginBottom: 48 }}>
        Onyx
      </a>
      <h1 style={{ fontSize: "clamp(2rem, 5vw, 3.2rem)", fontWeight: 800, letterSpacing: "-0.03em", lineHeight: 1.15, margin: "0 0 16px", maxWidth: 700 }}>
        Upload your portfolio.<br />
        <span style={{ color: "var(--accent)" }}>See what needs attention.</span>
      </h1>
      <p style={{ fontSize: "clamp(0.95rem, 2vw, 1.15rem)", color: "var(--muted)", lineHeight: 1.6, maxWidth: 560, margin: "0 0 36px" }}>
        Onyx looks through your ETFs, flags concentration risk, and shows you what to consider — with clear tradeoffs, not black-box advice.
      </p>
      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", justifyContent: "center", alignItems: "center" }}>
        <a
          href="/login?mode=signup"
          style={{
            padding: "14px 32px",
            borderRadius: 10,
            background: "var(--accent)",
            color: "#fff",
            fontWeight: 600,
            fontSize: "1rem",
            textDecoration: "none",
            transition: "opacity 0.15s",
          }}
        >
          Upload portfolio
        </a>
        <a
          href="/login"
          style={{
            padding: "14px 32px",
            borderRadius: 10,
            background: "rgba(255,255,255,0.05)",
            border: "1px solid rgba(255,255,255,0.1)",
            color: "var(--text)",
            fontWeight: 600,
            fontSize: "1rem",
            textDecoration: "none",
          }}
        >
          Sign in
        </a>
      </div>
      <div style={{ marginTop: 48, display: "flex", gap: 32, flexWrap: "wrap", justifyContent: "center" }}>
        <a href="/pricing" style={{ fontSize: "0.9rem", color: "var(--muted)", textDecoration: "none" }}>
          View pricing →
        </a>
        <a href="/demo" style={{ fontSize: "0.9rem", color: "var(--muted)", textDecoration: "none" }}>
          See sample analysis →
        </a>
      </div>
    </div>
  );
}

function AuthGate() {
  const { ready, email } = useAuth();

  if (!ready) return <LoadingScreen />;
  if (!email) return <LandingHero />;

  return (
    <ChatProvider>
      <AppShell />
    </ChatProvider>
  );
}

export default function Home() {
  return (
    <Suspense fallback={<LoadingScreen />}>
      <AuthProvider skipRedirect>
        <AuthGate />
      </AuthProvider>
    </Suspense>
  );
}
