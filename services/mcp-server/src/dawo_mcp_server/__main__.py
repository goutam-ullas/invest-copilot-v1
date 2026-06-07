"""Dawo MCP server — a thin stdio proxy to the Dawo HTTP tools API.

No Dawo logic lives here: it lists tools from GET /engines/tools/list and
forwards calls to POST /engines/tools/execute, authenticated by the user's own
Dawo Pro API key (X-Dawo-Key). Runs on the user's machine (e.g. Claude Desktop).

Config (env):
  DAWO_API_KEY   required — a `dwo_…` key minted in the Dawo web app (Pro).
  DAWO_BASE_URL  optional — defaults to the production API.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
import mcp.types as types

BASE_URL = os.environ.get("DAWO_BASE_URL", "https://api-morning-silence-6501.fly.dev").rstrip("/")
API_KEY = os.environ.get("DAWO_API_KEY", "").strip()

server = Server("dawo")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=BASE_URL, timeout=120.0, headers={"X-Dawo-Key": API_KEY})


def _auth_hint(status: int) -> str:
    if status in (401, 403):
        return ("Your Dawo API key is invalid, revoked, or your plan is no longer Pro. "
                "Mint a fresh key in the Dawo web app (Settings → API keys).")
    if status == 503:
        return "The Dawo tools API is temporarily unavailable. Try again shortly."
    return f"Dawo API error (HTTP {status})."


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    async with _client() as client:
        resp = await client.get("/engines/tools/list")
    if resp.status_code != 200:
        raise RuntimeError(_auth_hint(resp.status_code))
    out: list[types.Tool] = []
    for t in (resp.json().get("tools") or []):
        out.append(types.Tool(
            name=t["name"],
            description=t.get("description") or "",
            inputSchema=t.get("input_schema") or {"type": "object", "properties": {}},
        ))
    return out


@server.call_tool()
async def call_tool(name: str, arguments: dict | None) -> list[types.TextContent]:
    async with _client() as client:
        resp = await client.post("/engines/tools/execute", json={"tool": name, "params": arguments or {}})
    if resp.status_code != 200:
        raise RuntimeError(_auth_hint(resp.status_code))
    return [types.TextContent(type="text", text=json.dumps(resp.json(), indent=2, default=str))]


def main() -> None:
    if not API_KEY:
        print(
            "DAWO_API_KEY is required. Mint a key in the Dawo web app "
            "(Settings → API keys) and set it in your MCP host config.",
            file=sys.stderr,
        )
        sys.exit(1)

    async def _run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(_run())


if __name__ == "__main__":
    main()
