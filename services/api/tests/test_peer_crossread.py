from __future__ import annotations

"""Phase 3 — peer cross-read triangulation tests."""

import app.engines.peer_crossread as pc
import app.engines.comps_engine as comps


def _patch(monkeypatch, peers, profiles):
    monkeypatch.setattr(comps, "build_peer_group", lambda sym, conn, max_peers=6: peers)
    monkeypatch.setattr(pc, "_symbol_profile", lambda sym, conn: profiles.get(sym))


def test_guidance_divergence_subject_up_peers_down(monkeypatch):
    profiles = {
        "SUBJ": {"symbol": "SUBJ", "growth_5y": 0.18, "guidance": "raised"},
        "P1": {"symbol": "P1", "growth_5y": 0.05, "guidance": "lowered"},
        "P2": {"symbol": "P2", "growth_5y": 0.04, "guidance": "lowered"},
        "P3": {"symbol": "P3", "growth_5y": 0.06, "guidance": "maintained"},
    }
    _patch(monkeypatch, ["P1", "P2", "P3"], profiles)
    r = pc.fetch_peer_crossread("SUBJ", conn=object())
    assert r is not None
    assert r["growth_vs_peers"] == "ahead"          # 0.18 vs median 0.05
    assert r["subject_guidance"] == "raised"
    assert r["peer_guidance_direction"] == "lowering"  # net -2
    assert r["guidance_divergence"] is True
    assert "DIVERGENCE" in r["interpretation"]


def test_aligned_no_divergence(monkeypatch):
    profiles = {
        "SUBJ": {"symbol": "SUBJ", "growth_5y": 0.06, "guidance": "raised"},
        "P1": {"symbol": "P1", "growth_5y": 0.07, "guidance": "raised"},
        "P2": {"symbol": "P2", "growth_5y": 0.05, "guidance": "maintained"},
        "P3": {"symbol": "P3", "growth_5y": 0.06, "guidance": "raised"},
    }
    _patch(monkeypatch, ["P1", "P2", "P3"], profiles)
    r = pc.fetch_peer_crossread("SUBJ", conn=object())
    assert r["growth_vs_peers"] == "inline"
    assert r["guidance_divergence"] is False
    assert r["peer_guidance_direction"] == "raising"


def test_behind_cohort(monkeypatch):
    profiles = {
        "SUBJ": {"symbol": "SUBJ", "growth_5y": 0.01, "guidance": "lowered"},
        "P1": {"symbol": "P1", "growth_5y": 0.12, "guidance": "maintained"},
        "P2": {"symbol": "P2", "growth_5y": 0.10, "guidance": "maintained"},
        "P3": {"symbol": "P3", "growth_5y": 0.11, "guidance": "maintained"},
    }
    _patch(monkeypatch, ["P1", "P2", "P3"], profiles)
    r = pc.fetch_peer_crossread("SUBJ", conn=object())
    assert r["growth_vs_peers"] == "behind"
    # subject lowering, peers mixed (net 0) → no divergence flag
    assert r["guidance_divergence"] is False


def test_too_few_peers_returns_none(monkeypatch):
    profiles = {"SUBJ": {"symbol": "SUBJ", "growth_5y": 0.1, "guidance": "raised"},
                "P1": {"symbol": "P1", "growth_5y": 0.1, "guidance": "raised"}}
    _patch(monkeypatch, ["P1"], profiles)
    assert pc.fetch_peer_crossread("SUBJ", conn=object()) is None


def test_disabled_returns_none(monkeypatch):
    monkeypatch.setattr(pc, "PEER_CROSSREAD_ENABLED", False)
    assert pc.fetch_peer_crossread("SUBJ", conn=object()) is None
