"use client";

import { useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopBar } from "./TopBar";
import { ConversationList } from "./ConversationList";
import { ChatShell } from "@/components/chat/ChatShell";
import { ArtifactPanel } from "@/components/chat/ArtifactPanel";
import { VizPanel } from "@/components/dashboard/VizPanel";

export function AppShell() {
  const { artifact, vizPanelOpen, toggleVizPanel } = useChat();
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const cls = [
    "appShell",
    vizPanelOpen ? "withViz" : "",
    artifact ? "withArtifact" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={cls}>
      <TopBar
        onToggleSidebar={() => setSidebarOpen((p) => !p)}
        onToggleViz={toggleVizPanel}
        vizOpen={vizPanelOpen}
      />
      <ConversationList open={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      {vizPanelOpen ? (
        <VizPanel onClose={toggleVizPanel} />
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
