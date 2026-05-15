"use client";

/**
 * ActionPanel — host component for the chat action-shortcut pickers.
 *
 * 2026-05-15 — sits between the action-chip row and the chat input.
 * Dispatches on `actionType` to render one of four parameter-collection
 * pickers; on submit it assembles a fully-formed prompt and sends it
 * via the chat's normal `sendMessage()` path. Empty state for the
 * holdings-dependent pickers (WhatIf, Forensics) routes the user to
 * CSV import.
 */

import React, { useEffect } from "react";
import type { ActionType } from "./actions/types";
import { StressTestPicker } from "./actions/StressTestPicker";
import { WhatIfBuilder } from "./actions/WhatIfBuilder";
import { ScreenerCategories } from "./actions/ScreenerCategories";
import { ForensicsPicker } from "./actions/ForensicsPicker";

export type ActionPanelProps = {
  actionType: ActionType | null;
  holdings: { symbol: string; weight?: number | null }[];
  onSubmit: (prompt: string) => void;
  onClose: () => void;
};

export function ActionPanel({ actionType, holdings, onSubmit, onClose }: ActionPanelProps) {
  // Escape closes the picker — symmetric with how the demo intercept
  // and feedback popover handle keyboard dismissal.
  useEffect(() => {
    if (!actionType) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [actionType, onClose]);

  if (!actionType) return null;

  const wrapAndSubmit = (prompt: string) => {
    onSubmit(prompt);
    onClose();
  };

  switch (actionType) {
    case "stress_test":
      return <StressTestPicker onSubmit={wrapAndSubmit} onClose={onClose} />;
    case "what_if":
      return (
        <WhatIfBuilder
          onSubmit={wrapAndSubmit}
          onClose={onClose}
          holdings={holdings}
        />
      );
    case "screen":
      return <ScreenerCategories onSubmit={wrapAndSubmit} onClose={onClose} />;
    case "forensics":
      return (
        <ForensicsPicker
          onSubmit={wrapAndSubmit}
          onClose={onClose}
          holdings={holdings}
        />
      );
    default:
      return null;
  }
}
