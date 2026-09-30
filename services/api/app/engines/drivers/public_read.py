"""Public read pages (2026-09-11): the read for a covered name, with nothing
that belongs to a person. Server-rendered by the site at /read/<SYMBOL> so a
search for "what does NVDA's price assume" lands on Dawo's own answer.

Only names with an active structure are served; the read is the same
deterministic consult the app runs, with the user context stripped (no
occasion, capture or record) and cached persistently for an hour. The per-worker
memory cache stays short so operator repairs become visible quickly across app
machines.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

log = logging.getLogger(__name__)


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


_CACHE: dict[str, tuple[float, dict]] = {}
_TTL_S = 3600
_MEMORY_TTL_S = max(0, _int_env("DRIVER_PUBLIC_READ_MEMORY_TTL_S", 30))
_USER_KEYS = ("occasion", "capture", "record", "coverage", "case")


def _payload(out: dict) -> dict:
    read = {k: v for k, v in out.items() if k not in _USER_KEYS}
    try:
        from .coherence import repair_read_payload
        read, _ = repair_read_payload(read)
    except Exception:
        pass
    try:
        from . import validity as DV
        DV.annotate_read(read)
    except Exception:
        pass
    read["public"] = True
    read["note"] = ("Research, not advice. Every figure is a dated print from a filing or release you can open; "
                    "nothing here is a verdict to adopt, and the view on any name is yours to write.")
    return read


def _has_validity_contract(read: dict) -> bool:
    """Public-cache schema guard for the issuer-driver validity gate.

    Old cached reads can have already-rendered expectations/cases that mention
    a driver the new gate would suppress. Reuse only payloads whose audit was
    produced with the validity check present and whose structure passed the
    authoring-time taxonomy admission gate.
    """
    if not isinstance(read, dict):
        return False
    drivers = read.get("drivers") or {}
    if not isinstance(drivers, dict) or not drivers:
        return False
    taxonomy = ((read.get("structure") or {}).get("taxonomy_admission") or {})
    if not isinstance(taxonomy, dict) or taxonomy.get("status") != "pass":
        return False
    gate_checks = (((read.get("audit") or {}).get("gate") or {}).get("checks") or {})
    if not isinstance(gate_checks.get("issuer_driver_validity"), dict):
        return False
    spans = {}
    for s in read.get("sensitivities") or []:
        if not isinstance(s, dict) or not s.get("driver_id"):
            continue
        try:
            spans[str(s.get("driver_id"))] = float(s.get("span_pct") or 0.0)
        except (TypeError, ValueError):
            spans[str(s.get("driver_id"))] = 0.0
    for did, row in drivers.items():
        if str(did).startswith("__"):
            continue
        if not isinstance(row, dict):
            return False
        meta = row.get("issuer_driver_validity") or gate_checks.get("issuer_driver_validity", {}).get(did)
        if not isinstance(meta, dict):
            return False
        admission = row.get("analysis_admission") or {}
        admission_status = admission.get("status") if isinstance(admission, dict) else admission
        price_implied = row.get("price_implied") or {}
        material = (
            price_implied.get("value") is not None
            or price_implied.get("price_at") is not None
            or float(spans.get(str(did), 0.0) or 0.0) >= 0.05
        )
        if admission_status == "admitted" and meta.get("price_needs_allowed") is not True:
            return False
        if material and meta.get("display_allowed") is not True:
            return False
    return True


def _has_impossible_forecast_calibration(read: dict) -> bool:
    """Reject stale public payloads whose rate calibration cannot be real."""
    from . import forecast_ledger as FL

    drivers = read.get("drivers") or {}
    calibrations: list[tuple[str, dict]] = []
    for did, row in drivers.items():
        trend = (row or {}).get("trend") if isinstance(row, dict) else None
        calibration = (trend or {}).get("forecast_calibration") if isinstance(trend, dict) else None
        if isinstance(calibration, dict):
            calibrations.append((str(did), calibration))
    checks = ((read.get("audit") or {}).get("checks") or {}).get("forecast_calibration") or []
    for calibration in checks:
        if isinstance(calibration, dict) and calibration.get("driver_id"):
            calibrations.append((str(calibration["driver_id"]), calibration))
    for did, calibration in calibrations:
        unit = str(((drivers.get(did) or {}).get("unit") or "")).lower()
        if unit in FL.CALIBRATION_MAX_ABS_BIAS and not FL.calibration_is_plausible(calibration, unit):
            return True
    return False


def _public_cache_ready(read: dict) -> bool:
    """Only reuse cached public reads that are ready for investor display."""
    if not _has_validity_contract(read):
        return False
    audit = read.get("audit") or {}
    gate = audit.get("gate") or {}
    if gate.get("status") != "pass":
        return False
    polish = audit.get("polish") or ((audit.get("checks") or {}).get("polish") or {})
    if polish.get("grade") != "showcase":
        return False
    flags = audit.get("flags") or []
    if any(isinstance(f, dict) and f.get("severity") == "medium" for f in flags):
        return False
    if _has_impossible_forecast_calibration(read):
        return False
    return True


def _ensure_cache_table(conn) -> None:
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS driver_public_read_cache (
            symbol TEXT NOT NULL,
            region TEXT NOT NULL,
            version INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (symbol, region, version)
        )
    """))


