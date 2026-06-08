"use client";

import { useCallback, useRef, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopBar } from "./TopBar";
import { ConversationList } from "./ConversationList";
import { ChatShell } from "@/components/chat/ChatShell";
import { CardStage } from "./CardStage";
import { MobileTabBar } from "./MobileTabBar";
import { VizPanel } from "@/components/dashboard/VizPanel";

export function AppShell() {
  const { vizPanelOpen, toggleVizPanel, chatDrawerOpen, toggleChatDrawer } = useChat();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [vizWidth, setVizWidth] = useState(240);
  const [chatWidth, setChatWidth] = useState(360);
  const resizingViz = useRef(false);
  const resizingChat = useRef(false);

  const cls = [
    "appShell",
    vizPanelOpen ? "withViz" : "withVizCollapsed",
    chatDrawerOpen ? "withChat" : "withChatCollapsed",
  ]
    .filter(Boolean)
    .join(" ");

  // Build grid columns: VizPanel | CardStage (1fr) | ChatDrawer
  const vizCol = vizPanelOpen ? `${vizWidth}px` : "40px";
  const chatCol = chatDrawerOpen ? `${chatWidth}px` : "40px";
  const gridStyle = { gridTemplateColumns: `${vizCol} 1fr ${chatCol}` };

  const onVizResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    resizingViz.current = true;
    const startX = e.clientX;
    const startW = vizWidth;
    const onMove = (ev: MouseEvent) => {
      if (!resizingViz.current) return;
      setVizWidth(Math.max(200, Math.min(400, startW + ev.clientX - startX)));
    };
    const onUp = () => {
      resizingViz.current = false;
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [vizWidth]);

  const onChatResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    resizingChat.current = true;
    const startX = e.clientX;
    const startW = chatWidth;
    const onMove = (ev: MouseEvent) => {
      if (!resizingChat.current) return;
      // Dragging left increases chat width, right decreases
      setChatWidth(Math.max(300, Math.min(500, startW - (ev.clientX - startX))));
    };
    const onUp = () => {
      resizingChat.current = false;
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [chatWidth]);

  return (
    <div className={cls} style={gridStyle}>
      <TopBar
        onToggleSidebar={() => setSidebarOpen((p) => !p)}
        onToggleViz={toggleVizPanel}
        vizOpen={vizPanelOpen}
        onToggleChat={toggleChatDrawer}
        chatOpen={chatDrawerOpen}
      />
      <ConversationList open={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      {/* Column 1: VizPanel (nav sidebar) */}
      {vizPanelOpen ? (
        <div style={{ position: "relative", height: "100%", minHeight: 0, background: "var(--card)", display: "flex", flexDirection: "column" }}>
          <VizPanel onClose={toggleVizPanel} />
          <div
            className="vizResizeHandle"
            onMouseDown={onVizResizeStart}
          />
        </div>
      ) : (
        <div className="vizCollapsedStrip">
          <button
            className="vizToggleBtn"
            onClick={toggleVizPanel}
            aria-label="Open dashboard"
            title="Open dashboard"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="3" width="7" height="7" />
              <rect x="14" y="3" width="7" height="7" />
              <rect x="3" y="14" width="7" height="7" />
              <rect x="14" y="14" width="7" height="7" />
            </svg>
          </button>
        </div>
      )}

      {/* Column 2: CardStage (center, primary) */}
      <div style={{ overflow: "hidden", minWidth: 0, minHeight: 0, position: "relative" }}>
        <CardStage />
      </div>

      {/* Column 3: ChatDrawer (right, collapsible) */}
      {chatDrawerOpen ? (
        <div style={{ position: "relative", height: "100%", minHeight: 0, minWidth: 0, overflow: "hidden" }}>
          <div
            className="chatResizeHandle"
            onMouseDown={onChatResizeStart}
          />
          <ChatShell />
        </div>
      ) : (
        <div className="chatCollapsedStrip">
          <button
            className="chatToggleBtn"
            onClick={toggleChatDrawer}
            aria-label="Open chat"
            title="Chat with the Analyst"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            </svg>
          </button>
        </div>
      )}

      {/* Mobile bottom tab bar */}
      <MobileTabBar />
    </div>
  );
}
