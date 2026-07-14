# app/evals/v4_assumption_valuation.py
"""V4 assumption-to-price harness.

This is the typed bridge for the next desk architecture: an analyst pod authors
auditable assumptions, deterministic valuation tools price those assumptions,
and PIT scorecards decide which bridge survives. The first implementation is
pure and LLM-free so it can be tested before wiring live collection.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from ..engines.expectations import common


MODEL_VERSION = "assumption_priced_targets_v4_skeleton:v1"
OBJECT_TYPE = "price_quantiles"

SUPPORTED_METHODS = (
    "dcf",
    "residual_income",
    "comps",
    "sotp",
    "scenario_mixture",
    "street_implied",
)
SUPPORTED_DRIVERS = (
    "revenue_cagr",
    "eps_cagr",
    "fcf_margin",
    "ebit_margin",
    "terminal_growth",
    "terminal_multiple",
    "wacc",
    "share_count_change",
    # Schema v2 (2026-07-14): explicit multi-year operating paths. These let a
    # SOTA analyst author a real 5-year trajectory instead of a single scalar
    # CAGR the deterministic bridge has to re-inflate. All optional; pathless
    # packets keep pricing exactly as before via the scalar drivers above.
    "revenue_path",
    "ebit_margin_path",
    "fcf_margin_path",
    "share_count_path",
)

# Schema v2: which terminal/exit valuation an analyst intends for a scenario.
# Advisory only — the deterministic bridge maps these to method weights and is
# free to blend in a DCF anchor regardless.
SUPPORTED_EXIT_METHODS = (
    "dcf",
    "dcf_pathed",
    "ev_ebitda",
    "ev_sales",
    "eps",
    "pe",
    "comps",
)

# Schema v2: coarse guardrail flags a scenario can raise so the bridge can
# condition its sector formulas (e.g. relax the EV/Sales suppression for a
# genuine high-growth subscription name, or cap terminal margin at a cyclical
# peak) instead of inferring intent from noisy deltas.
SUPPORTED_GUARDRAIL_FLAGS = (
    "high_growth_subscription",
    "margin_at_risk",
    "cyclical_peak",
    "capital_intensive",
    "regulated",
)

# Keys the analyst may attach to a scenario beyond name/probability/price. The
# collector preserves these so the operating bridge can read them.
SCENARIO_OPTIONAL_KEYS = (
    "exit_method",
    "guardrail_flags",
    "drivers",
    # Schema v3 (2026-07-14): per-segment sum-of-parts operating models. For a
    # multi-segment company the analyst can author one operating path PER
    # segment (Search vs Cloud vs YouTube) instead of one blended company path,
    # and the deterministic bridge prices each segment independently and sums.
    "segments",
)

# Schema v3: a per-segment operating model. All fields optional except name;
# absent paths fall back to the consolidated scenario drivers so a partially
# authored SOTP still prices.
SEGMENT_KEYS = (
    "name",
    "revenue_share",
    "revenue_path",
    "ebit_margin_path",
    "fcf_margin_path",
    "terminal_growth",
    "terminal_multiple",
    "exit_method",
)

REQUIRED_PACKET_KEYS = (
    "symbol",
    "anchor",
    "horizon_days",
    "drivers",
    "method_weights",
    "scenarios",
    "substrate_vintages",
    "evidence_refs",
)


def _safe_float(value: Any) -> float | None:
    try:
        if value is None:
            return None
        out = float(value)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _json_dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _json_load(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(str(value))
    except Exception:
        return value


def stable_packet_hash(packet: dict[str, Any]) -> str:
    """Stable hash for idempotent packet audit rows."""
    return hashlib.sha256(_json_dump(packet).encode("utf-8")).hexdigest()


def _positive_weight_items(values: dict[str, Any] | None,
                           allowed: tuple[str, ...]) -> list[tuple[str, float]]:
    if not isinstance(values, dict):
        return []
    out = []
    for key, value in values.items():
        if key not in allowed:
            continue
        weight = _safe_float(value)
        if weight is not None and weight > 0:
            out.append((key, weight))
    return out


def normalize_method_weights(weights: dict[str, Any] | None) -> dict[str, float]:
    """Normalize whitelisted method weights; invalid/zero weights are dropped."""
    items = _positive_weight_items(weights, SUPPORTED_METHODS)
    total = sum(weight for _, weight in items)
    if total <= 0:
        return {}
    return {method: weight / total for method, weight in items}


def normalize_probabilities(scenarios: list[dict[str, Any]]) -> list[dict[str, Any]]:
    weighted = []
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        probability = _safe_float(scenario.get("probability"))
        if probability is None or probability <= 0:
            continue
        weighted.append({**scenario, "probability": probability})
    total = sum(float(s["probability"]) for s in weighted)
    if total <= 0:
        return []
    return [{**s, "probability": float(s["probability"]) / total} for s in weighted]


def coerce_path(value: Any, *, kind: str = "growth", max_years: int = 5,
                lo: float | None = None, hi: float | None = None) -> list[float] | None:
    """Normalize an authored per-year path into a clean list of floats.

    ``kind='growth'`` treats entries as YoY rates (a >150% magnitude is read as
    a percent and divided by 100); ``kind='level'`` treats entries as absolute
    ratios (margins). Returns ``None`` when the value is not a usable path so
    callers can fall back to scalar drivers. Non-finite / non-numeric entries
    are dropped rather than aborting the whole path.
    """
    if not isinstance(value, (list, tuple)):
        return None
    if kind == "growth":
        default_lo, default_hi = -0.90, 3.00
    else:
        default_lo, default_hi = -0.50, 0.95
    lo = default_lo if lo is None else lo
    hi = default_hi if hi is None else hi
    out: list[float] = []
    for entry in list(value)[:max_years]:
        num = _safe_float(entry)
        if num is None:
            continue
        if abs(num) > 1.5:
            num /= 100.0
        out.append(max(lo, min(hi, num)))
    return out or None


def normalize_exit_method(value: Any) -> str | None:
    """Return a whitelisted exit-method string or None."""
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    return key if key in SUPPORTED_EXIT_METHODS else None


def normalize_guardrail_flags(value: Any) -> dict[str, bool]:
    """Return only whitelisted, truthy-typed guardrail flags."""
    if not isinstance(value, dict):
        return {}
    out: dict[str, bool] = {}
    for flag, raw in value.items():
        if flag in SUPPORTED_GUARDRAIL_FLAGS:
            out[flag] = bool(raw)
    return out


def normalize_segments(value: Any, *, max_segments: int = 8) -> list[dict[str, Any]]:
    """Normalize an authored per-segment sum-of-parts operating model.

    Each entry keeps only whitelisted keys; paths are coerced; a segment
    without a usable name is dropped. Returns [] when no segment carries a
    name, so the bridge cleanly falls back to the consolidated model.
    """
    if isinstance(value, dict):
        value = [{"name": k, **(v if isinstance(v, dict) else {})}
                 for k, v in value.items()]
    if not isinstance(value, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in value[:max_segments]:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or raw.get("segment") or "").strip()
        if not name:
            continue
        seg: dict[str, Any] = {"name": name[:80]}
        share = _safe_float(raw.get("revenue_share"))
        if share is not None and share > 0:
            seg["revenue_share"] = share if share <= 1.0 else share / 100.0
        rev_path = coerce_path(raw.get("revenue_path"), kind="growth", lo=-0.60, hi=1.00)
        if rev_path:
            seg["revenue_path"] = rev_path
        ebit_path = coerce_path(raw.get("ebit_margin_path"), kind="level",
                                lo=-0.30, hi=0.80)
        if ebit_path:
            seg["ebit_margin_path"] = ebit_path
        fcf_path = coerce_path(raw.get("fcf_margin_path"), kind="level",
                               lo=-0.20, hi=0.60)
        if fcf_path:
            seg["fcf_margin_path"] = fcf_path
        tg = _safe_float(raw.get("terminal_growth"))
        if tg is not None:
            seg["terminal_growth"] = tg if abs(tg) <= 1.5 else tg / 100.0
        tm = _safe_float(raw.get("terminal_multiple"))
        if tm is not None and tm > 0:
            seg["terminal_multiple"] = tm
        exit_method = normalize_exit_method(raw.get("exit_method"))
        if exit_method:
            seg["exit_method"] = exit_method
        out.append(seg)
    return out


def validate_assumption_packet(packet: dict[str, Any] | None) -> dict[str, Any]:
    """Return validation errors for the analyst-pod assumption packet contract."""
    errors: list[str] = []
    if not isinstance(packet, dict):
        return {"ok": False, "errors": ["packet_not_dict"]}

    for key in REQUIRED_PACKET_KEYS:
        if key not in packet:
            errors.append(f"missing_{key}")

    horizon = _safe_float(packet.get("horizon_days"))
    if horizon is None or horizon <= 0:
        errors.append("invalid_horizon_days")

    drivers = packet.get("drivers")
    if not isinstance(drivers, dict) or not drivers:
        errors.append("missing_drivers")
    elif not any(k in SUPPORTED_DRIVERS for k in drivers):
        errors.append("no_supported_drivers")

    if not normalize_method_weights(packet.get("method_weights")):
        errors.append("no_supported_method_weights")

    scenarios = normalize_probabilities(packet.get("scenarios") or [])
    if not scenarios:
        errors.append("no_positive_probability_scenarios")

    substrate = packet.get("substrate_vintages")
    if not isinstance(substrate, dict) or not substrate:
        errors.append("missing_substrate_vintages")

    evidence = packet.get("evidence_refs")
    if not isinstance(evidence, list) or not evidence:
        errors.append("missing_evidence_refs")

    return {"ok": not errors, "errors": errors}


def street_implied_return_from_target(
    spot: float | None,
    target: float | None,
    horizon_days: int | float = 365,
    *,
    target_horizon_days: int | float = 365,
) -> float | None:
    """Convert a price target into same-horizon implied return.

    Sell-side targets are usually 12-month targets. For shorter PIT horizons we
    scale the 12-month return linearly, matching the scorecard's current Street
    target comparator.
    """
    s = _safe_float(spot)
    t = _safe_float(target)
    horizon = _safe_float(horizon_days)
    target_horizon = _safe_float(target_horizon_days)
    if s in (None, 0) or t is None or horizon is None or target_horizon in (None, 0):
        return None
    return (t / s - 1.0) * horizon / target_horizon


def _scenario_method_price(
    scenario: dict[str, Any],
    method_weights: dict[str, float],
    *,
    prefer_method_prices: bool = False,
    fallback_to_direct: bool = True,
) -> float | None:
    direct = _safe_float(scenario.get("price"))
    if direct is not None and not prefer_method_prices:
        return direct

    by_method = scenario.get("price_by_method")
    if not isinstance(by_method, dict):
        return direct if fallback_to_direct else None

    weighted = []
    for method, weight in method_weights.items():
        price = _safe_float(by_method.get(method))
        if price is not None and price > 0:
            weighted.append((price, weight))
    denom = sum(weight for _, weight in weighted)
    if denom > 0:
        return sum(price * weight for price, weight in weighted) / denom
    return direct if fallback_to_direct else None


def _weighted_quantile(points: list[tuple[float, float]], q: float) -> float | None:
    if not points:
        return None
    threshold = max(0.0, min(1.0, q))
    cumulative = 0.0
    for price, probability in sorted(points, key=lambda x: x[0]):
        cumulative += probability
        if cumulative >= threshold:
            return price
    return sorted(points, key=lambda x: x[0])[-1][0]


def price_assumption_packet(
    packet: dict[str, Any],
    *,
    spot: float,
    street_target: float | None = None,
    method_weights_override: dict[str, Any] | None = None,
    prefer_method_prices: bool = False,
    fallback_to_direct: bool = True,
) -> dict[str, Any]:
    """Deterministically price an analyst packet's scenario/method assumptions."""
    validation = validate_assumption_packet(packet)
    if not validation["ok"]:
        return {"ok": False, "model_version": MODEL_VERSION, **validation}

    weights = normalize_method_weights(
        method_weights_override if method_weights_override is not None
        else packet.get("method_weights")
    )
    scenarios = normalize_probabilities(packet.get("scenarios") or [])
    priced_scenarios = []
    points = []
    for scenario in scenarios:
        price = _scenario_method_price(
            scenario,
            weights,
            prefer_method_prices=prefer_method_prices,
            fallback_to_direct=fallback_to_direct,
        )
        if price is None or price <= 0:
            continue
        probability = float(scenario["probability"])
        priced_scenarios.append({
            "name": str(scenario.get("name") or f"scenario_{len(priced_scenarios) + 1}"),
            "probability": probability,
            "price": price,
        })
        points.append((price, probability))

    if not points:
        return {
            "ok": False,
            "model_version": MODEL_VERSION,
            "errors": ["no_priceable_scenarios"],
        }

    mean_price = sum(price * probability for price, probability in points)
    quantiles = {
        "p10": _weighted_quantile(points, 0.10),
        "p50": _weighted_quantile(points, 0.50),
        "p90": _weighted_quantile(points, 0.90),
    }
    p50 = quantiles["p50"]
    implied_return = None if spot == 0 or p50 is None else p50 / float(spot) - 1.0

    return {
        "ok": True,
        "model_version": MODEL_VERSION,
        "symbol": str(packet.get("symbol") or "").upper(),
        "anchor": str(packet.get("anchor") or "")[:10],
        "horizon_days": int(float(packet.get("horizon_days"))),
        "spot": float(spot),
        "quantiles": quantiles,
        "mean_price": mean_price,
        "implied_return": implied_return,
        "method_weights": weights,
        "method_pricing_policy": {
            "method_weights_override": (
                normalize_method_weights(method_weights_override)
                if method_weights_override is not None else None
            ),
            "prefer_method_prices": bool(prefer_method_prices),
            "fallback_to_direct": bool(fallback_to_direct),
        },
        "priced_scenarios": priced_scenarios,
        "drivers": {
            k: v for k, v in (packet.get("drivers") or {}).items()
            if k in SUPPORTED_DRIVERS
        },
        "substrate_vintages": packet.get("substrate_vintages") or {},
        "evidence_refs": packet.get("evidence_refs") or [],
        "street_implied_return": street_implied_return_from_target(
            spot, street_target, packet.get("horizon_days", 365)),
    }