def _fresh(updated_at: Any) -> bool:
    if not updated_at:
        return False
    try:
        if isinstance(updated_at, datetime):
            dt = updated_at
        else:
            dt = datetime.fromisoformat(str(updated_at).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() < _TTL_S
    except Exception:
        return False


def _load_persistent(conn, symbol: str, region: str, version: int) -> dict | None:
    try:
        _ensure_cache_table(conn)
        row = conn.execute(text("""
            SELECT payload_json, updated_at
            FROM driver_public_read_cache
            WHERE symbol = :s AND region = :r AND version = :v
            ORDER BY updated_at DESC
            LIMIT 1
        """), {"s": symbol.upper(), "r": region, "v": int(version)}).fetchone()
        if not row or not _fresh(row[1]):
            return None
        payload = json.loads(row[0] or "{}")
        if isinstance(payload, dict):
            payload = _payload(payload)
        if isinstance(payload, dict) and payload.get("ok") and _public_cache_ready(payload):
            return payload
        return None
    except Exception as e:
        log.debug("public_read cache load skipped for %s: %s", symbol, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def _align_structure_status(read: dict, row: dict) -> dict:
    """Persistent public cache is keyed by version, not by status.

    A showcase repair may cache the read while the structure is still draft, then
    admit the same version as active. Serve the current structure status so the
    public payload reflects what the gate admitted.
    """
    if not isinstance(read, dict) or not isinstance(row, dict):
        return read
    structure = dict(read.get("structure") or {})
    structure["version"] = row.get("version", structure.get("version"))
    structure["status"] = row.get("status", structure.get("status"))
    if row.get("archetype") and not structure.get("archetype"):
        structure["archetype"] = row.get("archetype")
    read["structure"] = structure
    return read


def store_public_read(out: dict, region: str = "us", *, conn=None) -> None:
    """Persist a sanitized public read for fast public pages.

    The caller may pass a user consultation; user-specific fields are stripped
    before storage.
    """
    if not out.get("ok") or not out.get("symbol"):
        return
    version = ((out.get("structure") or {}).get("version"))
    if version is None:
        return
    owns = conn is None
    if owns:
        from ...db import get_engine
        conn = get_engine().connect()
    try:
        _ensure_cache_table(conn)
        read = _payload(out)
        conn.execute(text("DELETE FROM driver_public_read_cache WHERE symbol = :s AND region = :r AND version = :v"),
                     {"s": str(out["symbol"]).upper(), "r": region, "v": int(version)})
        conn.execute(text("""
            INSERT INTO driver_public_read_cache (symbol, region, version, payload_json, updated_at)
            VALUES (:s, :r, :v, :p, CURRENT_TIMESTAMP)
        """), {"s": str(out["symbol"]).upper(), "r": region, "v": int(version), "p": json.dumps(read, default=str)})
        try:
            conn.commit()
        except Exception:
            pass
        _CACHE[f"{region}:{str(out['symbol']).upper()}"] = (time.time(), read)
    except Exception as e:
        log.debug("public_read cache store skipped for %s: %s", out.get("symbol"), e)
        try:
            conn.rollback()
        except Exception:
            pass
    finally:
        if owns:
            try:
                conn.close()
            except Exception:
                pass


def covered_names(region: str = "us") -> list[dict]:
    """Names with an active structure, with the date of their latest read."""
    from ...db import get_engine
    try:
        with get_engine().connect() as conn:
            # One row per name: its highest active version, and the date of its latest persisted read.
            rows = conn.execute(text(
                "SELECT s.symbol, MAX(s.version) AS version, MAX(s.archetype) AS archetype, "
                "(SELECT MAX(as_of) FROM driver_values v WHERE v.symbol = s.symbol AND v.region = s.region) AS as_of "
                "FROM company_driver_models s WHERE s.region = :r AND s.status = 'active' GROUP BY s.symbol, s.region ORDER BY s.symbol"),
                {"r": region}).fetchall()
    except Exception as e:
        log.warning("covered_names: %s", e)
        return []
    return [{"symbol": r[0], "version": r[1], "archetype": r[2], "as_of": str(r[3])[:10] if r[3] else None} for r in rows]


def _is_showcase_symbol(symbol: str) -> bool:
    try:
        from ...evals.research_universe import SHOWCASE
        return symbol.upper() in set(SHOWCASE)
    except Exception:
        return symbol.upper() in {"AAPL", "AMZN", "AVGO", "GOOGL", "META", "MSFT", "NVDA", "TSM", "UBER"}


def _repair_showcase_structure(conn, symbol: str, region: str) -> dict | None:
    """Showcase names should self-heal instead of staying dark on public pages.

    This path is deliberately narrow: only the demo/showcase universe may trigger
    on-demand authoring/activation from a public read.
    """
    if not _is_showcase_symbol(symbol):
        return None
    try:
        from .structure_author import ensure_structure
        from .store import latest_structure, set_status
        ensure_structure(symbol, region, conn=conn)
        row = latest_structure(conn, symbol, region, statuses=("active", "draft"))
        if not row:
            return None
        if row.get("status") == "active":
            return row
        identity = row.get("identity") or {}
        if identity.get("ok") is False:
            return row
        from .consultation import consult
        out = consult(symbol, region, conn=conn, persist=True, user_id=None, _sanitize_audit=False)
        gate = ((out.get("audit") or {}).get("gate") or {})
        if out.get("ok") and gate.get("status") == "pass":
            version = int(((out.get("structure") or {}).get("version")) or row["version"])
            set_status(conn, symbol, region, version, "active", "public_showcase_integrity_gate")
            return latest_structure(conn, symbol, region, statuses=("active", "draft"))
        return row
    except Exception as e:
        log.warning("showcase public read repair failed for %s: %s", symbol, e)
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def public_read(symbol: str, region: str = "us") -> dict:
    sym = symbol.upper()
    key = f"{region}:{sym}"
    hit = _CACHE.get(key)
    if hit and _MEMORY_TTL_S and time.time() - hit[0] < _MEMORY_TTL_S:
        if _public_cache_ready(hit[1]):
            return hit[1]
        _CACHE.pop(key, None)
    try:
        from .store import latest_structure
        from ...db import get_engine
        with get_engine().connect() as conn:
            row = latest_structure(conn, sym, region)
            if not row or row.get("status") != "active":
                row = _repair_showcase_structure(conn, sym, region) or row
        if not row or row.get("status") != "active":
            return {"ok": False, "symbol": sym, "reason": "no active structure"}
        with get_engine().connect() as conn:
            persisted = _load_persistent(conn, sym, region, int(row["version"]))
        if persisted:
            persisted = _align_structure_status(persisted, row)
            _CACHE[key] = (time.time(), persisted)
            return persisted
        from .consultation import consult
        # If no display-ready cached read exists, run the persisted consultation
        # path. That path owns deterministic integrity repair and updates the
        # public cache on success, preventing degraded payloads from lingering
        # behind a fresh-cache timestamp.
        out = consult(sym, region, persist=True, user_id=None)
        if not out.get("ok"):
            return {"ok": False, "symbol": sym, "reason": out.get("reason") or out.get("error") or "no read"}
        read = _payload(out)
        _CACHE[key] = (time.time(), read)
        try:
            store_public_read(read, region)
        except Exception:
            pass
        return read
    except Exception as e:
        log.exception("public_read(%s): %s", sym, e)
        return {"ok": False, "symbol": sym, "error": str(e)[:200]}
