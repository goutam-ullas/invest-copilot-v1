"use client";

/**
 * `/strategy` — the tab's own address, matching what the nav calls it.
 *
 * The flow lives inside the app shell rather than on its own page, so this
 * only exists so the obvious URL resolves. `/plan` still works too.
 */

import { useEffect } from "react";

export default function StrategyRedirect() {
  useEffect(() => {
    window.location.replace("/#strategy");
  }, []);
  return null;
}
