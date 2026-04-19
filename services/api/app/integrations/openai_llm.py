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

    messages: list[dict] = [{"role": "user", "content": initial_message}]
    all_tool_results: dict[str, Any] = {}
    # Phase 7.2 — Terminal-tool reconciliation retry counter.
    # When the terminal tool (finalize_report) returns reconciliation_ok=False,
    # the loop feeds the errors back to the agent and lets it retry. Capped so
    # a stuck agent doesn't burn the full max_iterations budget; beyond the cap
    # we accept the last attempt and log `reconciliation_forced`.
    _FINALIZE_RECONCILE_RETRY_CAP = 2
    finalize_retries = 0
    last_finalize_attempt: dict[str, Any] | None = None

    for iteration in range(max_iterations):
        _agentic_log.info("agentic loop iteration %d/%d", iteration + 1, max_iterations)

        response = client.messages.create(
            model=model,
            max_tokens=4096,
            system=system,
            tools=tools,
            messages=messages,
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
                    _agentic_log.warning(
                        "agentic loop: reconciliation retry cap exceeded; "
                        "force-accepting last attempt"
                    )
                    verdict = dict(last_finalize_attempt)
                    verdict["_tool_derived"] = _summarize_tool_results(all_tool_results)
                    verdict["_reconciliation_forced"] = True
                    verdict["_reconciliation_errors"] = errors
                    verdict["_finalize_retries"] = finalize_retries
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
    return _fallback_verdict_from_tools(all_tool_results)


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
