"use client";

/**
 * `/plan` used to be a standalone page with its own centred container, which
 * is exactly why it read as a separate product sitting beside the real one.
 * The flow now lives inside the app shell as a view, so this route exists
 * only to keep the address working for anyone who bookmarked it.
 */

import { useEffect } from "react";

export default function PlanRedirect() {
  useEffect(() => {
    window.location.replace("/#plan");
  }, []);
  return null;
}
