from __future__ import annotations

"""
LLM usage ledger — the single source of truth for Anthropic spend.

Every synchronous ``messages.create`` call is intercepted by a one-time
monkeypatch (``install_llm_usage_tracking``) installed at process startup, and
each call records a row in ``llm_usage`` with token counts, an estimated cost,
and the inferred calling feature. Streaming chat (async ``messages.stream``)
bypasses the sync patch, so the advisor route records those explicitly via
``record_usage``.

This closes the "untracked spend" gap: Lead Analyst verdict runs were costed in
``analyst_research.checklist_json.llm_usage``, but the autonomous pipeline jobs
(Haiku extraction, ETF verdicts, narrative generators, news classify), the
research planner, and chat were invisible. Now ``SELECT feature,
sum(estimated_cost_usd) FROM llm_usage`` gives the full breakdown.

Everything here is defensive: recording never raises, and the monkeypatch falls
back to the original method on any error so it can never break an LLM call.
"""

import inspect
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from ..db import get_engine

log = logging.getLogger(__name__)

LLM_USAGE_TRACKING_ENABLED = os.getenv("LLM_USAGE_TRACKING_ENABLED", "1").lower() in ("1", "true", "yes")

# model key -> per-1M-token prices: input / output / cache_read / cache_creation.
# Mirrors openai_llm._PRICE_PER_MTOK; kept self-contained to avoid importing the
# heavy agentic module at startup.
_PRICE_PER_MTOK: dict[str, dict[str, float]] = {
    # Anthropic Opus 4.8 repriced from the older Opus 4.x $15/$75 tier to
    # $5/$25 input/output. Keep older Opus ids at their historical prices for
    # attribution of rows already logged under those snapshots.
    "claude-opus-4-8":          {"input": 5.00,  "output": 25.00, "cache_read": 0.50, "cache_creation": 6.25},
    "claude-opus-4-7":          {"input": 15.00, "output": 75.00, "cache_read": 1.50, "cache_creation": 18.75},
    "claude-sonnet-4-20250514": {"input": 3.00,  "output": 15.00, "cache_read": 0.30, "cache_creation": 3.75},
    "claude-sonnet-4-6":        {"input": 3.00,  "output": 15.00, "cache_read": 0.30, "cache_creation": 3.75},
    "claude-haiku-4-5":         {"input": 1.00,  "output": 5.00,  "cache_read": 0.10, "cache_creation": 1.25},
    "claude-haiku-3-5":         {"input": 0.80,  "output": 4.00,  "cache_read": 0.08, "cache_creation": 1.00},
}
# Family fallbacks for unrecognized exact model ids (prices drift / new snapshots).
#
# claude-opus-5 and claude-sonnet-5 deliberately have NO exact entry: their real
# per-token prices are not confirmed here, and inventing numbers that LOOK verified
# is worse than routing through the family tier. "opus" and "sonnet" both substring-
# match the 5-series ids, so cost is estimated at the 4.x tier and raw token counts
# are still recorded for re-pricing. Add exact rows once the published prices are
# known — until then, treat 5-series cost reporting as approximate.
_FAMILY_PRICE: dict[str, dict[str, float]] = {
    "opus":   _PRICE_PER_MTOK["claude-opus-4-8"],
    "sonnet": _PRICE_PER_MTOK["claude-sonnet-4-6"],
    "haiku":  _PRICE_PER_MTOK["claude-haiku-4-5"],
}

# Model ids that must never be a live default again. claude-sonnet-4-20250514 is
# 404 at the API and past end-of-life; it survives in _PRICE_PER_MTOK only to price
# rows already logged under it. Enforced by tests/test_model_defaults.py.
RETIRED_MODEL_IDS: frozenset[str] = frozenset({"claude-sonnet-4-20250514"})


def _prices_for(model: str | None) -> dict[str, float]:
    if model:
        exact = _PRICE_PER_MTOK.get(model)
        if exact:
            return exact
        ml = model.lower()
        for fam, px in _FAMILY_PRICE.items():
            if fam in ml:
                return px
    # Unknown — default to Sonnet (mid-tier) so we neither wildly over- nor
    # under-report. The raw token counts are still recorded for re-pricing.
    return _FAMILY_PRICE["sonnet"]


