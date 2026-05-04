"use client";

import { useEffect } from "react";
import posthog from "posthog-js";
import { hasAnalyticsConsent } from "@/providers/ConsentProvider";

let _initialized = false;

function initPostHog() {
  if (_initialized) return;
  // Pre-beta legal review B3 — gate PostHog behind explicit consent in
  // EU/UK. Outside those regions, hasAnalyticsConsent defaults to true.
  if (!hasAnalyticsConsent()) return;
  const key = process.env.NEXT_PUBLIC_POSTHOG_KEY;
  if (!key) return;
  posthog.init(key, {
    api_host: "https://us.i.posthog.com",
    person_profiles: "identified_only",
    capture_pageview: true,
    capture_pageleave: true,
  });
  _initialized = true;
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
  if (!_initialized) return;
  posthog.identify(userId, email ? { email } : undefined);
}

/** Track a custom event. */
export function trackEvent(event: string, properties?: Record<string, unknown>) {
  if (!_initialized) return;
  posthog.capture(event, properties);
}

/** Reset identity on logout. */
export function resetPostHog() {
  if (!_initialized) return;
  posthog.reset();
}
