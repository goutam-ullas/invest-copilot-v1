"use client";

import { useCallback, useRef, useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopBar } from "./TopBar";
import { ConversationList } from "./ConversationList";
import { ChatShell } from "@/components/chat/ChatShell";
import { ArtifactPanel } from "@/components/chat/ArtifactPanel";
import { VizPanel } from "@/components/dashboard/VizPanel";

export function AppShell() {
  const { artifact, vizPanelOpen, toggleVizPanel, artifactPanelOpen, toggleArtifactPanel } = useChat();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [vizWidth, setVizWidth] = useState(280);
  const [artifactWidth, setArtifactWidth] = useState<number | null>(null); // null = equal (1fr)
  const resizingViz = useRef(false);
  const resizingArtifact = useRef(false);

  const cls = [
    "appShell",
    vizPanelOpen ? "withViz" : "withVizCollapsed",
    artifactPanelOpen && artifact ? "withArtifact" : "withArtifactCollapsed",
  ]
    .filter(Boolean)
    .join(" ");

  // Build grid columns dynamically
  const vizCol = vizPanelOpen ? `${vizWidth}px` : "40px";
  const hasArtifact = artifactPanelOpen && artifact;
  // null artifactWidth = equal split (1fr 1fr); manual resize sets fixed px
  const artCol = hasArtifact
    ? artifactWidth != null ? ` ${artifactWidth}px` : " 1fr"
    : " 40px";
  const gridStyle = { gridTemplateColumns: `${vizCol} 1fr${artCol}` };

  const onVizResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    resizingViz.current = true;
    const startX = e.clientX;
    const startW = vizWidth;
    const onMove = (ev: MouseEvent) => {
      if (!resizingViz.current) return;
      setVizWidth(Math.max(200, Math.min(480, startW + ev.clientX - startX)));
    };
    const onUp = () => {
      resizingViz.current = false;
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [vizWidth]);

  const artifactRef = useRef<HTMLDivElement>(null);

  const onArtifactResizeStart = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    resizingArtifact.current = true;
    const startX = e.clientX;
    // When in 1fr mode, measure actual rendered width from DOM
    const startW = artifactWidth ?? (artifactRef.current?.offsetWidth || 500);
    const onMove = (ev: MouseEvent) => {
      if (!resizingArtifact.current) return;
      // Dragging left increases width, right decreases
      setArtifactWidth(Math.max(300, Math.min(900, startW - (ev.clientX - startX))));
    };
    const onUp = () => {
      resizingArtifact.current = false;
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
    };
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  }, [artifactWidth]);

  return (
    <div className={cls} style={gridStyle}>
      <TopBar
        onToggleSidebar={() => setSidebarOpen((p) => !p)}
        onToggleViz={toggleVizPanel}
        vizOpen={vizPanelOpen}
      />
      <ConversationList open={sidebarOpen} onClose={() => setSidebarOpen(false)} />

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

      <div style={{ overflow: "hidden", minWidth: 0, minHeight: 0, position: "relative" }}>
        <ChatShell />
      </div>

      {artifactPanelOpen && artifact ? (
        <div ref={artifactRef} style={{ position: "relative", height: "100%", minHeight: 0, minWidth: 0, overflow: "hidden" }}>
          <div
            className="artifactResizeHandle"
            onMouseDown={onArtifactResizeStart}
          />
          <ArtifactPanel onCollapse={toggleArtifactPanel} />
        </div>
      ) : (
        <div className="artifactCollapsedStrip">
          <button
            className="artifactToggleBtn"
            onClick={toggleArtifactPanel}
            aria-label="Open panel"
            title="Open panel"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="3" width="18" height="18" rx="2" />
              <line x1="15" y1="3" x2="15" y2="21" />
            </svg>
          </button>
        </div>
      )}
    </div>
  );
}
