# app/integrations/openai_llm.py
from __future__ import annotations

import json
import requests
from typing import Any

from ..core.config import settings


class LLMError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Provider detection
# ---------------------------------------------------------------------------

def _is_claude(model: str) -> bool:
    return model.startswith("claude-")


# ---------------------------------------------------------------------------
# Schema hint → Anthropic tool definition
# ---------------------------------------------------------------------------

def _schema_hint_to_tool(schema_hint: dict[str, Any]) -> dict:
    """Convert a schema_hint dict → Anthropic tool definition for structured output.

    All top-level fields are marked `required` — Anthropic tool_use treats
    omitted fields as valid when no `required` list is set, which causes
    models (especially Haiku) to skip complex fields under token pressure.
    If a caller wants optional fields, use a sentinel like `null` in the
    hint description and handle it in the caller's normalizer.

    Array hints may describe item shape in the hint string. If the hint
    text contains `{...}` (e.g. "list of {title, description, severity}"),
    the array is typed as `array-of-object` with `additionalProperties:
    true` so the model can return rich objects. Plain lists ("list of
    str") stay as `array-of-string`.
    """
    properties: dict[str, Any] = {}
    for key, hint in schema_hint.items():
        s = str(hint).lower()
        # IMPORTANT: check object/list/dict BEFORE the number/int/bool substring
        # matches, because object descriptions typically mention "float" inside
        # (e.g. "object with base (float), bull (float)") and would otherwise
        # be mis-classified as a scalar number.
        if isinstance(hint, dict) or s.startswith("object") or " object " in f" {s} ":
            prop = {"type": "object", "description": str(hint)}
        elif isinstance(hint, list) or s.startswith("[") or "list" in s or "array" in s:
            # Array hints with a `{...}` sub-structure indicate
            # array-of-object (e.g. "list of {topic, concern, response}").
            # Without object typing Anthropic's tool_use defaults to
            # array-of-string and the model silently drops the field
            # rather than fit complex content into strings.
            if "{" in s and "}" in s:
                prop = {
                    "type": "array",
                    "items": {"type": "object", "additionalProperties": True},
                    "description": str(hint),
                }
            else:
                prop = {"type": "array", "items": {"type": "string"}, "description": str(hint)}
        elif "float" in s or "0-1" in s or "0..1" in s or (
            ".." in s and any(c.isdigit() for c in s)
        ):
            prop = {"type": "number", "description": str(hint)}
        elif "int" in s and "list" not in s and "[" not in s:
            prop = {"type": "integer", "description": str(hint)}
        elif "bool" in s:
            prop = {"type": "boolean", "description": str(hint)}
        else:
            prop = {"type": "string", "description": str(hint)}
        properties[key] = prop
    return {
        "name": "json_result",
        "description": "Return the structured JSON result",
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties.keys()),
        },
    }


# ---------------------------------------------------------------------------
# Claude path — tool_use for guaranteed structured output (MCP improvement 1)
# ---------------------------------------------------------------------------

def _call_claude(system: str, user: str, schema_hint: dict[str, Any], model: str) -> dict[str, Any]:
    """Call Claude via Anthropic SDK with tool_use for guaranteed structured output."""
    if not settings.ANTHROPIC_API_KEY:
        raise LLMError("ANTHROPIC_API_KEY not set")
    import anthropic
    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    tool = (
        _schema_hint_to_tool(schema_hint)
        if schema_hint
        else {
            "name": "json_result",
            "description": "Return the JSON result",
            "input_schema": {"type": "object", "properties": {}},
        }
    )
    # Bumped to 8192 because multi-field structured extractions (e.g.
    # transcript_extraction with 5 object/list fields, risk_factors_engine
    # with 6 array-of-object categories) can exceed 4096 tokens and get
    # truncated mid-JSON by the tool_use serializer.
    response = client.messages.create(
        model=model,
        max_tokens=8192,
        system=system,
        tools=[tool],
        tool_choice={"type": "tool", "name": "json_result"},
        messages=[{"role": "user", "content": user}],
    )
    for block in response.content:
        if block.type == "tool_use":
            return dict(block.input)
    raise LLMError("Claude returned no tool_use block")


