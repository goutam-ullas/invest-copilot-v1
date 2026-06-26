"use client";

/**
 * useEntrySource — return-source attribution (pull vs push), 2026-06-26.
 *
 * Distinguishes an ORGANIC return (user opened the app on their own) from a
 * PUSH-driven return (a notification tap or an email link). This is the signal
 * the concierge test (M4) needs to choose the post-gate engagement engine — we
 * already tag in-app navigation (`route_source`) but not how the user *entered*
 * the app.
 *
 * Mechanics:
 *  - Read the `src` URL query param on app load: `notification` | `email`
 *    (absent → `organic`).
 *  - Persist it for the session under `dawo_entry_source` so downstream events
 *    (e.g. the Today/Updates visit) can attribute pull vs push.
 *  - Fire the `app_return` PostHog event exactly once per app load (guarded by
 *    a ref + a sessionStorage flag so a re-mount / fast-refresh doesn't double
 *    count) with `{ source }`.
 *  - Clean `?src=` out of the URL afterward (history.replaceState) so it
 *    doesn't linger or get re-read.
 *
 * Mount once at the app root (AppLayout).
 */

import { useEffect, useRef } from "react";
import { trackEvent } from "@/providers/PostHogProvider";

export type EntrySource = "notification" | "email" | "organic";

const STORAGE_KEY = "dawo_entry_source";
const FIRED_FLAG = "dawo_app_return_fired";

function resolveEntrySource(): EntrySource {
  if (typeof window === "undefined") return "organic";
  try {
    const raw = new URLSearchParams(window.location.search).get("src");
    if (raw === "notification" || raw === "email") return raw;
  } catch {
    // malformed query string — fall through to organic
  }
  return "organic";
}

/** Read the persisted entry source for the current session (defaults organic). */
export function getEntrySource(): EntrySource {
  if (typeof window === "undefined") return "organic";
  try {
    const v = sessionStorage.getItem(STORAGE_KEY);
    if (v === "notification" || v === "email" || v === "organic") return v;
  } catch {
    /* sessionStorage unavailable */
  }
  return "organic";
}

export function useEntrySource(): void {
  const firedRef = useRef(false);

  useEffect(() => {
    if (firedRef.current) return;
    firedRef.current = true;
    if (typeof window === "undefined") return;

    const source = resolveEntrySource();

    // Persist for the session so other surfaces can attribute pull vs push.
    try {
      sessionStorage.setItem(STORAGE_KEY, source);
    } catch {
      /* ignore */
    }

    // Fire app_return at most once per app load. The sessionStorage flag guards
    // against React fast-refresh / double-invoke in StrictMode re-mounting us.
    let alreadyFired = false;
    try {
      alreadyFired = sessionStorage.getItem(FIRED_FLAG) === "1";
    } catch {
      /* ignore */
    }
    if (!alreadyFired) {
      trackEvent("app_return", { source });
      try {
        sessionStorage.setItem(FIRED_FLAG, "1");
      } catch {
        /* ignore */
      }
    }

    // Strip ?src= from the URL so it doesn't linger or get re-read. Preserve the
    // hash route and any other query params the app may rely on.
    try {
      const url = new URL(window.location.href);
      if (url.searchParams.has("src")) {
        url.searchParams.delete("src");
        const cleaned =
          url.pathname +
          (url.searchParams.toString() ? `?${url.searchParams.toString()}` : "") +
          url.hash;
        window.history.replaceState(null, "", cleaned);
      }
    } catch {
      /* ignore */
    }
  }, []);
}
