"use client";

/**
 * FetchErrorToast — surface fetch-retry-exhausted and bare network failures
 * so beta testers never see a silent breakage.
 *
 * Subscribes to the `dawo:fetch-failed` window event dispatched by
 * fetchWithTimeout in `lib/client.ts`. Coalesces bursts (5s dedupe window)
 * so a screen mount that fires 10 failing requests shows ONE toast, not
 * ten. Auto-dismisses after 8s. User can dismiss manually.
 */

import { useEffect, useRef, useState } from "react";

type Toast = { id: number; method: string; path: string; status?: number };

export function FetchErrorToast() {
  const [toast, setToast] = useState<Toast | null>(null);
  const lastFireRef = useRef<number>(0);
  const dismissTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    // Background reads never toast: the section they feed says what it could
    // not load. A toast is for something the person asked for.
    const QUIET = [
      /\/engines\/screener\//,
      /\/engines\/thesis\/examined-conviction\//,
      /\/engines\/consensus-trend\//,
      /\/engines\/drivers\/[^/]+\/(frontier|history)/,
      /\/engines\/public\//,
      /\/engines\/ledger\//,
      /\/engines\/ideas\//,
      /\/engines\/expectations\//,
      /\/engines\/analyst\/(refresh|progress|runs\/active|latest|latest-meta|latest-bundle|research|history)\b/,
      /\/stock\/demo\//,
    ];
    function onFail(ev: Event) {
      const detail = (ev as CustomEvent).detail || {};
      if (QUIET.some((re) => re.test(String(detail.path || "")))) return;
      const now = Date.now();
      if (now - lastFireRef.current < 5000) return; // coalesce burst
      lastFireRef.current = now;
      const id = now;
      setToast({
        id,
        method: String(detail.method || "GET"),
        path: String(detail.path || ""),
        status: typeof detail.status === "number" ? detail.status : undefined,
      });
      if (dismissTimerRef.current) clearTimeout(dismissTimerRef.current);
      dismissTimerRef.current = setTimeout(() => {
        setToast((prev) => (prev?.id === id ? null : prev));
      }, 8000);
    }
    window.addEventListener("dawo:fetch-failed", onFail as EventListener);
    return () => {
      window.removeEventListener("dawo:fetch-failed", onFail as EventListener);
      if (dismissTimerRef.current) clearTimeout(dismissTimerRef.current);
    };
  }, []);

  if (!toast) return null;

  const message = toast.status
    ? `${toast.method} ${toast.path} returned ${toast.status}. Retried once; the second attempt also failed.`
    : `${toast.method} ${toast.path} couldn't reach the server. Retried once; the network is still flaky.`;

  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        position: "fixed",
        bottom: 24,
        right: 24,
        zIndex: 10000,
        maxWidth: 380,
        padding: "12px 14px",
        background:
          "linear-gradient(rgba(239,68,68,0.10), rgba(239,68,68,0.10)), var(--card, #15171a)",
        backgroundColor: "var(--card, #15171a)",
        border: "1px solid rgba(239,68,68,0.4)",
        borderRadius: 10,
        boxShadow: "0 8px 28px rgba(0,0,0,0.5)",
        color: "var(--text)",
        fontSize: "0.82rem",
        lineHeight: 1.45,
        display: "flex",
        alignItems: "flex-start",
        gap: 10,
      }}
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="rgb(239,68,68)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden style={{ flexShrink: 0, marginTop: 2 }}>
        <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
        <line x1="12" y1="9" x2="12" y2="13" />
        <line x1="12" y1="17" x2="12.01" y2="17" />
      </svg>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontWeight: 600, marginBottom: 4 }}>Connection hiccup</div>
        <div style={{ color: "var(--muted)", marginBottom: 8, overflowWrap: "break-word" }}>
          {message}
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            onClick={() => window.location.reload()}
            style={{
              background: "rgba(26,143,212,0.18)",
              border: "1px solid rgba(26,143,212,0.4)",
              borderRadius: 6,
              color: "var(--accent, #1A8FD4)",
              padding: "4px 10px",
              fontSize: "0.72rem",
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            Refresh page
          </button>
          <button
            onClick={() => setToast(null)}
            style={{
              background: "transparent",
              border: "1px solid var(--border)",
              borderRadius: 6,
              color: "var(--muted)",
              padding: "4px 10px",
              fontSize: "0.72rem",
              cursor: "pointer",
            }}
          >
            Dismiss
          </button>
        </div>
      </div>
    </div>
  );
}