# ---------------------------------------------------------------------------
# OpenAI path — original HTTP implementation
# ---------------------------------------------------------------------------

def _call_openai(system: str, user: str, schema_hint: dict[str, Any], model: str) -> dict[str, Any]:
    """Call OpenAI Chat Completions and parse JSON from response."""
    if not settings.OPENAI_API_KEY:
        raise LLMError("OPENAI_API_KEY not set")
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
        "Content-Type": "application/json",
    }
    prompt = (
        "Return ONLY valid JSON.\n"
        "JSON schema hint:\n"
        f"{json.dumps(schema_hint, indent=2)}\n\n"
        f"{user}"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
    }
    r = requests.post(url, headers=headers, json=payload, timeout=30)
    if r.status_code >= 400:
        raise LLMError(f"OpenAI error {r.status_code}: {r.text[:500]}")
    content = r.json()["choices"][0]["message"]["content"]
    try:
        return json.loads(content)
    except Exception:
        # Salvage first JSON block if model returns extra text
        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end > start:
            return json.loads(content[start : end + 1])
        raise


# ---------------------------------------------------------------------------
# Claude agentic loop — multi-turn tool_use with result feedback
# ---------------------------------------------------------------------------

import logging as _logging

_agentic_log = _logging.getLogger("openai_llm.agentic")


