"""
Screenshot portfolio extraction engine.

Uses Claude Vision to extract positions or transactions from a screenshot
(broker page, spreadsheet, PDF table, etc.) into structured data.

Returns {"ok": bool, "format": "positions"|"transactions", "rows": [...], ...}
Never raises.
"""
from __future__ import annotations

import base64
import json
import logging
import os

log = logging.getLogger(__name__)

SCREENSHOT_EXTRACT_ENABLED = os.getenv("SCREENSHOT_EXTRACT_ENABLED", "1").lower() in ("1", "true", "yes")
SCREENSHOT_EXTRACT_MODEL = os.getenv("SCREENSHOT_EXTRACT_MODEL", "claude-haiku-4-5")

# ---------------------------------------------------------------------------
# Tool definitions — Claude picks which to call based on the image content
# ---------------------------------------------------------------------------

_TOOL_POSITIONS = {
    "name": "extract_positions",
    "description": "Extract portfolio holdings/positions from the image. Use when the image shows a snapshot of current holdings (symbols with quantities and optionally cost basis or market value).",
    "input_schema": {
        "type": "object",
        "properties": {
            "rows": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "Ticker symbol (e.g. AAPL). Uppercase, no exchange prefix."},
                        "qty": {"type": "number", "description": "Number of shares/units held."},
                        "avg_cost": {"type": "number", "description": "Average cost basis per share. 0 if not visible."},
                    },
                    "required": ["symbol", "qty"],
                },
            },
        },
        "required": ["rows"],
    },
}

_TOOL_TRANSACTIONS = {
    "name": "extract_transactions",
    "description": "Extract trade history/transactions from the image. Use when the image shows a list of buy/sell trades with dates.",
    "input_schema": {
        "type": "object",
        "properties": {
            "rows": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "symbol": {"type": "string", "description": "Ticker symbol (e.g. AAPL). Uppercase, no exchange prefix."},
                        "action": {"type": "string", "enum": ["buy", "sell"], "description": "Trade direction."},
                        "qty": {"type": "number", "description": "Number of shares traded."},
                        "price": {"type": "number", "description": "Price per share at trade."},
                        "trade_date": {"type": "string", "description": "Trade date in YYYY-MM-DD format."},
                    },
                    "required": ["symbol", "action", "qty", "price", "trade_date"],
                },
            },
        },
        "required": ["rows"],
    },
}

_SYSTEM_PROMPT = """You are a portfolio data extraction assistant. You receive screenshots of portfolio holdings or trade histories from various sources (broker apps, spreadsheets, PDF statements, web pages).

Your job:
1. Determine if the image shows POSITIONS (current holdings) or TRANSACTIONS (trade history with buy/sell actions and dates).
2. Extract EVERY SINGLE visible row into structured data. Do NOT truncate or skip any rows — include all of them even if there are 50+.
3. Normalize data:
   - Ticker symbols: UPPERCASE, strip exchange prefixes (e.g. "NYSE:AAPL" → "AAPL", "MSFT.US" → "MSFT")
   - Numbers: strip currency symbols ($, €), commas, parentheses (negative)
   - Quantities: use absolute values
   - Dates: convert to YYYY-MM-DD format
   - Actions: normalize to "buy" or "sell" (e.g. "Purchase" → "buy", "Sold" → "sell")
4. If avg_cost is not visible but total cost basis is, divide by quantity.
5. If you cannot determine meaningful portfolio data from the image, return an empty rows array.

Call extract_positions for holdings snapshots, extract_transactions for trade histories."""


