"use client";

import { useEffect } from "react";
import posthog from "posthog-js";
import { hasAnalyticsConsent } from "@/providers/ConsentProvider";

let _initialized = false;
let _pendingIdentity: { userId: string; email?: string } | null = null;

function flushPendingIdentity() {
  if (!_initialized || !_pendingIdentity) return;
  const { userId, email } = _pendingIdentity;
  posthog.identify(userId, email ? { email } : undefined);
  _pendingIdentity = null;
}

function initPostHog() {
  if (_initialized) return;
  // Pre-beta legal review B3 — gate PostHog behind explicit consent in
  // EU/UK. Outside those regions, hasAnalyticsConsent defaults to true.
  if (!hasAnalyticsConsent()) return;
  const key = process.env.NEXT_PUBLIC_POSTHOG_KEY;
  if (!key) return;
  posthog.init(key, {
    api_host: "https://us.i.posthog.com",
    // Phase C (2026-05-15) — was `identified_only` which meant anonymous
    // visitors weren't getting person profiles, breaking the demo →
    // signup conversion funnel. With `always`, PostHog auto-creates a
    // person for every distinct_id (anonymous included) and stitches
    // the prior anonymous activity to the authenticated id when
    // `identify()` runs. This is what we want for a demo-driven product
    // where the most-valuable conversion is "anonymous visitor → demo
    // → signup".
    person_profiles: "always",
    capture_pageview: true,
    capture_pageleave: true,
    // Phase B (2026-05-15) — session recording with PII masking. We
    // sample server-side via PostHog's project settings rather than
    // client-side (the SDK version installed doesn't expose
    // session_recording_sample_rate as a typed option). Set the sample
    // rate (e.g. 10%) in PostHog dashboard → Project Settings →
    // Recordings. PII inputs are masked by default; mark sensitive
    // text with `data-private` and PostHog will mask its content too
    // (e.g. on email entry, payment forms, broker creds).
    session_recording: {
      maskAllInputs: true,
      maskTextSelector: '[data-private]',
      // Belt-and-suspenders for sensitive UI that doesn't already use
      // the data-private attribute.
      blockSelector: '.privateRegion, .accountEmail',
    },
  });
  _initialized = true;
  flushPendingIdentity();
}

export function PostHogProvider({ children }: { children: React.ReactNode }) {
  useEffect(() => {
    initPostHog();
    // Re-attempt init when the user grants consent later via the banner.
    const onConsent = () => initPostHog();
    window.addEventListener("dawo-consent-changed", onConsent);
    return () => window.removeEventListener("dawo-consent-changed", onConsent);
  }, []);

  return <>{children}</>;
}

/** Identify the current user after login. */
export function identifyUser(userId: string, email?: string) {
  _pendingIdentity = { userId, email };
  if (!_initialized) return;
  posthog.identify(userId, email ? { email } : undefined);
  _pendingIdentity = null;
}

/** Track a custom event. */
export function trackEvent(event: string, properties?: Record<string, unknown>) {
  if (!_initialized) return;
  posthog.capture(event, properties);
}

/** Reset identity on logout. */
export function resetPostHog() {
  _pendingIdentity = null;
  if (!_initialized) return;
  posthog.reset();
}