def call_claude_agentic(
    system: str,
    initial_message: str,
    tools: list[dict[str, Any]],
    tool_executor: Any,  # Callable[[str, dict], dict]
    max_iterations: int = 7,
    terminal_tool: str = "finalize_report",
    model: str | None = None,
) -> dict[str, Any]:
    """
    Multi-turn Claude tool_use loop for agentic workflows.

    The LLM receives tools, calls them, gets results back, and iterates
    until it calls the terminal tool or hits max_iterations.

    Args:
        system: System prompt
        initial_message: First user message (e.g., quant briefing + evidence)
        tools: Anthropic-format tool definitions
        tool_executor: callable(tool_name, tool_input) → dict result
        max_iterations: Safety cap on loop iterations
        terminal_tool: Name of the tool that ends the loop
        model: Model override (defaults to settings.ADVISOR_MODEL)

    Returns:
        The input dict from the terminal tool call, or a fallback verdict
        if max iterations reached.
    """
    if not settings.ANTHROPIC_API_KEY:
        raise LLMError("ANTHROPIC_API_KEY not set — agentic loop requires Claude")

    import anthropic
    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    model = model or settings.ADVISOR_MODEL

    # Phase 7.8b — prompt caching. System prompt (~5K tokens), tool schemas
    # (~8K tokens), and the initial user message (quant briefing + evidence,
    # ~8-12K tokens) are STABLE across every iteration of the agentic loop.
    # Without caching, each of 10-15 iterations re-reads ~25K stable tokens
    # at $15/1M input cost. With Anthropic ephemeral cache, every turn after
    # the first reads the cached prefix at $1.50/1M (90% discount).
    #
    # Cache breakpoints (Anthropic caps at 4):
    #   1) system prompt — wrap the string in a single cache-controlled block
    #   2) tools[-1] — cache_control on the last tool extends the cached
    #      prefix through the entire tools array
    #   3) initial user message — wrap initial_message in a cache-controlled
    #      text block so the briefing is cached too
    #
    # `messages` beyond [0] grow each turn (assistant tool_use + user
    # tool_result) and we intentionally do NOT mark them for caching — the
    # moving tail is cheaper to send uncached than to create 10+ cache
    # entries (cache creation is 1.25× input price, so only worthwhile on
    # truly stable content).
    system_blocks = [
        {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
    ]
    tools_cached: list[dict] = list(tools or [])
    if tools_cached:
        # shallow-copy the last tool then mount cache_control on it
        tools_cached[-1] = {**tools_cached[-1], "cache_control": {"type": "ephemeral"}}

    messages: list[dict] = [
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": initial_message,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
        }
    ]
    all_tool_results: dict[str, Any] = {}

    # Phase 7.8b — cumulative usage telemetry. Until we get proper DB
    # logging, emit per-symbol totals to the agent log so they're
    # grep-able for post-run cost analysis. Fields match the Anthropic
    # usage object.
    cumulative_usage = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
        # Phase Q8c (2026-05-14) — track actual iteration count so
        # downstream telemetry can detect propose_scenarios retries.
        # Was previously `"iterations": None  # Could be tracked if needed`
        # in lead_analyst's pass-through; now counted at source. Used as a
        # proxy for Tier B / future gate rejection rates when the explicit
        # counter (e.g. `tier_b_rejections`) is absent.
        "iterations": 0,
    }

    # Phase 7.2 — Terminal-tool reconciliation retry counter.
    # When the terminal tool (finalize_report) returns reconciliation_ok=False,
    # the loop feeds the errors back to the agent and lets it retry. Capped so
    # a stuck agent doesn't burn the full max_iterations budget; beyond the cap
    # we accept the last attempt and log `reconciliation_forced`.
    _FINALIZE_RECONCILE_RETRY_CAP = 2
    finalize_retries = 0
    last_finalize_attempt: dict[str, Any] | None = None

    # NOTE: Opus 4.7 does NOT accept the `temperature` parameter (Anthropic
    # API rejects with 400 "deprecated for this model"). Earlier Phase GG3
    # attempt to lower temperature for grounding was reverted. Lean on the
    # citation reconciler (analyst_tools._validate_consensus_citations) +
    # scorecard consensus_reminder for stale-prior drift mitigation instead.
    for iteration in range(max_iterations):
        _agentic_log.info("agentic loop iteration %d/%d", iteration + 1, max_iterations)
        cumulative_usage["iterations"] = iteration + 1

        response = client.messages.create(
            model=model,
            max_tokens=4096,
            system=system_blocks,
            tools=tools_cached,
            messages=messages,
        )

        # Phase 7.8b — accumulate usage for cost telemetry
        _u = getattr(response, "usage", None)
        if _u is not None:
            cumulative_usage["input_tokens"] += getattr(_u, "input_tokens", 0) or 0
            cumulative_usage["output_tokens"] += getattr(_u, "output_tokens", 0) or 0
            cumulative_usage["cache_read_input_tokens"] += (
                getattr(_u, "cache_read_input_tokens", 0) or 0
            )
            cumulative_usage["cache_creation_input_tokens"] += (
                getattr(_u, "cache_creation_input_tokens", 0) or 0
            )

        # Collect all tool_use blocks from this response
        tool_uses = [b for b in response.content if b.type == "tool_use"]
        text_blocks = [b for b in response.content if b.type == "text"]

        if not tool_uses:
            # Model responded with text only — no tool call.
            # This shouldn't happen with well-designed tools, but handle gracefully.
            _agentic_log.warning("agentic loop: model returned text without tool call")
            break

        # Process each tool call
        assistant_content = []
        for block in response.content:
            if block.type == "tool_use":
                assistant_content.append({
                    "type": "tool_use",
                    "id": block.id,
                    "name": block.name,
                    "input": block.input,
                })
            elif block.type == "text":
                assistant_content.append({
                    "type": "text",
                    "text": block.text,
                })

        messages.append({"role": "assistant", "content": assistant_content})

        # Build tool results for each tool_use
        tool_result_content = []
        for block in tool_uses:
            # Terminal-tool path: under Phase 7.2 reconciliation, execute the
            # handler. It returns {reconciliation_ok: True, verdict: {...}} on
            # success, or {reconciliation_ok: False, errors: [...], instruction:
            # ..., last_attempt: {...}} on failure. The latter re-enters the
            # loop with the errors surfaced to the agent as a tool_result.
            if block.name == terminal_tool:
                _agentic_log.info(
                    "agentic loop: terminal tool '%s' called at iteration %d",
                    terminal_tool, iteration + 1,
                )
                try:
                    term_result = tool_executor(block.name, dict(block.input))
                except Exception as exc:
                    _agentic_log.warning(
                        "terminal tool %s raised; falling back to raw input: %s",
                        block.name, exc,
                    )
                    term_result = {
                        "ok": True, "reconciliation_ok": True,
                        "verdict": dict(block.input),
                    }

                if term_result.get("reconciliation_ok", True):
                    # Accepted — build final verdict and return.
                    verdict = dict(term_result.get("verdict") or block.input)
                    verdict["_tool_derived"] = _summarize_tool_results(all_tool_results)
                    if finalize_retries > 0:
                        verdict["_finalize_retries"] = finalize_retries
                    # Phase 7.8b — attach cumulative LLM usage for cost
                    # telemetry. persist_verdict surfaces this onto
                    # checklist_json so a weekly SQL aggregate gives $/symbol.
                    _log_and_attach_usage(verdict, cumulative_usage, model)
                    return verdict

                # Reconciliation failure — retry if we have budget.
                last_finalize_attempt = term_result.get("last_attempt") or dict(block.input)
                finalize_retries += 1
                errors = term_result.get("errors") or []
                _agentic_log.warning(
                    "agentic loop: finalize_report reconciliation failed "
                    "(attempt %d/%d). Errors: %s",
                    finalize_retries, _FINALIZE_RECONCILE_RETRY_CAP + 1,
                    "; ".join(errors),
                )
                if finalize_retries > _FINALIZE_RECONCILE_RETRY_CAP:
                    # Bug 6 — narrative_sensitivity_drivers hard-fail. When
                    # the agent burned every retry submitting empty / invalid
                    # drivers, force-accepting yields a row with
                    # narrative_sensitivity=None (the salvage path validates
                    # but has nothing to salvage). That's a silent UX gap:
                    # the Sensitivity Drivers chart never populates. Better
                    # to fail loud — return ok=False so callers fall back to
                    # the prior persisted row instead of overwriting with
                    # broken data.
                    nsd_failure = any(
                        "narrative_sensitivity_drivers" in (e or "")
                        for e in errors
                    )
                    if nsd_failure:
                        _agentic_log.error(
                            "agentic loop: hard-fail — narrative_sensitivity_drivers "
                            "missing/invalid after %d attempts. Skipping persist; "
                            "callers will retain the prior verdict row.",
                            finalize_retries,
                        )
                        verdict = dict(last_finalize_attempt)
                        verdict["_tool_derived"] = _summarize_tool_results(all_tool_results)
                        verdict["_finalize_failed"] = True
                        verdict["_finalize_retries"] = finalize_retries
                        verdict["_reconciliation_errors"] = errors
                        verdict["ok"] = False
                        verdict["error"] = (
                            "narrative_sensitivity_drivers_required_after_retries"
                        )
                        _log_and_attach_usage(verdict, cumulative_usage, model)
                        return verdict

                    _agentic_log.warning(
                        "agentic loop: reconciliation retry cap exceeded; "
                        "force-accepting last attempt"
                    )
                    verdict = dict(last_finalize_attempt)
                    verdict["_tool_derived"] = _summarize_tool_results(all_tool_results)
                    verdict["_reconciliation_forced"] = True
                    verdict["_reconciliation_errors"] = errors
                    verdict["_finalize_retries"] = finalize_retries
                    _log_and_attach_usage(verdict, cumulative_usage, model)
                    return verdict

                # Feed the error back as a tool_result so the agent can fix it.
                tool_result_content.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": json.dumps(term_result, default=str),
                    "is_error": True,
                })
                continue

            # Execute the tool (non-terminal)
            try:
                result = tool_executor(block.name, block.input)
                # Phase 7.5 — when the LA calls run_scenario_valuation 3× (once
                # per scenario), `all_tool_results[block.name]` would
                # overwrite. Stage the three calls under distinct keys so
                # downstream consumers (_summarize_tool_results, persist,
                # audit) can inspect each scenario's method prices.
                if block.name == "run_scenario_valuation":
                    scen = (block.input or {}).get("scenario") or "unknown"
                    all_tool_results[f"run_scenario_valuation__{scen}"] = result
                else:
                    all_tool_results[block.name] = result
                result_content = json.dumps(result, default=str)
            except Exception as exc:
                _agentic_log.warning("tool %s failed: %s", block.name, exc)
                result_content = json.dumps({"error": str(exc)})

            tool_result_content.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result_content,
            })

        messages.append({"role": "user", "content": tool_result_content})

    # Max iterations reached — extract best available verdict
    _agentic_log.warning("agentic loop: max iterations (%d) reached", max_iterations)
    fallback = _fallback_verdict_from_tools(all_tool_results)
    _log_and_attach_usage(fallback, cumulative_usage, model)
    return fallback


