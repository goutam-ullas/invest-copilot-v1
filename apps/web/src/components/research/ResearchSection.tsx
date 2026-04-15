"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

type Props = {
  id: string;
  title: string;
  /** Whether this section starts collapsed. Default: false */
  defaultCollapsed?: boolean;
  /** Pro-only indicator shown in header */
  proOnly?: boolean;
  /** Called when section enters viewport — use for lazy loading */
  onVisible?: () => void;
  /** IntersectionObserver callback for nav highlighting */
  onIntersect?: (id: string, isIntersecting: boolean) => void;
  children: ReactNode;
};

export function ResearchSection({
  id,
  title,
  defaultCollapsed = false,
  proOnly = false,
  onVisible,
  onIntersect,
  children,
}: Props) {
  const [collapsed, setCollapsed] = useState(defaultCollapsed);
  const ref = useRef<HTMLDivElement>(null);
  const hasTriggeredVisible = useRef(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;

    const observer = new IntersectionObserver(
      ([entry]) => {
        // Notify nav for active pill tracking
        onIntersect?.(id, entry.isIntersecting);
        // Lazy-load trigger: fire once when section enters viewport
        if (entry.isIntersecting && !hasTriggeredVisible.current) {
          hasTriggeredVisible.current = true;
          onVisible?.();
        }
      },
      { rootMargin: "0px 0px -40% 0px", threshold: 0.05 }
    );
    observer.observe(el);
    return () => observer.disconnect();
  }, [id, onVisible, onIntersect]);

  return (
    <div id={id} ref={ref} style={{ marginBottom: 16 }}>
      <button
        onClick={() => setCollapsed((c) => !c)}
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          width: "100%",
          background: "none",
          border: "none",
          padding: "10px 0",
          cursor: "pointer",
          color: "var(--text)",
        }}
      >
        <span
          style={{
            fontSize: "0.65rem",
            color: "var(--muted)",
            transition: "transform 0.2s",
            transform: collapsed ? "rotate(-90deg)" : "rotate(0deg)",
          }}
        >
          {"\u25BC"}
        </span>
        <span
          style={{
            fontSize: "0.78rem",
            fontWeight: 700,
            letterSpacing: "0.06em",
            textTransform: "uppercase" as const,
            color: "var(--muted)",
          }}
        >
          {title}
        </span>
        {proOnly && (
          <span
            style={{
              fontSize: "0.6rem",
              fontWeight: 700,
              color: "#1A8FD4",
              background: "rgba(26,143,212,0.1)",
              borderRadius: 4,
              padding: "1px 6px",
              letterSpacing: "0.04em",
            }}
          >
            PRO
          </span>
        )}
      </button>
      {!collapsed && (
        <div style={{ paddingLeft: 2 }}>
          {children}
        </div>
      )}
    </div>
  );
}
