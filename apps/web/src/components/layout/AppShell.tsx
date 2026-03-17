"use client";

import { useState } from "react";
import { useChat } from "@/providers/ChatProvider";
import { TopBar } from "./TopBar";
import { ConversationList } from "./ConversationList";
import { ChatShell } from "@/components/chat/ChatShell";
import { ArtifactPanel } from "@/components/chat/ArtifactPanel";

export function AppShell() {
  const { artifact } = useChat();
  const [sidebarOpen, setSidebarOpen] = useState(false);

  return (
    <div className={`appShell ${artifact ? "withArtifact" : ""}`}>
      <TopBar
        onToggleSidebar={() => setSidebarOpen((p) => !p)}
      />
      <ConversationList open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      <ChatShell />
      <ArtifactPanel />
    </div>
  );
}
