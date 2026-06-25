"use client";

import { useEffect, type ReactNode } from "react";
import { Icon } from "@/components/ui/Icon";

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
          <Icon name="close" size={20} strokeWidth={2} />
        </button>
        <div className="slideOverContent">
          {children}
        </div>
      </div>
    </div>
  );
}
