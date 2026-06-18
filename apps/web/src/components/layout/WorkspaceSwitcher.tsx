"use client";

/**
 * WorkspaceSwitcher — M2.2 persistent research workspaces.
 *
 * A named research project remembers its pinned whiteboard artifacts (+ the
 * symbol you're working on) so research compounds across sessions. Self-
 * contained: reads/dispatches the pin strip via usePanelCommand directly, so
 * it can mount inside TopNav with no AppLayout/prop threading. Switching a
 * workspace replays its saved pins onto the working surface.
 *
 * First cut: create / list / switch / rename / delete + save-pins. Full panel
 * state + thesis-version diffing are deferred (Phase-N).
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import { usePanelCommand } from "@/providers/PanelCommandProvider";
import {
  listWorkspaces, createWorkspace, getWorkspace, updateWorkspace, deleteWorkspace,
  type Workspace,
} from "@/lib/client";

const LS_KEY = "dawo_current_workspace";

export function WorkspaceSwitcher({ railMenu = false, hideWhenEmpty = false }: { railMenu?: boolean; hideWhenEmpty?: boolean } = {}) {
  const { pinnedArtifacts, focusArtifact, dispatch } = usePanelCommand();
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [busy, setBusy] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  const refresh = useCallback(async () => {
    try {
      const r = await listWorkspaces();
      setWorkspaces(r?.workspaces || []);
    } catch { /* non-blocking */ }
  }, []);

  useEffect(() => {
    refresh();
    try { setCurrentId(localStorage.getItem(LS_KEY)); } catch { /* ignore */ }
  }, [refresh]);

  // Close on outside click.
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  const setCurrent = useCallback((id: string | null) => {
    setCurrentId(id);
    try { id ? localStorage.setItem(LS_KEY, id) : localStorage.removeItem(LS_KEY); } catch { /* ignore */ }
  }, []);

  const current = workspaces.find((w) => w.id === currentId) || null;

  const handleCreate = useCallback(async () => {
    const name = newName.trim();
    if (!name || busy) return;
    setBusy(true);
    try {
      const r = await createWorkspace({
        name,
        thesis_symbol: focusArtifact?.symbol || null,
        pinned_artifacts: pinnedArtifacts as any[],
      });
      setNewName("");
      await refresh();
      if (r?.workspace_id) setCurrent(r.workspace_id);
    } catch { /* non-blocking */ } finally { setBusy(false); }
  }, [newName, busy, focusArtifact, pinnedArtifacts, refresh, setCurrent]);

  const handleSwitch = useCallback(async (id: string) => {
    setBusy(true);
    try {
      const ws = await getWorkspace(id);
      setCurrent(id);
      const pins = (ws?.pinned_artifacts || []) as any[];
      pins.forEach((panel) => {
        if (panel && panel.id) dispatch({ action: "pin_artifact", panel });
      });
      if (pins[0]?.id) dispatch({ action: "focus_artifact", panel: pins[0] });
      setOpen(false);
    } catch { /* non-blocking */ } finally { setBusy(false); }
  }, [dispatch, setCurrent]);

  const handleSavePins = useCallback(async () => {
    if (!currentId || busy) return;
    setBusy(true);
    try {
      await updateWorkspace(currentId, { pinned_artifacts: pinnedArtifacts as any[] });
      await refresh();
    } catch { /* non-blocking */ } finally { setBusy(false); }
  }, [currentId, busy, pinnedArtifacts, refresh]);

  const handleRename = useCallback(async (id: string, name: string) => {
    const nm = name.trim();
    if (!nm) return;
    await updateWorkspace(id, { name: nm });
    refresh();
  }, [refresh]);

  const handleDelete = useCallback(async (id: string) => {
    await deleteWorkspace(id);
    if (id === currentId) setCurrent(null);
    refresh();
  }, [currentId, setCurrent, refresh]);

  // IA declutter (SIMPLE_NAV): research workspaces are a power-user feature —
  // don't show the rail chip to users who've never created one. (Those with
  // workspaces keep it; the chip reappears the moment one exists.)
  if (hideWhenEmpty && workspaces.length === 0) return null;

  const chip: React.CSSProperties = {
    display: "inline-flex", alignItems: "center", gap: 6,
    height: 30, padding: "0 10px", borderRadius: 8,
    background: "var(--card)", border: "1px solid var(--border)",
    color: "var(--text-2)", fontSize: "0.78rem", fontFamily: "inherit",
    cursor: "pointer", whiteSpace: "nowrap", maxWidth: "min(200px, 40vw)",
  };

  return (
    <div ref={rootRef} style={{ position: "relative" }}>
      {railMenu ? (
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className={`navRailBtn${open ? " navRailBtnActive" : ""}`}
          title={current ? `Workspace: ${current.name}` : "Research workspaces"}
          aria-label="Research workspaces"
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z" />
          </svg>
          <span className="navRailLabel">Spaces</span>
        </button>
      ) : (
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          style={chip}
          title="Research workspaces"
          onMouseEnter={(e) => { (e.currentTarget as HTMLButtonElement).style.borderColor = "var(--border-strong)"; }}
          onMouseLeave={(e) => { (e.currentTarget as HTMLButtonElement).style.borderColor = "var(--border)"; }}
        >
          <span aria-hidden>📁</span>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
            {current ? current.name : "Workspaces"}
          </span>
          <span style={{ color: "var(--muted)" }}>▾</span>
        </button>
      )}

      {open && (
        <div
          style={{
            ...(railMenu
              ? { position: "fixed" as const, left: 56, bottom: 12 }
              : { position: "absolute" as const, top: 36, right: 0 }),
            zIndex: 60,
            width: "min(280px, calc(100vw - 24px))", maxHeight: 380, overflowY: "auto",
            background: "var(--card)", border: "1px solid var(--border)",
            borderRadius: 10, boxShadow: "var(--elev-3, 0 8px 28px rgba(0,0,0,0.25))",
            padding: 8,
          }}
        >
          <div style={{ fontSize: "0.64rem", fontWeight: 700, letterSpacing: "0.06em", textTransform: "uppercase", color: "var(--muted)", padding: "2px 6px 6px" }}>
            Research workspaces
          </div>

          {workspaces.length === 0 && (
            <div style={{ fontSize: "0.74rem", color: "var(--muted)", padding: "4px 6px 8px" }}>
              No workspaces yet — create one below to save your pinned analysis.
            </div>
          )}

          {workspaces.map((w) => {
            const active = w.id === currentId;
            return (
              <div
                key={w.id}
                style={{
                  display: "flex", alignItems: "center", gap: 6,
                  padding: "6px 6px", borderRadius: 6,
                  background: active ? "var(--card2, var(--surface))" : "transparent",
                }}
              >
                <button
                  type="button"
                  onClick={() => handleSwitch(w.id)}
                  disabled={busy}
                  style={{
                    flex: 1, textAlign: "left", background: "transparent", border: "none",
                    color: "var(--text)", fontSize: "0.78rem", fontFamily: "inherit",
                    cursor: "pointer", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
                  }}
                  title={`Open "${w.name}"${w.pinned_artifacts?.length ? ` · ${w.pinned_artifacts.length} pinned` : ""}`}
                >
                  {active ? "● " : ""}{w.name}
                  {w.thesis_symbol ? <span style={{ color: "var(--muted)" }}> · {w.thesis_symbol}</span> : null}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const nm = window.prompt("Rename workspace", w.name);
                    if (nm != null) handleRename(w.id, nm);
                  }}
                  title="Rename"
                  style={{ background: "transparent", border: "none", color: "var(--muted)", cursor: "pointer", fontSize: "0.72rem", padding: 2 }}
                >✎</button>
                <button
                  type="button"
                  onClick={() => { if (window.confirm(`Delete workspace "${w.name}"?`)) handleDelete(w.id); }}
                  title="Delete"
                  style={{ background: "transparent", border: "none", color: "var(--muted)", cursor: "pointer", fontSize: "0.8rem", padding: 2 }}
                >✕</button>
              </div>
            );
          })}

          {current && (
            <button
              type="button"
              onClick={handleSavePins}
              disabled={busy}
              style={{
                display: "block", width: "100%", textAlign: "left", marginTop: 4,
                padding: "6px 6px", borderRadius: 6, background: "transparent",
                border: "none", color: "var(--text-2)", fontSize: "0.74rem",
                fontFamily: "inherit", cursor: "pointer",
              }}
              title="Save the current pinned artifacts to this workspace"
            >
              ⤓ Save current pins to “{current.name}” ({pinnedArtifacts.length})
            </button>
          )}

          <div style={{ borderTop: "1px solid var(--border-soft, var(--border))", margin: "6px 0", paddingTop: 8, display: "flex", gap: 6 }}>
            <input
              type="text"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") handleCreate(); }}
              placeholder="New workspace name…"
              style={{
                flex: 1, background: "var(--input-bg, var(--bg))", border: "1px solid var(--border)",
                borderRadius: 6, padding: "5px 8px", fontSize: "0.74rem", color: "var(--text)",
                fontFamily: "inherit", outline: "none",
              }}
            />
            <button
              type="button"
              onClick={handleCreate}
              disabled={busy || !newName.trim()}
              style={{
                padding: "5px 10px", borderRadius: 6, fontSize: "0.74rem", fontWeight: 600,
                border: "1px solid var(--border)", background: "var(--card2, var(--card))",
                color: "var(--text-2)", cursor: newName.trim() ? "pointer" : "default",
                opacity: newName.trim() ? 1 : 0.4, fontFamily: "inherit",
              }}
            >
              Create
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