def price_quantile_payload(*, packet: dict[str, Any], priced: dict[str, Any],
                           packet_hash: str | None = None,
                           model_version: str = MODEL_VERSION) -> dict[str, Any]:
    """Build the immutable forecast_ledger payload for a priced V4 packet."""
    ph = packet_hash or stable_packet_hash(packet)
    return {
        "quantiles": priced.get("quantiles") or {},
        "basis": "v4_assumption_priced_target",
        "model_version": model_version,
        "packet_hash": ph,
        "drivers": priced.get("drivers") or {},
        "method_weights": priced.get("method_weights") or {},
        "priced_scenarios": priced.get("priced_scenarios") or [],
        "mean_price": priced.get("mean_price"),
        "implied_return": priced.get("implied_return"),
        "street_implied_return": priced.get("street_implied_return"),
        "substrate_vintages": priced.get("substrate_vintages") or {},
        "evidence_refs": priced.get("evidence_refs") or [],
        "source": "v4_assumption_valuation.price_assumption_packet",
        "ship_dark": True,
        "does_not_affect_price": True,
    }


def upsert_assumption_packet(conn, *, packet: dict[str, Any],
                             priced: dict[str, Any] | None = None,
                             region: str = "us",
                             model_version: str = MODEL_VERSION,
                             source_model_version: str | None = None,
                             status: str | None = None,
                             errors: list[str] | None = None,
                             packet_hash: str | None = None) -> dict[str, Any]:
    """Persist the authored packet and deterministic pricing result for audit."""
    ph = packet_hash or stable_packet_hash(packet)
    validation = validate_assumption_packet(packet)
    row_status = status or ("priced" if (priced or {}).get("ok") else "invalid")
    row_errors = errors if errors is not None else list(validation.get("errors") or [])
    params = {
        "symbol": str(packet.get("symbol") or "").upper(),
        "region": str(region or "us").lower(),
        "anchor_date": str(packet.get("anchor") or "")[:10],
        "horizon_days": int(float(packet.get("horizon_days") or 0)),
        "model_version": model_version,
        "source_model_version": source_model_version,
        "packet_hash": ph,
        "packet_json": _json_dump(packet),
        "priced_json": _json_dump(priced) if priced is not None else None,
        "status": row_status,
        "errors_json": _json_dump(row_errors),
    }
    existing = conn.execute(text("""
        SELECT id
          FROM v4_assumption_packets
         WHERE symbol=:symbol
           AND region=:region
           AND anchor_date=:anchor_date
           AND horizon_days=:horizon_days
           AND model_version=:model_version
           AND packet_hash=:packet_hash
         LIMIT 1
    """), params).first()
    if existing:
        conn.execute(text("""
            UPDATE v4_assumption_packets
               SET source_model_version=:source_model_version,
                   packet_json=:packet_json,
                   priced_json=:priced_json,
                   status=:status,
                   errors_json=:errors_json
             WHERE id=:id
        """), {**params, "id": int(existing[0])})
        row_id = int(existing[0])
        written = False
    else:
        conn.execute(text("""
            INSERT INTO v4_assumption_packets
              (symbol, region, anchor_date, horizon_days, model_version,
               source_model_version, packet_hash, packet_json, priced_json,
               status, errors_json)
            VALUES
              (:symbol, :region, :anchor_date, :horizon_days, :model_version,
               :source_model_version, :packet_hash, :packet_json, :priced_json,
               :status, :errors_json)
        """), params)
        row = conn.execute(text("""
            SELECT id
              FROM v4_assumption_packets
             WHERE symbol=:symbol
               AND region=:region
               AND anchor_date=:anchor_date
               AND horizon_days=:horizon_days
               AND model_version=:model_version
               AND packet_hash=:packet_hash
             LIMIT 1
        """), params).first()
        row_id = int(row[0]) if row else 0
        written = True
    return {
        "id": row_id,
        "written": written,
        "packet_hash": ph,
        "status": row_status,
        "errors": row_errors,
    }


