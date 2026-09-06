# app/integrations/openai_llm.py
from __future__ import annotations

import json
import os
import requests
from typing import Any

from ..core.config import settings
from ..llm.registry import ResolvedLLM, resolve_llm


class LLMError(RuntimeError):
    pass


def _provider_timeout_seconds() -> float:
    try:
        return max(15.0, float(os.getenv("LLM_PROVIDER_TIMEOUT_SECONDS", "120")))
    except (TypeError, ValueError):
        return 120.0


def _openai_client_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {"api_key": settings.OPENAI_API_KEY}
    org = getattr(settings, "OPENAI_ORGANIZATION", "") or None
    project = getattr(settings, "OPENAI_PROJECT", "") or None
    if org:
        kwargs["organization"] = org
    if project:
        kwargs["project"] = project
    return kwargs


def _openai_headers() -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
        "Content-Type": "application/json",
    }
    org = getattr(settings, "OPENAI_ORGANIZATION", "") or None
    project = getattr(settings, "OPENAI_PROJECT", "") or None
    if org:
        headers["OpenAI-Organization"] = org
    if project:
        headers["OpenAI-Project"] = project
    return headers


def _is_openai_non_retryable(exc: Exception) -> bool:
    """Return True for errors where SDK→Chat fallback only repeats failure."""
    name = exc.__class__.__name__.lower()
    text = str(exc).lower()
    return (
        "authentication" in name
        or "permission" in name
        or "ratelimit" in name
        or "rate_limit" in text
        or "insufficient_quota" in text
        or "exceeded your current quota" in text
        or "invalid_api_key" in text
    )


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
    client = anthropic.Anthropic(
        api_key=settings.ANTHROPIC_API_KEY,
        timeout=_provider_timeout_seconds(),
    )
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
    """Call OpenAI Responses API when available and parse JSON.

    Falls back to Chat Completions for SDK/API compatibility. The wrapper is
    intentionally small because provider/model selection lives in
    app.llm.registry, not at individual call sites.
    """
    if not settings.OPENAI_API_KEY:
        raise LLMError("OPENAI_API_KEY not set")
    prompt = (
        "Return ONLY valid JSON.\n"
        "JSON schema hint:\n"
        f"{json.dumps(schema_hint, indent=2)}\n\n"
        f"{user}"
    )
    try:
        from openai import OpenAI
        kwargs = _openai_client_kwargs()
        kwargs["timeout"] = _provider_timeout_seconds()
        client = OpenAI(**kwargs)
        resp = client.responses.create(
            model=model,
            input=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        )
        content = getattr(resp, "output_text", None) or ""
        if not content:
            # Conservative extraction for SDKs that expose response items but
            # not the convenience output_text field.
            parts: list[str] = []
            for item in getattr(resp, "output", []) or []:
                for block in getattr(item, "content", []) or []:
                    txt = getattr(block, "text", None)
                    if txt:
                        parts.append(txt)
            content = "\n".join(parts)
        if content:
            try:
                return json.loads(content)
            except Exception:
                start = content.find("{")
                end = content.rfind("}")
                if start != -1 and end > start:
                    return json.loads(content[start : end + 1])
                raise
    except Exception as e:
        if _is_openai_non_retryable(e):
            raise LLMError(f"OpenAI error: {str(e)[:500]}") from e
        # Keep the historical Chat Completions path as a compatibility
        # fallback for SDK/model-shape compatibility only.
        pass

    url = "https://api.openai.com/v1/chat/completions"
    headers = _openai_headers()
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


def _call_claude_text(system: str, user: str, model: str, *, max_tokens: int = 2048) -> str:
    if not settings.ANTHROPIC_API_KEY:
        raise LLMError("ANTHROPIC_API_KEY not set")
    import anthropic

    client = anthropic.Anthropic(
        api_key=settings.ANTHROPIC_API_KEY,
        timeout=_provider_timeout_seconds(),
    )
    response = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    parts: list[str] = []
    for block in getattr(response, "content", []) or []:
        txt = getattr(block, "text", None)
        if txt:
            parts.append(str(txt))
    return "\n".join(parts).strip()