# Phase 7.8b — Anthropic pricing per 1M tokens. Used for in-log cost
# estimates only; authoritative billing is Anthropic's. Numbers are
# updated from https://www.anthropic.com/pricing (Opus 4.7 / Sonnet 4 /
# Haiku 3.5 ratios — order-of-magnitude is what matters for our
# log-level visibility).
_PRICE_PER_MTOK: dict[str, dict[str, float]] = {
    # model key: input / output / cache_read / cache_creation
    "claude-opus-4-7": {
        "input": 15.00, "output": 75.00, "cache_read": 1.50, "cache_creation": 18.75,
    },
    "claude-sonnet-4-20250514": {
        "input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_creation": 3.75,
    },
    "claude-haiku-3-5": {
        "input": 0.80, "output": 4.00, "cache_read": 0.08, "cache_creation": 1.00,
    },
}


def _estimate_cost_usd(usage: dict[str, int], model: str) -> float:
    """Rough $ estimate from cumulative usage. For log-level cost visibility
    only — not a billing source of truth."""
    prices = _PRICE_PER_MTOK.get(model)
    if not prices:
        # Fallback to opus pricing if unknown — conservative (usually higher)
        prices = _PRICE_PER_MTOK["claude-opus-4-7"]
    cost = (
        usage.get("input_tokens", 0) * prices["input"]
        + usage.get("output_tokens", 0) * prices["output"]
        + usage.get("cache_read_input_tokens", 0) * prices["cache_read"]
        + usage.get("cache_creation_input_tokens", 0) * prices["cache_creation"]
    ) / 1_000_000.0
    return round(cost, 4)


