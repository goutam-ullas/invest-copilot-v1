"use client";

import { useEffect, useState } from "react";
import {
  listInvestigations,
  suggestInvestigations,
  createInvestigation,
  getInvestigation,
} from "@/lib/client";
import type { Investigation, SuggestedInvestigation } from "@/lib/chat-types";

type Props = {
  activeId: string | null;
  onSelect: (inv: Investigation) => void;
  onClose: () => void;
};

export function InvestigationSidebar({ activeId, onSelect, onClose }: Props) {
  const [suggestions, setSuggestions] = useState<SuggestedInvestigation[]>([]);
  const [openInvs, setOpenInvs] = useState<Investigation[]>([]);
  const [concludedInvs, setConcludedInvs] = useState<Investigation[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const [sugRes, openRes, doneRes] = await Promise.allSettled([
          suggestInvestigations().catch(() => ({ suggestions: [] })),
          listInvestigations("open").catch(() => ({ investigations: [] })),
          listInvestigations("concluded").catch(() => ({ investigations: [] })),
        ]);
        if (sugRes.status === "fulfilled") setSuggestions(sugRes.value?.suggestions || []);
        if (openRes.status === "fulfilled") setOpenInvs(openRes.value?.investigations || []);
        if (doneRes.status === "fulfilled") setConcludedInvs(doneRes.value?.investigations || []);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const handleStartSuggestion = async (s: SuggestedInvestigation) => {
    const res = await createInvestigation(s.title, s.question, s.investigation_type);
    if (res?.ok && res.investigation_id) {
      const detail = await getInvestigation(res.investigation_id);
      if (detail?.investigation) {
        onSelect(detail.investigation);
        // Refresh open list
        setOpenInvs((prev) => [detail.investigation, ...prev]);
      }
    }
  };

  const handleSelectInv = async (inv: Investigation) => {
    onSelect(inv);
  };

  const timeAgo = (ts: string) => {
    const diff = Date.now() - new Date(ts).getTime();
    const mins = Math.floor(diff / 60000);
    if (mins < 60) return `${mins}m ago`;
    const hrs = Math.floor(mins / 60);
    if (hrs < 24) return `${hrs}h ago`;
    return `${Math.floor(hrs / 24)}d ago`;
  };

  return (
    <div className="invSidebar">
      <div className="invSidebarTop">
        <span className="invSidebarTitle">Investigations</span>
        <button className="invSidebarClose" onClick={onClose} aria-label="Close sidebar">&times;</button>
      </div>

      {loading ? (
        <div className="invSidebarLoading">Loading...</div>
      ) : (
        <>
          {/* Suggested */}
          {suggestions.length > 0 && (
            <div className="invSidebarSection">
              <div className="invSidebarSectionTitle">Suggested</div>
              {suggestions.map((s, i) => (
                <button key={i} className="invSidebarItem invSidebarSuggested" onClick={() => handleStartSuggestion(s)}>
                  <div className="invSidebarItemTitle">{s.title}</div>
                  <div className="invSidebarItemReason">{s.reason}</div>
                </button>
              ))}
            </div>
          )}

          {/* Open */}
          {openInvs.length > 0 && (
            <div className="invSidebarSection">
              <div className="invSidebarSectionTitle">Open ({openInvs.length})</div>
              {openInvs.map((inv) => (
                <button
                  key={inv.investigation_id}
                  className={`invSidebarItem ${activeId === inv.investigation_id ? "invSidebarItemActive" : ""}`}
                  onClick={() => handleSelectInv(inv)}
                >
                  <div className="invSidebarItemTitle">{inv.title}</div>
                  <div className="invSidebarItemMeta">{timeAgo(inv.updated_at)}</div>
                </button>
              ))}
            </div>
          )}

          {/* Concluded */}
          {concludedInvs.length > 0 && (
            <div className="invSidebarSection">
              <div className="invSidebarSectionTitle">Concluded ({concludedInvs.length})</div>
              {concludedInvs.slice(0, 5).map((inv) => (
                <button
                  key={inv.investigation_id}
                  className={`invSidebarItem invSidebarItemDone ${activeId === inv.investigation_id ? "invSidebarItemActive" : ""}`}
                  onClick={() => handleSelectInv(inv)}
                >
                  <div className="invSidebarItemTitle">{inv.title}</div>
                  <div className="invSidebarItemMeta">concluded</div>
                </button>
              ))}
            </div>
          )}

          {suggestions.length === 0 && openInvs.length === 0 && concludedInvs.length === 0 && (
            <div className="invSidebarEmpty">No investigations yet. Click a tile to start one.</div>
          )}
        </>
      )}
    </div>
  );
}
