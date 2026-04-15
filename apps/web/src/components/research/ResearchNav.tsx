"use client";

type NavItem = {
  id: string;
  label: string;
  proOnly?: boolean;
};

type Props = {
  items: NavItem[];
  activeId: string;
  onNavigate: (id: string) => void;
};

export function ResearchNav({ items, activeId, onNavigate }: Props) {
  return (
    <nav
      style={{
        position: "sticky",
        top: 0,
        zIndex: 10,
        background: "var(--bg, #0a0a14)",
        borderBottom: "1px solid var(--border)",
        padding: "8px 0",
        display: "flex",
        gap: 4,
        overflowX: "auto",
        scrollbarWidth: "none",
      }}
    >
      {items.map((item) => {
        const isActive = item.id === activeId;
        return (
          <button
            key={item.id}
            onClick={() => {
              const el = document.getElementById(item.id);
              if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
              onNavigate(item.id);
            }}
            style={{
              whiteSpace: "nowrap",
              fontSize: "0.72rem",
              fontWeight: isActive ? 700 : 500,
              color: isActive ? "#fff" : "var(--muted)",
              background: isActive ? "rgba(26,143,212,0.2)" : "transparent",
              border: isActive ? "1px solid rgba(26,143,212,0.4)" : "1px solid transparent",
              borderRadius: 16,
              padding: "5px 12px",
              cursor: "pointer",
              transition: "all 0.15s ease",
              display: "flex",
              alignItems: "center",
              gap: 4,
            }}
          >
            {item.label}
            {item.proOnly && (
              <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" style={{ opacity: 0.5 }}>
                <rect x="3" y="11" width="18" height="11" rx="2" ry="2" />
                <path d="M7 11V7a5 5 0 0 1 10 0v4" />
              </svg>
            )}
          </button>
        );
      })}
    </nav>
  );
}
