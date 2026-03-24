"use client";

import { useEffect, type ReactNode } from "react";

type Props = {
  onClose: () => void;
  children: ReactNode;
  width?: string;
};

export function SlideOver({ onClose, children, width = "70%" }: Props) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="slideOverBackdrop" onClick={onClose}>
      <div
        className="slideOverPanel"
        style={{ width }}
        onClick={(e) => e.stopPropagation()}
      >
        <button className="slideOverClose" onClick={onClose} aria-label="Close">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </svg>
        </button>
        <div className="slideOverContent">
          {children}
        </div>
      </div>
    </div>
  );
}
