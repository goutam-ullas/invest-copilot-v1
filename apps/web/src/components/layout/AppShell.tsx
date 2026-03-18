"use client";

import { useCallback, useRef, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopBar } from "./TopBar";
import { ConversationList } from "./ConversationList";
import { ChatShell } from "@/components/chat/ChatShell";
import { ArtifactPanel } from "@/components/chat/ArtifactPanel";
import { VizPanel } from "@/components/dashboard/VizPanel";

export function AppShell() {
  const { artifact, vizPanelOpen, toggleVizPanel } = useChat();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [vizWidth, setVizWidth] = useState(280);
  const resizing = useRef(false);

  const cls = [
    "appShell",
    vizPanelOpen ? "withViz" : "withVizCollapsed",
    artifact ? "withArtifact" : "",
  ]
    .filter(Boolean)
    .join(" ");

  const gridStyle = vizPanelOpen
    ? { gridTemplateColumns: `${vizWidth}px 1fr${artifact ? " 1fr" : ""}` }
    : undefined;

  const onResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    resizing.current = true;
    const startX = e.clientX;
    const startW = vizWidth;
    const onMove = (ev: MouseEvent) => {
      if (!resizing.current) return;
      const newW = Math.max(200, Math.min(480, startW + ev.clientX - startX));
      setVizWidth(newW);
    };
    const onUp = () => {
      resizing.current = false;
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [vizWidth]);

  return (
    <div className={cls} style={gridStyle}>
      <TopBar
        onToggleSidebar={() => setSidebarOpen((p) => !p)}
        onToggleViz={toggleVizPanel}
        vizOpen={vizPanelOpen}
      />
      <ConversationList open={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      {vizPanelOpen ? (
        <div style={{ position: "relative", height: "100%", overflow: "hidden", minHeight: 0 }}>
          <VizPanel onClose={toggleVizPanel} />
          <div
            className="vizResizeHandle"
            onMouseDown={onResizeStart}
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

      <ChatShell />
      <ArtifactPanel />
    </div>
  );
}
