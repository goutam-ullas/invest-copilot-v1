"use client";
import { useState } from "react";

export function InfoTooltip({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <span className="infoTooltipWrap" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)} onClick={() => setOpen((p) => !p)}>
      <span className="infoTooltipIcon">i</span>
      {open && <span className="infoTooltipBubble">{text}</span>}
    </span>
  );
}