def extract_portfolio_from_screenshot(image_bytes: bytes, mime_type: str = "image/png") -> dict:
    """
    Extract portfolio data from a screenshot using Claude Vision.

    Args:
        image_bytes: Raw image bytes
        mime_type: Image MIME type (image/png, image/jpeg, etc.)

    Returns:
        {"ok": True, "format": "positions"|"transactions", "rows": [...], "row_count": N}
        or {"ok": False, "error": str}
    """
    if not SCREENSHOT_EXTRACT_ENABLED:
        return {"ok": True, "skipped": True, "reason": "feature_disabled"}

    try:
        from ..llm.registry import resolve_llm

        resolved = resolve_llm("screenshot_extract", legacy_model=SCREENSHOT_EXTRACT_MODEL)
        if resolved.provider == "openai":
            return _extract_with_openai(image_bytes, mime_type, resolved.model)

        from ..integrations.anthropic_client import get_anthropic_client

        client = get_anthropic_client()
        b64_data = base64.b64encode(image_bytes).decode("utf-8")

        response = client.messages.create(
            model=resolved.model,
            max_tokens=8192,
            system=_SYSTEM_PROMPT,
            tools=[_TOOL_POSITIONS, _TOOL_TRANSACTIONS],
            tool_choice={"type": "any"},
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": mime_type,
                                "data": b64_data,
                            },
                        },
                        {
                            "type": "text",
                            "text": "Extract the portfolio data from this screenshot. Identify whether it shows current positions/holdings or transaction history, and extract all visible rows.",
                        },
                    ],
                }
            ],
        )

        # Extract tool result
        for block in response.content:
            if block.type == "tool_use":
                tool_name = block.name
                data = block.input
                rows = data.get("rows", [])

                fmt = "positions" if tool_name == "extract_positions" else "transactions"
                log.info("screenshot_extract: format=%s rows=%d", fmt, len(rows))
                return {
                    "ok": True,
                    "format": fmt,
                    "rows": rows,
                    "row_count": len(rows),
                }

        log.warning("screenshot_extract: no tool_use block in response")
        return {"ok": False, "error": "Could not extract portfolio data from this image. Try a clearer screenshot of a table with stock symbols and quantities."}

    except Exception as e:
        log.exception("screenshot_extract failed: %s", e)
        return {"ok": False, "error": str(e)}


def _extract_with_openai(image_bytes: bytes, mime_type: str, model: str) -> dict:
    from ..core.config import settings

    if not settings.OPENAI_API_KEY:
        return {"ok": False, "error": "OPENAI_API_KEY not set"}
    from openai import OpenAI

    b64_data = base64.b64encode(image_bytes).decode("utf-8")
    data_url = f"data:{mime_type};base64,{b64_data}"
    schema_hint = {
        "format": "positions or transactions",
        "rows": "array of extracted rows. For positions include symbol, qty, avg_cost when visible. For transactions include symbol, action, qty, price, trade_date.",
        "row_count": "integer number of rows extracted",
    }
    client = OpenAI(api_key=settings.OPENAI_API_KEY)
    response = client.responses.create(
        model=model,
        input=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": (
                            "Extract portfolio data from this screenshot. "
                            "Return ONLY valid JSON matching this hint:\n"
                            f"{json.dumps(schema_hint, indent=2)}"
                        ),
                    },
                    {"type": "input_image", "image_url": data_url},
                ],
            },
        ],
    )
    content = getattr(response, "output_text", None) or ""
    if not content:
        parts: list[str] = []
        for item in getattr(response, "output", []) or []:
            for block in getattr(item, "content", []) or []:
                txt = getattr(block, "text", None)
                if txt:
                    parts.append(str(txt))
        content = "\n".join(parts)
    try:
        data = json.loads(content)
    except Exception:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end <= start:
            return {"ok": False, "error": "Could not extract structured JSON from this image."}
        data = json.loads(content[start : end + 1])
    rows = data.get("rows") if isinstance(data, dict) else []
    if not isinstance(rows, list):
        rows = []
    fmt = str((data or {}).get("format") or "positions").strip().lower()
    if fmt not in {"positions", "transactions"}:
        fmt = "positions"
    log.info("screenshot_extract: provider=openai format=%s rows=%d", fmt, len(rows))
    return {"ok": True, "format": fmt, "rows": rows, "row_count": len(rows)}
