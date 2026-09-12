# app/mcp/server.py
"""Dawo's hosted MCP server (connector plan, week one, 2026-09-11).

Streamable HTTP on POST /mcp: JSON-RPC 2.0, one request per POST, plain JSON
responses (a server may answer without an event stream; GET /mcp is 405).
Implemented directly on FastAPI rather than through the SDK's session manager
so it runs inside the existing API process on Fly with the engines in-process,
and so every branch is testable with the TestClient.

Identity: the bearer token is a Supabase access token, validated the way the
web app's requests are (`supabase_auth.decode_access_token`); every tool runs
as that user. No API keys on this surface. An unauthenticated request gets
401 with the protected-resource metadata pointer both directories look for.

Tools: the product's eight, each with a title and a read-only or destructive
hint, each returning figures with their dates and sources, none a verdict.
The legacy verdict tools on /engines/tools stay off this surface.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from ..core.config import settings
from ..security.supabase_auth import _extract_bearer_token, decode_access_token

log = logging.getLogger(__name__)
router = APIRouter()

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "dawo", "title": "Dawo", "version": "1.0.0"}
RESEARCH_LINE = "Research, not advice: Dawo executes nothing and recommends nothing; every figure is dated with its source, and the view is the user's to write."
REFUSAL = ("Dawo does not trade, move money or pick stocks. It shows what you own, what each price needs, "
           "what a change would cost, and keeps the view you write down.")
# Supabase's authorization server issues only its own scopes (no custom
# ones), so the resource advertises exactly what the server supports;
# read/write is decided by the tool, not the scope.
SCOPES = ["openid", "email", "profile", "offline_access"]


def public_base(request: Request) -> str:
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or "mcp.dawo.ai"
    proto = request.headers.get("x-forwarded-proto") or ("https" if "localhost" not in host else "http")
    return f"{proto}://{host}"


def authorization_server() -> str:
    return f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1"


def resource_metadata(request: Request) -> dict:
    base = public_base(request)
    return {
        "resource": f"{base}/mcp",
        "authorization_servers": [authorization_server()],
        "bearer_methods_supported": ["header"],
        "scopes_supported": SCOPES,
        "resource_name": "Dawo",
        "resource_documentation": "https://www.dawo.ai/methodology",
    }


# --- tools -------------------------------------------------------------------

def _sym(params: dict) -> str:
    s = str(params.get("symbol") or "").strip().upper()
    if not s or len(s) > 12:
        raise ValueError("a ticker symbol is required")
    return s


def t_get_read(user_id: str, p: dict) -> dict:
    from ..engines.drivers.consultation import consult
    out = consult(_sym(p), p.get("region") or "us", user_id=user_id)
    if not out.get("ok"):
        return {"ok": False, "symbol": _sym(p), "detail": f"No read yet for {_sym(p)}: {out.get('reason') or 'no structure'}. One is authored on first open in the app, under the daily cap."}
    keep = ("symbol", "structure", "expectations", "drivers", "fragile", "price", "evidence", "occasion", "watches", "events", "sensitivities")
    # Release 2: the frontier and the bar in dollars ride along (cached an hour per name).
    extra: dict = {}
    try:
        from ..engines.drivers.frontier import compute as _frontier
        fx = _frontier(_sym(p), p.get("region") or "us")
        if fx.get("ok"):
            extra = {"frontier": fx.get("frontier"), "scale": fx.get("scale")}
    except Exception:
        extra = {}
    return {**{k: out.get(k) for k in keep if k in out}, **extra,
            "how_to_read": ("'Price needs' is the first-year rate on a path fading to the long-run rate, with the other drivers at trend. "
                            "'frontier' prices a grid of the two most sensitive drivers (cells within 2% of spot are the line the price sits on); "
                            "'scale' compounds the driver's revenue line along the bar and along the trend, beside figures its counterparties stated, which Dawo never divides. "
                            "Sensitivities shift a driver's whole path (every year) by the shock and report the price either way; "
                            "the reprice tool sets only the first-year rate, so it moves the price less than a sensitivity of the same size."),
            "note": RESEARCH_LINE}


def t_reprice(user_id: str, p: dict) -> dict:
    from ..engines.drivers.reprice import reprice
    values = p.get("values") or {}
    if not isinstance(values, dict) or not values:
        raise ValueError("values: a mapping of driver_id to a rate, e.g. {\"data_center_revenue_growth\": 0.30}; a growth rate is the first-year rate")
    clean = {str(k): float(v) for k, v in values.items()}
    out = reprice(_sym(p), clean, p.get("region") or "us")
    # The app's stance band ('add' above +15%, 'trim' below -15%) is a capture
    # prompt inside the product; on a connector it reads as a recommendation,
    # so it is replaced by the plain gap and never sent.
    out = {k: v for k, v in out.items() if k not in ("stance", "stance_basis", "stance_action")}
    price, spot = out.get("price"), out.get("spot")
    if price and spot:
        out["gap_vs_spot"] = {"pct": round((float(price) - float(spot)) / float(spot), 4),
                              "basis": "the model price at your rates against today's spot; a figure, not a stance"}
    return {**out, "your_values": clean,
            "how_to_read": ("A typed growth rate is the first-year rate on a path that fades to the model's long-run rate; "
                            "the read's sensitivities instead shift a driver's whole path by the shock, so the two are not "
                            "directly comparable."),
            "note": RESEARCH_LINE}


def t_list_holdings(user_id: str, p: dict) -> dict:
    from ..engines.drivers.coverage import conviction_coverage
    return {**conviction_coverage(user_id, p.get("region") or "us"), "note": RESEARCH_LINE}


def t_true_exposure(user_id: str, p: dict) -> dict:
    from ..engines.transition.position import true_concentration
    return {**true_concentration(user_id), "note": RESEARCH_LINE}


def t_price_a_cut(user_id: str, p: dict) -> dict:
    from ..engines.transition.path import cost_to_reduce
    w = float(p.get("to_weight"))
    if not (0.0 <= w < 1.0):
        raise ValueError("to_weight is a fraction of the portfolio between 0 and 1, e.g. 0.10")
    return {**cost_to_reduce(user_id, _sym(p), w), "note": "The figure, not an instruction. " + RESEARCH_LINE}


def t_get_watches(user_id: str, p: dict) -> dict:
    from ..db import get_engine
    from ..engines.drivers.watches import watches_for
    with get_engine().connect() as conn:
        rows = watches_for(conn, _sym(p), p.get("region") or "us")
    return {"symbol": _sym(p), "watches": rows, "note": RESEARCH_LINE}


def t_get_ledger(user_id: str, p: dict) -> dict:
    from ..engines.drivers.read_ledger import public_reads
    out = public_reads(p.get("region") or "us", limit=2000)
    sym = str(p.get("symbol") or "").strip().upper()
    rows = [r for r in out.get("rows", []) if not sym or r["symbol"] == sym]
    return {"counts": out.get("counts"), "rule": out.get("rule"), "rows": rows[: int(p.get("limit") or 200)],
            "note": "What each read said the price needed, sealed on the day, and what the company printed next."}


def t_record_view(user_id: str, p: dict) -> dict:
    from ..engines.examined_conviction import record_examined_conviction
    stance = str(p.get("stance") or "").lower()
    if stance not in ("hold", "add", "trim", "exit"):
        raise ValueError("stance must be one of hold, add, trim, exit — the user's own call")
    reason = str(p.get("reason") or "").strip()
    if len(reason) < 12:
        raise ValueError("reason: the user's own words, at least twelve characters")
    # A structured revisit (driver + comparator + threshold) is what the daily
    # check fires on; words alone are kept but cannot fire. The note says which.
    driver = str(p.get("revisit_driver_id") or "").strip() or None
    comparator = str(p.get("revisit_comparator") or "").strip() or None
    threshold = p.get("revisit_threshold")
    relative = bool(p.get("revisit_relative_to_bar"))
    if relative and driver:
        # Relative to the bar: the threshold is what the price needs on the
        # day of the print (from the read ledger), so none is given here;
        # "below the bar" is the default direction.
        comparator = comparator or "<"
        threshold = 0.0 if threshold is None else threshold
    structured = bool(driver and comparator in ("<", ">") and threshold is not None)
    if driver and not structured:
        raise ValueError("a structured revisit needs revisit_driver_id, revisit_comparator ('<' or '>') and revisit_threshold as a fraction, e.g. 0.24")
    out = record_examined_conviction(user_id, _sym(p), stance_action=stance, reason=reason,
                                     revisit_condition=(p.get("revisit_condition") or None),
                                     revisit_driver_id=driver if structured else None,
                                     revisit_metric=f"driver:{driver}" if structured else None,
                                     revisit_comparator=comparator if structured else None,
                                     revisit_threshold=float(threshold) if structured else None,
                                     revisit_unit="pct" if structured else None,
                                     revisit_relative_to_bar=bool(structured and relative),
                                     trigger_provenance="pull", source_artifact="connector",
                                     region=p.get("region") or "us")
    recorded = {"symbol": _sym(p), "stance": stance, "reason": reason, "revisit_condition": p.get("revisit_condition"),
                "revisit_trigger": ({"driver_id": driver, "comparator": comparator,
                                     **({"relative_to_bar": True} if relative else {"threshold": float(threshold)})} if structured else None)}
    note = ("Recorded as the user's view with a trigger: Dawo compares the next print for that driver against what the price needs on the day it prints and raises it on Today when it falls short."
            if structured and relative else
            "Recorded as the user's view with a trigger: Dawo compares the next print for that driver against the threshold and raises it on Today when it crosses."
            if structured else
            "Recorded as the user's view, in words. Words are kept but cannot fire: to make Dawo watch a print, give revisit_driver_id, revisit_comparator and revisit_threshold.")
    return {**out, "recorded": recorded, "note": note}


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


SYMBOL = {"symbol": {"type": "string", "description": "Ticker symbol, e.g. NVDA"}}
REGION = {"region": {"type": "string", "description": "Market region, default us", "default": "us"}}

TOOLS: list[dict[str, Any]] = [
    {"name": "get_read", "title": "Get the read on a name",
     "description": "The read for one name the user holds: for each driver the company reports, the last print with its date, the driver's own trend, the rate today's price needs it to run at, and where the evidence in filings and calls leans, with sources. Call this when the user asks what a price needs, what a company's drivers are doing, or for Dawo's read. " + RESEARCH_LINE,
     "inputSchema": _schema({**SYMBOL, **REGION}, ["symbol"]),
     "annotations": {"title": "Get the read on a name", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
     "handler": t_get_read},
    {"name": "reprice", "title": "Reprice on the user's own rates",
     "description": "Reprice a name's read on rates the user believes for one or more drivers; the rest stay at their trend. Returns the price at those rates against today's, with the rates echoed back. A growth rate is the first-year rate. Call this when the user says what they believe a driver will do. " + RESEARCH_LINE,
     "inputSchema": _schema({**SYMBOL, "values": {"type": "object", "description": "driver_id -> rate as a fraction, e.g. {\"data_center_revenue_growth\": 0.30}", "additionalProperties": {"type": "number"}}, **REGION}, ["symbol", "values"]),
     "annotations": {"title": "Reprice on the user's own rates", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
     "handler": t_reprice},
    {"name": "list_holdings", "title": "List the user's holdings",
     "description": "The user's holdings with weights, and for each whether a read exists and whether the user has recorded a view. Call this first when the user asks about their portfolio or which names have no view yet. " + RESEARCH_LINE,
     "inputSchema": _schema({**REGION}, []),
     "annotations": {"title": "List the user's holdings", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
     "handler": t_list_holdings},
    {"name": "true_exposure", "title": "True exposure to the largest company",
     "description": "The user's largest single company as a share of the portfolio, counting unvested grants and what their funds hold of it, with the parts. Call this when the user asks how concentrated they are or what their broker's number leaves out. " + RESEARCH_LINE,
     "inputSchema": _schema({}, []),
     "annotations": {"title": "True exposure to the largest company", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
     "handler": t_true_exposure},
    {"name": "price_a_cut", "title": "Price cutting a name to a weight",
     "description": "What reducing one holding to a given share of the portfolio would cost: which lots, the realised gain, the estimated tax, lot by lot in the order with the least tax. The figure, never an instruction. Call this when the user asks what it would cost to reduce a position. " + RESEARCH_LINE,
     "inputSchema": _schema({**SYMBOL, "to_weight": {"type": "number", "description": "Target share of the portfolio as a fraction, e.g. 0.10"}}, ["symbol", "to_weight"]),
     "annotations": {"title": "Price cutting a name to a weight", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
     "handler": t_price_a_cut},
    {"name": "get_watches", "title": "Get the watches on a name",
     "description": "The conditions being watched on a name (a driver's next print, customers' spending, an official series), each with its last print, its source and whether it has fired. Call this when the user asks what would change the picture. " + RESEARCH_LINE,
     "inputSchema": _schema({**SYMBOL, **REGION}, ["symbol"]),
     "annotations": {"title": "Get the watches on a name", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
     "handler": t_get_watches},
    {"name": "get_ledger", "title": "Get the read ledger",
     "description": "Dawo's public ledger: for each past read and driver, the rate the price needed on that date, sealed with a digest, and what the company printed next (above, below, at, or pending). Optionally for one name. Call this when the user asks how Dawo's reads have held up. " + RESEARCH_LINE,
     "inputSchema": _schema({"symbol": {"type": "string", "description": "Optional ticker to filter"}, "limit": {"type": "integer", "default": 200}, **REGION}, []),
     "annotations": {"title": "Get the read ledger", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
     "handler": t_get_ledger},
    {"name": "record_view", "title": "Record the user's view on a name",
     "description": "Record the user's own view on a name they hold: their stance (hold, add, trim, exit), their reason in their own words, and what would change their mind. When the user names a driver and a rate ('revisit if the next data-center print is under 24%'), pass revisit_driver_id, revisit_comparator and revisit_threshold so Dawo watches that print; when they mean 'if it misses what the price needs', pass revisit_driver_id with revisit_relative_to_bar true. Words alone are kept but cannot fire. Only call this when the user states their own view; never invent one. " + RESEARCH_LINE,
     "inputSchema": _schema({**SYMBOL, "stance": {"type": "string", "enum": ["hold", "add", "trim", "exit"]}, "reason": {"type": "string", "description": "The user's reason, in their words"},
                            "revisit_condition": {"type": "string", "description": "Optional: what would change their mind, in words"},
                            "revisit_driver_id": {"type": "string", "description": "Optional trigger: a driver_id from the read (e.g. data_center_revenue_growth); with the two fields below, Dawo watches that driver's next print"},
                            "revisit_comparator": {"type": "string", "enum": ["<", ">"], "description": "Fires when the next print is below (<) or above (>) the threshold"},
                            "revisit_threshold": {"type": "number", "description": "The rate as a fraction, e.g. 0.24 for 24%. Omit when revisit_relative_to_bar is true."},
                            "revisit_relative_to_bar": {"type": "boolean", "description": "Compare the next print to what the price needs on the day it prints (the read's 'price needs' for that driver, as recorded that day) instead of a fixed number. Preferred when the user says 'if it misses what the price needs'."},
                            **REGION}, ["symbol", "stance", "reason"]),
     "annotations": {"title": "Record the user's view on a name", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
     "handler": t_record_view},
]
_BY_NAME: dict[str, dict] = {t["name"]: t for t in TOOLS}


def tool_listing() -> list[dict]:
    return [{k: v for k, v in t.items() if k != "handler"} for t in TOOLS]


# --- JSON-RPC over Streamable HTTP ---------------------------------------------

def _rpc_error(id_: Any, code: int, message: str, status: int = 200) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}, status_code=status)


def _unauthorized(request: Request, reason: str) -> Response:
    meta = f"{public_base(request)}/.well-known/oauth-protected-resource"
    return JSONResponse({"error": "unauthorized", "detail": reason},
                        status_code=401,
                        headers={"WWW-Authenticate": f'Bearer resource_metadata="{meta}", error="invalid_token"'})


def _user_from(request: Request) -> tuple[str | None, str | None]:
    token = _extract_bearer_token(request.headers.get("authorization"))
    if not token:
        return None, "missing bearer token"
    try:
        claims = decode_access_token(token)
    except Exception as e:
        return None, f"invalid token: {getattr(e, 'detail', None) or e}"
    uid = str(claims.get("sub") or "")
    return (uid or None), (None if uid else "token has no subject")


def _call(name: str, params: dict, user_id: str) -> dict:
    tool = _BY_NAME.get(name)
    if tool is None:
        return {"isError": True, "content": [{"type": "text", "text": f"unknown tool {name}"}]}
    t0 = time.time()
    ok = True
    try:
        result = tool["handler"](user_id, params or {})
        import json
        return {"content": [{"type": "text", "text": json.dumps(result, default=str)}], "structuredContent": result, "isError": False}
    except ValueError as e:
        ok = False
        return {"isError": True, "content": [{"type": "text", "text": str(e)}]}
    except Exception as e:
        ok = False
        log.exception("mcp tool %s failed: %s", name, e)
        return {"isError": True, "content": [{"type": "text", "text": f"{name} could not run: {e}"}]}
    finally:
        try:
            from ..engines.tool_api_usage import record_call
            record_call(user_id, f"mcp:{name}", ok=ok, duration_ms=int((time.time() - t0) * 1000), auth_mode="oauth")
        except Exception:
            pass


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource(request: Request) -> dict:
    """RFC 9728: where a client finds the authorization server for this resource."""
    return resource_metadata(request)


@router.get("/mcp/health")
def mcp_health() -> dict:
    return {"ok": True, "server": SERVER_INFO, "protocol": PROTOCOL_VERSION, "tools": [t["name"] for t in TOOLS],
            "authorization_server": authorization_server()}


@router.get("/mcp")
def mcp_get() -> Response:
    # No server-initiated stream is offered; the spec allows 405 here.
    return Response(status_code=405, headers={"Allow": "POST"})


@router.post("/mcp")
async def mcp_post(request: Request) -> Response:
    try:
        body = await request.json()
    except Exception:
        return _rpc_error(None, -32700, "parse error", 400)
    if not isinstance(body, dict):
        return _rpc_error(None, -32600, "one request per POST", 400)
    method = body.get("method")
    id_ = body.get("id")
    params = body.get("params") or {}

    # Discovery is open; everything that touches a user's book needs the token.
    if method == "initialize":
        return JSONResponse({"jsonrpc": "2.0", "id": id_, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
            "instructions": ("Dawo is the desk over the stocks a person owns: what each price needs from the drivers the company reports, "
                             "what a change would cost, and the view the person writes down. " + RESEARCH_LINE + " " + REFUSAL),
        }})
    if method == "notifications/initialized":
        return Response(status_code=202)
    if method == "ping":
        return JSONResponse({"jsonrpc": "2.0", "id": id_, "result": {}})
    if method == "tools/list":
        return JSONResponse({"jsonrpc": "2.0", "id": id_, "result": {"tools": tool_listing()}})
    if method == "tools/call":
        user_id, reason = _user_from(request)
        if not user_id:
            return _unauthorized(request, reason or "unauthorized")
        name = str(params.get("name") or "")
        return JSONResponse({"jsonrpc": "2.0", "id": id_, "result": _call(name, params.get("arguments") or {}, user_id)})
    if method in ("resources/list", "prompts/list"):
        key = "resources" if method == "resources/list" else "prompts"
        return JSONResponse({"jsonrpc": "2.0", "id": id_, "result": {key: []}})
    return _rpc_error(id_, -32601, f"method not found: {method}")