def _log_and_attach_usage(verdict: dict[str, Any], usage: dict[str, int], model: str) -> None:
    """Log a one-line usage summary + attach to verdict as `_llm_usage`.

    Called from every return point of the agentic loop so persist_verdict
    can lift the data into checklist_json. A weekly SQL aggregate over
    `checklist_json->'_llm_usage'` gives $/symbol at scale.
    """
    cost = _estimate_cost_usd(usage, model)
    cache_hit_rate = 0.0
    total_in = usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
    if total_in > 0:
        cache_hit_rate = round(usage.get("cache_read_input_tokens", 0) / total_in, 3)
    _agentic_log.info(
        "llm usage | model=%s in=%d out=%d cache_read=%d cache_create=%d "
        "hit_rate=%.1f%% est_cost=$%s",
        model,
        usage.get("input_tokens", 0),
        usage.get("output_tokens", 0),
        usage.get("cache_read_input_tokens", 0),
        usage.get("cache_creation_input_tokens", 0),
        cache_hit_rate * 100,
        cost,
    )
    verdict["_llm_usage"] = {
        **usage,
        "model": model,
        "estimated_cost_usd": cost,
        "cache_hit_rate": cache_hit_rate,
    }


def _summarize_tool_results(tool_results: dict[str, Any]) -> dict[str, Any]:
    """Extract key metrics from accumulated tool call results for downstream enrichment."""
    summary: dict[str, Any] = {}

    # From run_custom_dcf
    dcf = tool_results.get("run_custom_dcf", {})
    bv = dcf.get("blended_valuation")
    if bv:
        summary["blended_target"] = bv.get("blended_target")
        summary["blended_upside_pct"] = bv.get("upside_pct")
        summary["blended_confidence"] = bv.get("confidence")
        summary["blended_methods_count"] = bv.get("methods_count")
    if dcf.get("dcf_vs_market_ratio"):
        summary["dcf_vs_market_ratio"] = dcf["dcf_vs_market_ratio"]

    # Phase 7.2b / 7.2c — canonical_targets + triad_source from the deterministic
    # bull/base/bear scenario triad. The frontend ViewPanel labels the headline
    # target based on `triad_source` ("segment_weighted" vs "aggregate_dcf").
    canonical = dcf.get("canonical_targets") or {}
    if canonical:
        summary["canonical_targets"] = canonical
        summary["triad_source"] = canonical.get("source")

    # From cross_signal_analysis
    signals = tool_results.get("cross_signal_analysis", {})
    nsd = signals.get("net_signal_direction")
    if nsd:
        summary["signal_direction"] = nsd.get("direction")
        summary["signal_score"] = nsd.get("score")
        summary["bullish_patterns"] = nsd.get("bullish_patterns", 0)
        summary["bearish_patterns"] = nsd.get("bearish_patterns", 0)
    summary["patterns_detected"] = len(signals.get("patterns_detected", []))

    # From deep_comps
    comps = tool_results.get("deep_comps", {})
    if comps.get("valuation_band"):
        summary["valuation_band"] = comps["valuation_band"]
    if comps.get("premium_pct") is not None:
        summary["peer_premium_pct"] = comps["premium_pct"]

    # Phase 6.1b — From run_tornado_analysis (sensitivity persistence).
    # Persist top_sensitivity + confidence_band so the frontend can render
    # without re-running the LLM, and so historical comparison ("the
    # assumption driving my DCF just flipped") becomes possible.
    tornado = tool_results.get("run_tornado_analysis", {})
    if tornado and not tornado.get("error"):
        summary["sensitivity_analysis"] = {
            "top_sensitivity": tornado.get("top_sensitivity"),
            "confidence_band_pct": tornado.get("confidence_band_pct"),
            "ranked": tornado.get("sensitivities_ranked"),
            "interpretation": tornado.get("interpretation"),
            "shock_pct": tornado.get("shock_pct"),
            "baseline_price": tornado.get("baseline_price"),
        }

    # Phase 6.1b — From run_scenario_stress (already-computed risk/reward
    # block from Phase 5.5b). Surface the summary block so persistence
    # captures upside_pct, downside_pct, risk_reward_ratio, expected_price
    # without re-running.
    stress = tool_results.get("run_scenario_stress", {})
    stress_summary = (stress or {}).get("summary")
    if isinstance(stress_summary, dict) and stress_summary:
        summary["stress_summary"] = stress_summary

    # Phase 6.1b — From run_reverse_dcf (Phase 5.5d). Surface the
    # implied_growth_5y + consensus comparison so the frontend can
    # show the gap.
    rdcf = tool_results.get("run_reverse_dcf", {})
    if rdcf and not rdcf.get("error"):
        summary["reverse_dcf"] = {
            "implied_growth_5y": rdcf.get("implied_growth_5y"),
            "consensus_growth_ntm": rdcf.get("consensus_growth_ntm"),
            "implied_minus_consensus_bps": rdcf.get("implied_minus_consensus_bps"),
            "current_price": rdcf.get("current_price"),
            "interpretation": rdcf.get("interpretation"),
        }

    # Phase 7.24/Bug 8 follow-up — capture bull_champion + adversarial_challenge
    # results (including the filing-citation `items[]` the tools now attach).
    # Without this, the tool results stay in `all_tool_results` but never flow
    # to `_tool_derived` / checklist_json, so the frontend BullBearEvidence
    # component renders nothing despite backend having the data.
    bc = tool_results.get("bull_champion") or {}
    if isinstance(bc, dict) and (bc.get("items") or bc.get("reinforcements")):
        summary["bull_champion"] = {
            "items": bc.get("items") or [],
            "reinforcements": bc.get("reinforcements") or [],
            "secular_tailwinds": bc.get("secular_tailwinds") or [],
            "strongest_bull_case": bc.get("strongest_bull_case"),
            "thesis_reinforcement": bc.get("thesis_reinforcement"),
        }
    ac = tool_results.get("adversarial_challenge") or {}
    if isinstance(ac, dict) and (ac.get("items") or ac.get("rebuttals")):
        summary["adversarial_challenge"] = {
            "items": ac.get("items") or [],
            "rebuttals": ac.get("rebuttals") or [],
            "secular_shifts": ac.get("secular_shifts") or [],
            "strongest_bear_case": ac.get("strongest_bear_case"),
            "thesis_challenge": ac.get("thesis_challenge"),
        }

    # segment_model — Phase 6.1a sum-of-parts. Captures implied_price +
    # per-segment breakdown so the frontend FootballField + SotpWaterfall
    # panels can render. Without this capture, the tool runs but its
    # return value disappears (audit: 0/111 LA-v2 rows had ck.segment_model).
    sm = tool_results.get("segment_model") or {}
    if isinstance(sm, dict) and sm.get("implied_price") is not None:
        summary["segment_model"] = {
            "implied_price": sm.get("implied_price"),
            "total_enterprise_value": sm.get("total_enterprise_value"),
            "equity_value": sm.get("equity_value"),
            "net_debt": sm.get("net_debt"),
            "segments": sm.get("segments") or [],
            "auto_seed_meta": sm.get("auto_seed_meta"),
        }

    return summary


