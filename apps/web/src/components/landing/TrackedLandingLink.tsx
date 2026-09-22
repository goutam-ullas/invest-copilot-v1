"use client";

import React from "react";
import { trackEvent } from "@/providers/PostHogProvider";

export function TrackedLandingLink({
  href,
  className,
  event,
  children,
}: {
  href: string;
  className?: string;
  event: Record<string, unknown>;
  children: React.ReactNode;
}) {
  return (
    <a
      href={href}
      className={className}
      onClick={() => {
        try {
          trackEvent("landing_decision_entry_clicked", { href, ...event });
        } catch {
          /* analytics must never block navigation */
        }
      }}
    >
      {children}
    </a>
  );
}