def estimate_cost_usd(usage: dict[str, int], model: str | None) -> float:
    """$ estimate from a token-usage dict. Never raises."""
    try:
        px = _prices_for(model)
        return round(
            usage.get("input_tokens", 0) * px["input"] / 1_000_000
            + usage.get("output_tokens", 0) * px["output"] / 1_000_000
            + usage.get("cache_read_tokens", 0) * px["cache_read"] / 1_000_000
            + usage.get("cache_creation_tokens", 0) * px["cache_creation"] / 1_000_000,
            6,
        )
    except Exception:
        return 0.0


def _usage_to_dict(usage: Any) -> dict[str, int]:
    """Normalize an anthropic Usage object (or dict) to our column names."""
    def _g(name: str) -> int:
        if isinstance(usage, dict):
            return int(usage.get(name, 0) or 0)
        return int(getattr(usage, name, 0) or 0)
    return {
        "input_tokens": _g("input_tokens"),
        "output_tokens": _g("output_tokens"),
        "cache_read_tokens": _g("cache_read_input_tokens"),
        "cache_creation_tokens": _g("cache_creation_input_tokens"),
    }


def _infer_feature() -> str:
    """Walk the call stack and attribute the call to the responsible engine/route.
    Skips this module + the integrations layer so the LA loop is attributed to
    ``lead_analyst`` rather than ``openai_llm``. Never raises."""
    try:
        for fr in inspect.stack()[2:]:
            fn = fr.filename.replace("\\", "/")
            if "/app/engines/" in fn:
                return os.path.basename(fn)[:-3] + "." + fr.function
            if "/app/routes/" in fn:
                return os.path.basename(fn)[:-3] + "." + fr.function
        # No engine/route frame — fall back to the nearest non-integration module.
        for fr in inspect.stack()[2:]:
            fn = fr.filename.replace("\\", "/")
            if "/app/integrations/" in fn or fn.endswith("llm_usage.py"):
                continue
            return os.path.basename(fn)[:-3] + "." + fr.function
    except Exception:
        pass
    return "unknown"


def record_usage(
    model: str | None,
    usage: Any,
    *,
    feature: str | None = None,
    symbol: str | None = None,
    meta: dict | None = None,
    provider: str | None = None,
    use_case: str | None = None,
    tier: str | None = None,
    resolved_model: str | None = None,
    fallback_used: bool = False,
) -> None:
    """Append one row to ``llm_usage``. Never raises."""
    if not LLM_USAGE_TRACKING_ENABLED:
        return
    try:
        u = _usage_to_dict(usage)
        if not any(u.values()):
            return  # nothing to record
        cost = estimate_cost_usd(u, model)
        feat = feature or _infer_feature()
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("""
                INSERT INTO llm_usage
                  (ts, feature, model, symbol, input_tokens, output_tokens,
                   cache_read_tokens, cache_creation_tokens, estimated_cost_usd,
                   meta_json, provider, use_case, tier, resolved_model, fallback_used)
                VALUES
                  (:ts, :feat, :model, :sym, :it, :ot, :crt, :cct, :cost,
                   :meta, :provider, :use_case, :tier, :resolved_model, :fallback_used)
            """), {
                "ts": datetime.now(timezone.utc),
                "feat": feat, "model": model, "sym": (symbol or None),
                "it": u["input_tokens"], "ot": u["output_tokens"],
                "crt": u["cache_read_tokens"], "cct": u["cache_creation_tokens"],
                "cost": cost,
                "meta": json.dumps(meta) if meta else None,
                "provider": provider,
                "use_case": use_case,
                "tier": tier,
                "resolved_model": resolved_model or model,
                "fallback_used": bool(fallback_used),
            })
            conn.commit()
    except Exception as e:
        log.debug("record_usage failed (non-fatal): %s", e)


_INSTALLED = False


