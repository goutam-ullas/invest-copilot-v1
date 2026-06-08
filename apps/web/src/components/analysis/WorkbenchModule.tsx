"use client";

import { useState, useCallback, ReactNode } from "react";

type Props = {
  id: string;
  icon: string;
  title: string;
  question: string;
  expanded: boolean;
  onToggle: (id: string) => void;
  onAskDawo?: (question: string) => void;
  loading?: boolean;
  children: ReactNode;
};

/**
 * WorkbenchModule — generic expandable analysis card.
 *
 * Collapsed: shows icon + title + one-line question + chevron.
 * Expanded: shows children (module-specific content) + "Ask the Analyst" button.
 */
export function WorkbenchModule({
  id, icon, title, question, expanded, onToggle, onAskDawo, loading, children,
}: Props) {
  return (
    <div className={`wbModule ${expanded ? "wbModuleExpanded" : ""}`}>
      <button className="wbModuleHeader" onClick={() => onToggle(id)}>
        <span className="wbModuleIcon">{icon}</span>
        <div className="wbModuleHeaderText">
          <span className="wbModuleTitle">{title}</span>
          <span className="wbModuleQuestion">{question}</span>
        </div>
        <span className="wbModuleChevron">{expanded ? "▾" : "▸"}</span>
      </button>

      {expanded && (
        <div className="wbModuleBody">
          {loading ? (
            <div className="wbModuleLoading">
              <div className="wbModuleSpinner" />
              <span>Running analysis...</span>
            </div>
          ) : (
            children
          )}

          {onAskDawo && !loading && (
            <button
              className="wbAskDawoBtn"
              onClick={(e) => { e.stopPropagation(); onAskDawo(question); }}
            >
              Ask the Analyst about this →
            </button>
          )}
        </div>
      )}
    </div>
  );
}
