"use client";

import { useChat } from "@/providers/ChatProvider";

type ConversationListProps = {
  open: boolean;
  onClose: () => void;
};

export function ConversationList({ open, onClose }: ConversationListProps) {
  const { sessions, currentSessionId, newSession, switchSession, deleteSession } = useChat();

  return (
    <>
      {open && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 19,
            background: "rgba(0,0,0,0.4)",
          }}
          onClick={onClose}
        />
      )}
      <nav className={`convSidebar ${open ? "open" : ""}`}>
        <div className="convSidebarHeader">
          <span style={{ fontWeight: 600, fontSize: "0.95rem" }}>Conversations</span>
          <button
            className="convNewBtn"
            onClick={() => {
              newSession();
              onClose();
            }}
          >
            + New
          </button>
        </div>
        <div className="convList">
          {sessions.map((s) => (
            <div
              key={s.id}
              className={`convItem ${s.id === currentSessionId ? "active" : ""}`}
              onClick={() => {
                switchSession(s.id);
                onClose();
              }}
            >
              <span className="convItemTitle">{s.title}</span>
              <button
                className="convItemDelete"
                aria-label="Delete conversation"
                onClick={(e) => {
                  e.stopPropagation();
                  deleteSession(s.id);
                }}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                </svg>
              </button>
            </div>
          ))}
        </div>
      </nav>
    </>
  );
}