def _fallback_verdict_from_tools(tool_results: dict[str, Any]) -> dict[str, Any]:
    """Extract a minimal verdict from accumulated tool results when loop times out."""
    # Try to build a verdict from whatever tools produced
    dcf = tool_results.get("run_custom_dcf", {})
    stress = tool_results.get("run_scenario_stress", {})
    framework = tool_results.get("select_framework", {})

    target = dcf.get("intrinsic_value_per_share") or dcf.get("implied_price") or 0
    methodology = framework.get("recommended_frameworks", ["timeout_fallback"])

    return {
        "view": "NEUTRAL",
        "conviction_score": 40,
        "target_base": target,
        "target_low": target * 0.85 if target else 0,
        "target_high": target * 1.15 if target else 0,
        "thesis": "Analysis incomplete — max iterations reached. Defaulting to NEUTRAL.",
        "methodology_used": methodology,
        "bull_cases": [],
        "bear_cases": [],
        "risks": ["Analysis did not complete within iteration budget"],
        "catalysts": [],
        "quality_adjustment": 0,
        "confidence_rationale": "Low confidence — loop timed out",
        "explanation_short": "Incomplete analysis, defaulting to NEUTRAL",
        "primary_risk": "Insufficient analysis depth",
        "why_now": "",
        "valuation_rank": 50,
    }


