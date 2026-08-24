"use client";

/**
 * `/plan` was a standalone page once, which is exactly why it read as a
 * separate product sitting beside the real one. The flow lives inside the app
 * shell now, and the tab is called Strategy, so this exists only to keep an
 * older address working.
 */

import { useEffect } from "react";

export default function PlanRedirect() {
  useEffect(() => {
    window.location.replace("/#strategy");
  }, []);
  return null;
}
