"use client";

import { useEffect, useState } from "react";

/**
 * Listens for the `dawo:auth-expired` CustomEvent dispatched by `fetchJson`
 * in lib/client.ts when an authenticated request returns 401 even after the
 * one-shot session-refresh retry. Surfaces a top-of-screen banner with a
 * "Refresh page" CTA so users in a long-lived tab can recover from a stale
 * Supabase session without seeing data widgets silently degrade to empty
 * states ("Insufficient price history", blank panels, etc.).
 *
 * The banner stays mounted once shown so a second 401 from a different
 * endpoint doesn't flicker; reload is the only dismissal.
 */
export function AuthExpiredBanner() {
  const [shown, setShown] = useState(false);

  useEffect(() => {
    const onExpired = () => setShown(true);
    window.addEventListener("dawo:auth-expired", onExpired);
    return () => window.removeEventListener("dawo:auth-expired", onExpired);
  }, []);

  if (!shown) return null;

  return (
    <div
      role="alert"
      style={{
        position: "fixed",
        top: 0,
        left: 0,
        right: 0,
        zIndex: 10000,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        gap: 12,
        padding: "8px 16px",
        background: "rgba(26,143,212,0.18)",
        borderBottom: "1px solid rgba(26,143,212,0.35)",
        color: "var(--text)",
        fontSize: "0.85rem",
        fontFamily: "inherit",
        backdropFilter: "blur(6px)",
      }}
    >
      <span>
        Your session expired. Refresh to continue using Dawo.
      </span>
      <button
        type="button"
        onClick={() => window.location.reload()}
        style={{
          fontSize: "0.78rem",
          fontWeight: 600,
          color: "#fff",
          background: "var(--accent, #1A8FD4)",
          border: 0,
          borderRadius: 6,
          padding: "5px 12px",
          cursor: "pointer",
          fontFamily: "inherit",
        }}
      >
        Refresh page
      </button>
    </div>
  );
}