# ---------------------------------------------------------------------------
# Public API — routes to Claude or OpenAI based on ADVISOR_MODEL
# ---------------------------------------------------------------------------

def call_openai_json(system: str, user: str, schema_hint: dict[str, Any]) -> dict[str, Any]:
    """
    Route to Claude (tool_use) or OpenAI based on ADVISOR_MODEL.

    Primary:  ADVISOR_MODEL starts with 'claude-' and ANTHROPIC_API_KEY is set → Claude path.
    Fallback: OPENAI_API_KEY is set → OpenAI path using OPENAI_FALLBACK_MODEL (not the Claude
              model name, which would be rejected by the OpenAI API).
    Callers do not need to change.
    """
    model = settings.ADVISOR_MODEL
    if _is_claude(model) and settings.ANTHROPIC_API_KEY:
        return _call_claude(system, user, schema_hint, model)
    if settings.OPENAI_API_KEY:
        # When ADVISOR_MODEL is a Claude name but no Anthropic key is available, use the
        # dedicated OpenAI fallback model instead of passing the Claude name to OpenAI.
        openai_model = settings.OPENAI_FALLBACK_MODEL if _is_claude(model) else model
        return _call_openai(system, user, schema_hint, openai_model)
    raise LLMError(
        "No API key configured: set ANTHROPIC_API_KEY (for Claude) or OPENAI_API_KEY (for OpenAI)"
    )
