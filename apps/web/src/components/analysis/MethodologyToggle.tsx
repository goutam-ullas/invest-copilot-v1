"use client";

import { useState } from "react";

export function MethodologyToggle({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  if (!text) return null;
  return (
    <div className="methodologyToggle">
      <button className="methodologyBtn" onClick={() => setOpen(!open)}>
        How this works {open ? "▾" : "▸"}
      </button>
      {open && <p className="methodologyText">{text}</p>}
    </div>
  );
}