def _call_openai_text(system: str, user: str, model: str, *, max_tokens: int = 2048) -> str:
    if not settings.OPENAI_API_KEY:
        raise LLMError("OPENAI_API_KEY not set")
    from openai import OpenAI

    client = OpenAI(**_openai_client_kwargs())
    try:
        resp = client.responses.create(
            model=model,
            input=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_output_tokens=max_tokens,
        )
        return _extract_openai_text(resp).strip()
    except Exception as e:
        if _is_openai_non_retryable(e):
            raise LLMError(f"OpenAI error: {str(e)[:500]}") from e
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_completion_tokens=max_tokens,
        )
        return (resp.choices[0].message.content or "").strip()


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
        # Phase A repair-path metrics — incremented by
        # _attempt_finalize_repair() when the Sonnet repair path runs.
        # Reported separately in _log_and_attach_usage so the savings
        # vs the legacy Opus-retry baseline are visible at a glance.
        "repair_calls": 0,
        "repair_cost_usd": 0.0,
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
    # Retired with the required field (see the hard-fail block below). Set to 1
    # to restore refusing a whole verdict when the drivers chart has no input.
    _NSD_HARD_FAIL = os.getenv("LA_NSD_HARD_FAIL", "0").lower() in ("1", "true", "yes")
    finalize_retries = 0
    last_finalize_attempt: dict[str, Any] | None = None

    # NOTE: Opus 4.7 does NOT accept the `temperature` parameter (Anthropic
    # API rejects with 400 "deprecated for this model"). Earlier Phase GG3
    # attempt to lower temperature for grounding was reverted. Lean on the
    # citation reconciler (analyst_tools._validate_consensus_citations) +
    # scorecard consensus_reminder for stale-prior drift mitigation instead.
    # Why the loop ended. A genuine budget exhaustion and the model
    # giving up need opposite responses, and were reported identically.
    _stop_reason = "max_iterations"

    for iteration in range(max_iterations):
        _agentic_log.info("agentic loop iteration %d/%d", iteration + 1, max_iterations)
        cumulative_usage["iterations"] = iteration + 1

        # Phase C — tail compression. Before sending the next request,
        # truncate older tool_results so we stop paying $15/MTOK input
        # to re-read 10K+ tokens of verbose JSON. The most-recent
        # `keep_recent` results stay verbatim so the LA can still reason
        # from current state. Disabled when LA_COMPRESS_TAIL_AFTER_N=0.
        keep_recent = getattr(settings, "LA_COMPRESS_TAIL_AFTER_N", 0) or 0
        if keep_recent > 0:
            keep_chars = getattr(settings, "LA_COMPRESS_TAIL_KEEP_CHARS", 800) or 800
            saved_chars = _compress_old_tool_results(
                messages, keep_recent=keep_recent, keep_chars=keep_chars,
            )
            if saved_chars > 0:
                cumulative_usage["compress_chars_saved"] = (
                    int(cumulative_usage.get("compress_chars_saved", 0) or 0)
                    + saved_chars
                )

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
            # It has stopped working and started NARRATING, without calling
            # the terminal tool. Not the same failure as exhausting the budget,
            # and conflating them cost two rounds of effort: MSFT stops here at
            # iteration 9 of 24, the post-loop handler labelled it
            # "max_iterations", and the response was raising the cap 12 -> 14
            # and then to 24. The cap was never the binding constraint.
            _agentic_log.warning(
                "agentic loop: model returned text without tool call at "
                "iteration %d/%d — stopping (NOT an iteration-budget failure)",
                iteration + 1, max_iterations,
            )
            _stop_reason = "no_tool_call"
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

        # WHICH tools, not just how many iterations. Without this a run that
        # exhausts its budget leaves no trace of what it was doing: MSFT burns
        # 24 iterations and never reaches step 4, and the only evidence was an
        # indirect one — `_handle_adversarial_challenge` firing twice across a
        # three-symbol batch. One line at INFO makes a non-converging loop
        # legible from the log alone.
        _names = [b.name for b in tool_uses]
        if _names:
            _agentic_log.info("agentic loop: iteration %d called %s",
                              iteration + 1, ", ".join(_names))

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

                # Phase A (2026-05-21) — Sonnet repair path. On the FIRST
                # reconciler rejection, route the repair through a cheaper
                # model rather than burning a full Opus retry turn. The
                # repair model fixes structured schema/format issues
                # (caveats count, narrative_drivers shape, citation drift)
                # without touching the underlying analysis. If the repaired
                # submission still fails reconciliation, we fall through
                # to the existing Opus retry path so the analytical safety
                # net stays intact.
                if (
                    finalize_retries == 1
                    and settings.LA_FINALIZE_REPAIR_MODEL
                ):
                    repair_term, repair_ok = _attempt_finalize_repair(
                        last_attempt=last_finalize_attempt,
                        errors=errors,
                        tool_executor=tool_executor,
                        repair_model=settings.LA_FINALIZE_REPAIR_MODEL,
                        cumulative_usage=cumulative_usage,
                        terminal_tool=terminal_tool,
                    )
                    if repair_ok and repair_term is not None:
                        verdict = dict(repair_term.get("verdict") or {})
                        verdict["_tool_derived"] = _summarize_tool_results(all_tool_results)
                        verdict["_finalize_retries"] = finalize_retries
                        verdict["_finalize_repaired_by"] = settings.LA_FINALIZE_REPAIR_MODEL
                        _log_and_attach_usage(verdict, cumulative_usage, model)
                        return verdict
                    # Repair attempted but didn't satisfy the reconciler.
                    # If the handler ran on the repaired payload, prefer
                    # its (more recent) error list when bouncing back to
                    # Opus — gives the agent the latest diff to fix.
                    if repair_term is not None:
                        errors = repair_term.get("errors") or errors
                        if repair_term.get("last_attempt"):
                            last_finalize_attempt = repair_term["last_attempt"]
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
                    # Bug 6's hard-fail is retired with the required field.
                    # Refusing to persist an otherwise complete verdict because
                    # a chart input was missing traded a whole analysis for one
                    # panel — and that panel's magnitudes were price x 0.07
                    # regardless. Kept behind a flag so the behaviour can be
                    # restored if a caller still depends on it.
                    nsd_failure = _NSD_HARD_FAIL and any(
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
                    # Force-accept persists the agent's raw finalize submission,
                    # which never carries `expected_price` (the reconciler computes
                    # it server-side on the success path). Without it persist_verdict
                    # writes a null checklist.expected_price and the symbol-page hero
                    # renders a blank headline. Recompute the prob-weighted value so
                    # force-accepted rows (<2% of runs) still get a headline. Set
                    # ONLY when absent AND the inputs are complete — never overwrite
                    # an agent-supplied value.
                    if verdict.get("expected_price") is None:
                        _ep_fallback = _compute_expected_price_fallback(verdict)
                        if _ep_fallback is not None:
                            verdict["expected_price"] = _ep_fallback
                            verdict["_expected_price_source"] = "force_accept_fallback"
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
    if _stop_reason == "max_iterations":
        _agentic_log.warning("agentic loop: max iterations (%d) reached", max_iterations)
    fallback = _fallback_verdict_from_tools(all_tool_results)
    # The REAL reason. `_fallback_verdict_from_tools` hardcodes
    # "max_iterations", which is wrong for every early break.
    fallback["_degraded_reason"] = _stop_reason
    _log_and_attach_usage(fallback, cumulative_usage, model)
    return fallback


# Phase 7.8b — Anthropic pricing per 1M tokens. Used for in-log cost
# estimates only; authoritative billing is Anthropic's. Numbers are
# updated from https://www.anthropic.com/pricing (Opus 4.7 / Sonnet 4 /
# Haiku 3.5 ratios — order-of-magnitude is what matters for our
# log-level visibility).
_PRICE_PER_MTOK: dict[str, dict[str, float]] = {
    # model key: input / output / cache_read / cache_creation
    # Opus 4.8 = current default reasoning tier. Pricing mirrors the stable
    # Opus tier; verify against https://www.anthropic.com/pricing for billing.
    "claude-opus-4-8": {
        "input": 5.00, "output": 25.00, "cache_read": 0.50, "cache_creation": 6.25,
    },
    # Retained for historical cost attribution of pre-4.8 analyst_research rows.
    "claude-opus-4-7": {
        "input": 15.00, "output": 75.00, "cache_read": 1.50, "cache_creation": 18.75,
    },
    "claude-sonnet-4-6": {
        "input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_creation": 3.75,
    },
    # Retained for historical cost attribution of rows logged under the
    # deprecated Sonnet 4 id (EOL 2026-06-15).
    "claude-sonnet-4-20250514": {
        "input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_creation": 3.75,
    },
    "claude-haiku-4-5": {
        "input": 1.00, "output": 5.00, "cache_read": 0.10, "cache_creation": 1.25,
    },
    # Claude 5 family at the family list prices (Sonnet 3/15, Opus 15/75). Without
    # these every Sonnet 5 call was estimated at the Opus fallback, 5x too high.
    "claude-sonnet-5": {
        "input": 3.00, "output": 15.00, "cache_read": 0.30, "cache_creation": 3.75,
    },
    "claude-opus-5": {
        "input": 15.00, "output": 75.00, "cache_read": 1.50, "cache_creation": 18.75,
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
        prices = _PRICE_PER_MTOK["claude-opus-4-8"]
    cost = (
        usage.get("input_tokens", 0) * prices["input"]
        + usage.get("output_tokens", 0) * prices["output"]
        + usage.get("cache_read_input_tokens", 0) * prices["cache_read"]
        + usage.get("cache_creation_input_tokens", 0) * prices["cache_creation"]
    ) / 1_000_000.0
    return round(cost, 4)


def _compute_expected_price_fallback(verdict: dict[str, Any]) -> float | None:
    """Prob-weight the scenario triad into expected_price — force-accept fallback.

    On the normal success path the reconciler computes the authoritative
    expected_price server-side (analyst_tools._reconcile_verdict:
    bull*target_high + base*target_base + bear*target_low) and promotes it onto
    verdict["expected_price"]. persist_verdict then lifts that into
    checklist.expected_price (lead_analyst.py) — the value the symbol-page hero
    reads (ck.expected_price).

    The `_reconciliation_forced` path returns the agent's raw
    last_finalize_attempt, which never carries expected_price (the agent doesn't
    submit it — it's deprecated/server-derived), so those rows persist with a
    null headline and the hero renders blank.

    Mirror the reconciler's arithmetic so force-accepted verdicts still get a
    headline. Returns None unless all three scenario probabilities AND all three
    target prices are present and numerically coercible — never guesses.
    """
    probs = verdict.get("scenario_probabilities")
    if not isinstance(probs, dict):
        return None
    try:
        pb = float(probs["bull"])
        pbase = float(probs["base"])
        pbear = float(probs["bear"])
        th = float(verdict["target_high"])
        tb = float(verdict["target_base"])
        tl = float(verdict["target_low"])
    except (KeyError, TypeError, ValueError):
        return None
    return pb * th + pbase * tb + pbear * tl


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
    # Phase A repair-path additions — extra usage from any Sonnet
    # finalize-repair calls. Reported separately so the savings vs the
    # legacy Opus-retry baseline are visible at a glance.
    repair_cost = float(usage.get("repair_cost_usd", 0.0) or 0.0)
    repair_calls = int(usage.get("repair_calls", 0) or 0)
    total_cost = cost + repair_cost
    # Phase C tail-compression telemetry — total chars truncated from
    # older tool_results across the whole symbol run. Roughly tokens =
    # chars/4 so 4000 chars saved ≈ 1000 input tokens × $15/MTOK = $0.015
    # of avoided cost per turn (multiplied by the number of remaining
    # iterations that would have re-read those bytes).
    compress_saved = int(usage.get("compress_chars_saved", 0) or 0)
    _agentic_log.info(
        "llm usage | model=%s in=%d out=%d cache_read=%d cache_create=%d "
        "hit_rate=%.1f%% est_cost=$%s repair_calls=%d repair_cost=$%s "
        "total=$%s compress_chars_saved=%d",
        model,
        usage.get("input_tokens", 0),
        usage.get("output_tokens", 0),
        usage.get("cache_read_input_tokens", 0),
        usage.get("cache_creation_input_tokens", 0),
        cache_hit_rate * 100,
        cost,
        repair_calls,
        round(repair_cost, 4),
        round(total_cost, 4),
        compress_saved,
    )
    verdict["_llm_usage"] = {
        **usage,
        "model": model,
        "estimated_cost_usd": cost,
        "estimated_repair_cost_usd": round(repair_cost, 4),
        "estimated_total_cost_usd": round(total_cost, 4),
        "cache_hit_rate": cache_hit_rate,
        "compress_chars_saved": compress_saved,
    }


# Phase C (2026-05-21) — Conversation tail compression.
#
# By LA turn 8-10 the `messages` array contains ~10K tokens of past
# tool_results being re-sent uncached every turn at $15/MTOK input —
# accounting for ~33% of total per-symbol cost. Most tools produce a
# verbose JSON result (1.5-3K chars) whose KEY fields (blended_target,
# scenarios, summary stats) sit in the first ~800 chars; the tail is
# verbose narrative + per-scenario breakdowns that the LA can recall
# from its own assistant turns. Truncating older tool_results preserves
# the LA's ability to reason from key conclusions while dropping the
# bulk of uncached input cost.
#
# Activation: LA_COMPRESS_TAIL_AFTER_N=3 keeps the last 3 turns' results
# verbatim and truncates everything older. Default 0 = disabled.

def _compress_old_tool_results(
    messages: list[dict],
    *,
    keep_recent: int,
    keep_chars: int,
) -> int:
    """Walk `messages` and truncate tool_result content for entries
    older than the most-recent `keep_recent` tool_use/tool_result pairs.
    Mutates `messages` in place.

    Returns the cumulative number of characters removed (for telemetry).

    The compression is deterministic: it keeps the first `keep_chars`
    of each old tool_result's JSON and appends a marker indicating
    truncation. The LA can still see the key numeric fields (which
    appear early in the JSON dump) but stops paying for the verbose
    narrative tail. Already-truncated entries (containing the marker)
    are skipped so repeated passes are idempotent.

    `keep_recent` < 1 disables compression. `keep_chars` < 200 is
    clamped to 200 to avoid degenerate behavior.
    """
    if keep_recent < 1:
        return 0
    keep_chars = max(200, int(keep_chars))
    marker = "[...truncated for context economy]"

    # Locate user messages that contain tool_result blocks. Count them
    # from the END; the last `keep_recent` are preserved verbatim.
    tool_msg_indexes: list[int] = []
    for i, msg in enumerate(messages):
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        if any(
            isinstance(c, dict) and c.get("type") == "tool_result"
            for c in content
        ):
            tool_msg_indexes.append(i)

    if len(tool_msg_indexes) <= keep_recent:
        return 0

    # Indexes to compress = everything except the last `keep_recent`.
    to_compress = tool_msg_indexes[:-keep_recent]
    chars_removed = 0
    for idx in to_compress:
        content = messages[idx].get("content") or []
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") != "tool_result":
                continue
            raw = block.get("content")
            # The content can be a JSON string or a list of content blocks
            # (anthropic SDK accepts both). Normalize to string form first.
            if isinstance(raw, list):
                # Walk inner blocks for text payloads
                for inner in raw:
                    if isinstance(inner, dict) and inner.get("type") == "text":
                        text = inner.get("text") or ""
                        if marker in text or len(text) <= keep_chars:
                            continue
                        new_text = text[:keep_chars] + " " + marker
                        chars_removed += len(text) - len(new_text)
                        inner["text"] = new_text
            elif isinstance(raw, str):
                if marker in raw or len(raw) <= keep_chars:
                    continue
                new_raw = raw[:keep_chars] + " " + marker
                chars_removed += len(raw) - len(new_raw)
                block["content"] = new_raw
    return chars_removed


# Phase A (2026-05-21) — Sonnet repair path for reconciler rejections.
#
# Today every reconciler failure triggers a full Opus retry (~$0.50 per
# turn). Reconciler errors are *structured* (narrative_drivers schema,
# consensus citation drift, per-scenario price mismatch) — well-defined
# repair work that a smaller model handles for ~$0.10/turn. We attempt
# Sonnet repair on the FIRST rejection; if the repaired submission still
# fails the same handler, we fall back to the existing Opus retry path
# so the analytical safety net stays intact.
#
# Activation: set LA_FINALIZE_REPAIR_MODEL (default: claude-sonnet-4).
# Empty string disables and the loop behaves exactly as before.

_REPAIR_SYSTEM_PROMPT = """You are a JSON repair agent for a Lead Analyst valuation pipeline.

You will receive:
  1. The agent's most recent `finalize_report` submission (a JSON dict).
  2. A list of structured validation errors from the reconciler.

Your ONLY job is to return a corrected JSON dict that satisfies the validation
errors WITHOUT changing the underlying analysis. That means:
  - Keep the same target prices (target_low/base/high), conviction_score,
    scenario_probabilities, view, and substantive thesis content.
  - Fix structural issues: missing required fields, wrong field shapes,
    too-short caveats lists, naming convention violations, citation
    drift, etc.
  - When the reconciler asks for caveats/drivers and the agent didn't
    supply them, INVENT them from the substance present elsewhere in
    the submission (variant_perception, bear_cases, primary_risk) —
    descriptions must be TESTABLE (numeric threshold + directional verb
    + time horizon), severity HIGH/MEDIUM/LOW, category short, with
    signal_source set to a plausible value like "filing_risk_factors",
    "adversarial_challenge", or "macro_briefing".
  - When the reconciler reports consensus-citation drift, REWRITE the
    sentence to either cite the canonical consensus value verbatim OR
    omit the $-figure entirely (whichever preserves more of the thesis).

Return the full corrected submission JSON. Do NOT add commentary outside
the JSON. Do NOT change conviction_score or target prices unless an
error explicitly requires it."""


def _attempt_finalize_repair(
    *,
    last_attempt: dict[str, Any],
    errors: list[str],
    tool_executor: Any,
    repair_model: str,
    cumulative_usage: dict[str, int],
    terminal_tool: str = "finalize_report",
) -> tuple[dict[str, Any] | None, bool]:
    """Try once to repair a rejected finalize_report submission via a
    cheaper LLM. Returns (term_result, succeeded).

    - term_result: the handler's return dict when repair was attempted,
      or None when repair was skipped/failed before the handler was
      consulted. Whether reconciliation succeeded on the repaired
      submission is captured by `succeeded`.
    - succeeded: True iff the handler accepted the repaired submission
      (reconciliation_ok=True). Caller should return the verdict
      directly. False means caller should fall through to the existing
      Opus retry path.

    Side-effects: increments `repair_calls` + `repair_cost_usd` on the
    cumulative_usage dict so downstream cost telemetry sees the extra
    spend.
    """
    if not repair_model:
        return None, False
    if not last_attempt or not errors:
        return None, False

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
        user_msg = (
            "## Last submission (from the Lead Analyst)\n"
            f"```json\n{json.dumps(last_attempt, default=str)[:30000]}\n```\n\n"
            "## Reconciler errors\n"
            + "\n".join(f"- {e}" for e in errors)
            + "\n\nReturn the corrected submission as JSON only — no surrounding text."
        )
        response = client.messages.create(
            model=repair_model,
            max_tokens=4096,
            system=_REPAIR_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_msg}],
        )
    except Exception as e:
        _agentic_log.warning("finalize repair (%s) call failed: %s", repair_model, e)
        return None, False

    # Track repair-call cost
    repair_u = getattr(response, "usage", None)
    if repair_u is not None:
        repair_usage = {
            "input_tokens": getattr(repair_u, "input_tokens", 0) or 0,
            "output_tokens": getattr(repair_u, "output_tokens", 0) or 0,
            "cache_read_input_tokens": getattr(repair_u, "cache_read_input_tokens", 0) or 0,
            "cache_creation_input_tokens": getattr(repair_u, "cache_creation_input_tokens", 0) or 0,
        }
        cumulative_usage["repair_calls"] = int(cumulative_usage.get("repair_calls", 0) or 0) + 1
        cumulative_usage["repair_cost_usd"] = float(
            cumulative_usage.get("repair_cost_usd", 0.0) or 0.0
        ) + _estimate_cost_usd(repair_usage, repair_model)

    # Pull the JSON from the response — Sonnet is asked for JSON only.
    repaired_text = ""
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", None) == "text":
            repaired_text += getattr(block, "text", "") or ""
    repaired_text = repaired_text.strip()
    if not repaired_text:
        _agentic_log.warning("finalize repair: empty response from %s", repair_model)
        return None, False

    # Salvage first balanced JSON block (Sonnet usually returns clean JSON
    # but defensively handle ``` fences or stray prose).
    start = repaired_text.find("{")
    end = repaired_text.rfind("}")
    if start < 0 or end <= start:
        _agentic_log.warning(
            "finalize repair: no JSON object in response (%d chars)",
            len(repaired_text),
        )
        return None, False
    try:
        repaired = json.loads(repaired_text[start : end + 1])
    except json.JSONDecodeError as e:
        _agentic_log.warning("finalize repair: JSON parse failed: %s", e)
        return None, False

    # Re-run the handler against the repaired payload. Use the loop's actual
    # terminal tool name (not a hardcoded "finalize_report") so the repair path
    # works for every agent that reuses this loop (portfolio/top-down/deploy),
    # whose terminal tools are named differently.
    try:
        term_result = tool_executor(terminal_tool, dict(repaired))
    except Exception as exc:
        _agentic_log.warning("finalize repair: handler raised: %s", exc)
        return None, False

    succeeded = bool(term_result.get("reconciliation_ok", False))
    _agentic_log.info(
        "finalize repair (%s) %s",
        repair_model,
        "PASSED reconciler — accepted" if succeeded
        else "still failed reconciler — falling back to Opus retry",
    )
    return term_result, succeeded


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
            # This summariser copies a FIXED key list, so a tool can return a
            # field and have it vanish here. That is what happened to the
            # consensus cross-check: the tool says why it could not run, and
            # the artifact showed two nulls that read as a check which passed.
            "consensus_check": rdcf.get("consensus_check"),
            "consensus_check_reason": rdcf.get("consensus_check_reason"),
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
        # This verdict is manufactured, not analysed: NEUTRAL is a default and
        # the triad is the DCF scaled by 0.85/1.15 because the loop ran out of
        # iterations. It reads exactly like a real verdict, so it has to say
        # that it is not one — otherwise a failed run silently replaces a good
        # analysis on every read path.
        "_analysis_degraded": True,
        "_degraded_reason": "max_iterations",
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
# Public API — routes to Anthropic or OpenAI via the LLM registry
# ---------------------------------------------------------------------------

def _record_openai_usage_placeholder(resolved: ResolvedLLM, *, feature: str | None = None, fallback_used: bool = False) -> None:
    """OpenAI Responses/Chat responses expose token usage through several SDK
    shapes; this compatibility shim intentionally does not guess. The call
    paths that have usage objects pass them directly to llm_usage.record_usage.
    """
    return None


def call_openai_json(
    system: str,
    user: str,
    schema_hint: dict[str, Any],
    *,
    use_case: str = "generic_json",
    model: str | None = None,
) -> dict[str, Any]:
    """
    Route to Anthropic or OpenAI based on the provider-aware LLM registry.

    The old name is kept for compatibility with existing callers. New callers
    should pass a concrete use_case so ETF/extraction/judge/etc. do not inherit
    the advisor model.
    """
    resolved = resolve_llm(use_case, legacy_model=model)
    selected_error: Exception | None = None
    if resolved.provider == "anthropic":
        try:
            return _call_claude(
                system=system,
                user=user,
                schema_hint=schema_hint,
                model=resolved.model,
            )
        except Exception as exc:
            selected_error = exc
    if resolved.provider == "openai":
        try:
            _record_openai_usage_placeholder(resolved)
            return _call_openai(
                system=system,
                user=user,
                schema_hint=schema_hint,
                model=resolved.model,
            )
        except Exception as exc:
            selected_error = exc

    if resolved.fallback_provider == "anthropic" and resolved.fallback_model:
        return _call_claude(
            system=system,
            user=user,
            schema_hint=schema_hint,
            model=resolved.fallback_model,
        )
    if resolved.fallback_provider == "openai" and resolved.fallback_model:
        return _call_openai(
            system=system,
            user=user,
            schema_hint=schema_hint,
            model=resolved.fallback_model,
        )
    if selected_error is not None:
        raise LLMError(
            f"LLM call failed for use_case={use_case} provider={resolved.provider}: {selected_error}"
        ) from selected_error
    raise LLMError(
        f"No API key configured for use_case={use_case}: selected provider={resolved.provider}"
    )


def complete_json(
    use_case: str,
    system: str,
    user: str,
    schema_hint: dict[str, Any],
    *,
    model: str | None = None,
) -> dict[str, Any]:
    return call_openai_json(system, user, schema_hint, use_case=use_case, model=model)


def complete_text(
    use_case: str,
    system: str,
    user: str,
    *,
    model: str | None = None,
    max_tokens: int = 2048,
) -> str:
    resolved = resolve_llm(use_case, legacy_model=model)
    selected_error: Exception | None = None
    if resolved.provider == "anthropic":
        try:
            return _call_claude_text(system, user, resolved.model, max_tokens=max_tokens)
        except Exception as exc:
            selected_error = exc
    if resolved.provider == "openai":
        try:
            return _call_openai_text(system, user, resolved.model, max_tokens=max_tokens)
        except Exception as exc:
            selected_error = exc
    if resolved.fallback_provider == "anthropic" and resolved.fallback_model:
        return _call_claude_text(system, user, resolved.fallback_model, max_tokens=max_tokens)
    if resolved.fallback_provider == "openai" and resolved.fallback_model:
        return _call_openai_text(system, user, resolved.fallback_model, max_tokens=max_tokens)
    if selected_error is not None:
        raise LLMError(
            f"LLM text call failed for use_case={use_case} provider={resolved.provider}: {selected_error}"
        ) from selected_error
    raise LLMError(
        f"No API key configured for use_case={use_case}: selected provider={resolved.provider}"
    )


def _anthropic_tool_to_openai(tool: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "function",
        "name": tool.get("name"),
        "description": tool.get("description") or "",
        "parameters": tool.get("input_schema") or {"type": "object", "properties": {}},
    }


def _extract_openai_text(response: Any) -> str:
    text = getattr(response, "output_text", None)
    if text:
        return str(text)
    parts: list[str] = []
    for item in getattr(response, "output", []) or []:
        for block in getattr(item, "content", []) or []:
            txt = getattr(block, "text", None)
            if txt:
                parts.append(str(txt))
    return "\n".join(parts)


def _openai_function_calls(response: Any) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for item in getattr(response, "output", []) or []:
        typ = getattr(item, "type", None) or (item.get("type") if isinstance(item, dict) else None)
        if typ != "function_call":
            continue
        name = getattr(item, "name", None) or (item.get("name") if isinstance(item, dict) else None)
        args = getattr(item, "arguments", None) or (item.get("arguments") if isinstance(item, dict) else "{}")
        call_id = getattr(item, "call_id", None) or (item.get("call_id") if isinstance(item, dict) else None)
        try:
            parsed = json.loads(args or "{}") if isinstance(args, str) else dict(args or {})
        except Exception:
            parsed = {}
        if name:
            calls.append({"name": name, "input": parsed, "call_id": call_id})
    return calls


def _run_openai_agentic(
    *,
    resolved: ResolvedLLM,
    system: str,
    initial_message: str,
    tools: list[dict[str, Any]],
    tool_executor: Any,
    max_iterations: int,
    terminal_tool: str,
) -> dict[str, Any]:
    if not settings.OPENAI_API_KEY:
        raise LLMError("OPENAI_API_KEY not set")
    from openai import OpenAI

    client = OpenAI(**_openai_client_kwargs())
    openai_tools = [_anthropic_tool_to_openai(t) for t in (tools or []) if t.get("name")]
    input_items: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": initial_message},
    ]
    previous_response_id = None
    all_tool_results: dict[str, Any] = {}
    last_text = ""

    for _ in range(max_iterations):
        kwargs: dict[str, Any] = {
            "model": resolved.model,
            "input": input_items if previous_response_id is None else input_items,
            "tools": openai_tools,
        }
        if previous_response_id:
            kwargs["previous_response_id"] = previous_response_id
        response = client.responses.create(**kwargs)
        previous_response_id = getattr(response, "id", previous_response_id)
        text_out = _extract_openai_text(response)
        if text_out:
            last_text = text_out
        calls = _openai_function_calls(response)
        if not calls:
            break

        input_items = []
        for call in calls:
            name = call["name"]
            payload = dict(call.get("input") or {})
            if name == terminal_tool:
                term_result = tool_executor(name, payload)
                if term_result.get("reconciliation_ok", True):
                    verdict = dict(term_result.get("verdict") or payload)
                    verdict["_tool_derived"] = _summarize_tool_results(all_tool_results)
                    verdict["_llm_usage"] = {
                        "model": resolved.model,
                        "provider": "openai",
                        "use_case": resolved.use_case,
                        "tier": resolved.tier,
                    }
                    return verdict
                input_items.append({
                    "type": "function_call_output",
                    "call_id": call.get("call_id"),
                    "output": json.dumps(term_result, default=str),
                })
                continue
            try:
                result = tool_executor(name, payload)
            except Exception as exc:
                result = {"error": str(exc)}
            all_tool_results[name] = result
            input_items.append({
                "type": "function_call_output",
                "call_id": call.get("call_id"),
                "output": json.dumps(result, default=str),
            })

    fallback = _fallback_verdict_from_tools(all_tool_results)
    if last_text and not all_tool_results:
        fallback["thesis"] = last_text[:2000]
        fallback["explanation_short"] = last_text[:300]
    fallback["_llm_usage"] = {
        "model": resolved.model,
        "provider": "openai",
        "use_case": resolved.use_case,
        "tier": resolved.tier,
    }
    return fallback


def run_llm_agentic(
    *,
    use_case: str,
    system: str,
    initial_message: str,
    tools: list[dict[str, Any]],
    tool_executor: Any,
    max_iterations: int = 7,
    terminal_tool: str = "finalize_report",
    model: str | None = None,
) -> dict[str, Any]:
    resolved = resolve_llm(use_case, legacy_model=model)
    if resolved.provider == "anthropic":
        return call_claude_agentic(
            system=system,
            initial_message=initial_message,
            tools=tools,
            tool_executor=tool_executor,
            max_iterations=max_iterations,
            terminal_tool=terminal_tool,
            model=resolved.model,
        )
    return _run_openai_agentic(
        resolved=resolved,
        system=system,
        initial_message=initial_message,
        tools=tools,
        tool_executor=tool_executor,
        max_iterations=max_iterations,
        terminal_tool=terminal_tool,
    )