def journal_assumption_priced_target(
    conn,
    packet: dict[str, Any],
    *,
    spot: float,
    region: str = "us",
    street_target: float | None = None,
    model_version: str = MODEL_VERSION,
    source_model_version: str | None = None,
    run_ts: Any | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Price a V4 packet and journal audit + scoreable price_quantiles rows."""
    priced = price_assumption_packet(packet, spot=spot, street_target=street_target)
    ph = stable_packet_hash(packet)
    if not priced.get("ok"):
        if not dry_run:
            with conn.begin_nested():
                packet_row = upsert_assumption_packet(
                    conn,
                    packet=packet,
                    priced=priced,
                    region=region,
                    model_version=model_version,
                    source_model_version=source_model_version,
                    status="invalid",
                    errors=list(priced.get("errors") or []),
                    packet_hash=ph,
                )
        else:
            packet_row = {"id": None, "written": False, "packet_hash": ph}
        return {
            "ok": False,
            "model_version": model_version,
            "packet_hash": ph,
            "packet": packet_row,
            "ledger_written": False,
            "errors": list(priced.get("errors") or []),
        }

    run_dt = common._to_dt(run_ts or packet.get("anchor"))
    if run_dt is None:
        return {
            "ok": False,
            "model_version": model_version,
            "packet_hash": ph,
            "ledger_written": False,
            "errors": ["invalid_run_ts"],
        }

    payload = price_quantile_payload(
        packet=packet, priced=priced, packet_hash=ph, model_version=model_version)
    horizon = int(priced["horizon_days"])
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "model_version": model_version,
            "object_type": OBJECT_TYPE,
            "packet_hash": ph,
            "packet": {"id": None, "written": False, "packet_hash": ph},
            "ledger_written": True,
            "priced": priced,
            "payload": payload,
        }

    with conn.begin_nested():
        packet_row = upsert_assumption_packet(
            conn,
            packet=packet,
            priced=priced,
            region=region,
            model_version=model_version,
            source_model_version=source_model_version,
            status="priced",
            packet_hash=ph,
        )

    ledger_written = False
    with conn.begin_nested():
        if not common.ledger_row_exists(
            conn,
            symbol=priced["symbol"],
            region=region,
            model_version=model_version,
            object_type=OBJECT_TYPE,
            horizon_days=horizon,
            since=common._day_start(run_dt),
        ):
            snap = common.consensus_snapshot(conn, priced["symbol"], region, run_dt)
            ledger_written = common.insert_ledger_row(
                conn,
                symbol=priced["symbol"],
                region=region,
                run_ts=run_dt,
                model_version=model_version,
                object_type=OBJECT_TYPE,
                payload=payload,
                horizon_days=horizon,
                resolve_at=run_dt + timedelta(days=horizon),
                consensus_snapshot_json=snap or None,
                spot_at_publish=float(spot),
            )

    return {
        "ok": True,
        "dry_run": False,
        "model_version": model_version,
        "object_type": OBJECT_TYPE,
        "packet_hash": ph,
        "packet": packet_row,
        "ledger_written": ledger_written,
        "priced": priced,
        "payload": payload,
    }