def install_llm_usage_tracking() -> bool:
    """Monkeypatch the Anthropic SDK's sync ``Messages.create`` so every call is
    recorded. Idempotent + defensive: on any failure it leaves the SDK untouched.
    Returns True if the patch is active. Call once per process at startup."""
    global _INSTALLED
    if _INSTALLED or not LLM_USAGE_TRACKING_ENABLED:
        return _INSTALLED
    try:
        from anthropic.resources.messages import Messages
        if getattr(Messages.create, "_llm_usage_wrapped", False):
            _INSTALLED = True
            return True
        _orig = Messages.create

        def _wrapped(self, *args, **kwargs):
            result = _orig(self, *args, **kwargs)
            try:
                # Streaming returns an iterator with no aggregate usage — skip
                # (the advisor route records chat usage explicitly).
                if not kwargs.get("stream"):
                    usage = getattr(result, "usage", None)
                    if usage is not None:
                        model = kwargs.get("model") or getattr(result, "model", None)
                        provider = "anthropic" if str(model or "").startswith("claude-") else None
                        record_usage(model, usage, feature=_infer_feature(), provider=provider, resolved_model=model)
            except Exception:
                pass
            return result

        _wrapped._llm_usage_wrapped = True  # type: ignore[attr-defined]
        _wrapped.__wrapped__ = _orig        # type: ignore[attr-defined]
        Messages.create = _wrapped          # type: ignore[assignment]
        _INSTALLED = True
        log.info("llm_usage: messages.create instrumentation installed")
        return True
    except Exception as e:
        log.warning("llm_usage: failed to install instrumentation: %s", e)
        return False


def ensure_tracking_for_standalone_run(label: str = "") -> bool:
    """Install the usage ledger from a standalone `python -m scripts.X` entry point.

    `install_llm_usage_tracking` is a startup monkeypatch applied by main.py, so
    anything run as its own process bypasses it and spends invisibly. That is
    worse than having no meter: `SELECT sum(estimated_cost_usd) FROM llm_usage`
    returned ZERO through a batch really spending ~$0.10/symbol, and the zero was
    read as "nothing spent" rather than "meter unplugged".

    One helper rather than a copy-pasted try/except per script, so every entry
    point gets the same three properties:
      * installs the patch;
      * SAYS whether it succeeded — a zero in llm_usage cannot be read correctly
        without knowing whether the meter was attached;
      * never lets an observability failure block a paid run.

    KNOWN LIMIT, stated because a partial meter reads like a complete one: the
    patch wraps the Anthropic SDK's sync `Messages.create` only. OpenAI calls
    (`_call_openai` — the XE cross-family seat, and the OpenAI fallback path) are
    NOT captured, so a run using those seats under-reports rather than reading
    zero. Streaming calls are also skipped; the advisor route records those itself.
    """
    tag = f" ({label})" if label else ""
    try:
        ok = install_llm_usage_tracking()
        print(f"llm usage tracking installed{tag}: {ok}"
              f"{'' if ok else ' — spend will be UNRECORDED'}")
        return bool(ok)
    except Exception as e:  # observability must not stop a paid job it only watches
        print(f"llm usage tracking UNAVAILABLE{tag} ({e}) — spend will be unrecorded")
        return False


def summarize_spend(hours: int = 24) -> dict:
    """Cost breakdown by feature over the last ``hours``. Never raises."""
    try:
        from datetime import timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        eng = get_engine()
        with eng.connect() as conn:
            rows = conn.execute(text("""
                SELECT feature, model, provider, use_case, tier, COUNT(*) AS calls,
                       SUM(estimated_cost_usd) AS cost,
                       SUM(input_tokens + output_tokens + cache_read_tokens
                           + cache_creation_tokens) AS tokens
                FROM llm_usage
                WHERE ts > :cutoff
                GROUP BY feature, model, provider, use_case, tier
                ORDER BY cost DESC
            """), {"cutoff": cutoff}).mappings().all()
        total = round(sum(float(r["cost"] or 0) for r in rows), 4)
        return {"ok": True, "hours": hours, "total_usd": total,
                "rows": [dict(r) for r in rows]}
    except Exception as e:
        log.warning("summarize_spend failed: %s", e)
        return {"ok": False, "error": str(e)}
