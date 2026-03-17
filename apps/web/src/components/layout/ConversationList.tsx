"use client";

import { useChat } from "@/providers/ChatProvider";

type ConversationListProps = {
  open: boolean;
  onClose: () => void;
};

export function ConversationList({ open, onClose }: ConversationListProps) {
  const { sessions, currentSessionId, newSession, switchSession } = useChat();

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
              {s.title}
            </div>
          ))}
        </div>
      </nav>
    </>
  );
}
