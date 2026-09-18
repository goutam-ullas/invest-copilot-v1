from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from urllib.parse import parse_qs

import requests
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from ..engines.drivers import operator_control as OC

log = logging.getLogger(__name__)

router = APIRouter(prefix="/slack", tags=["slack"])


def _csv_env(*names: str) -> set[str]:
    raw = ""
    for name in names:
        raw = (os.getenv(name) or "").strip()
        if raw:
            break
    return {x.strip() for x in raw.split(",") if x.strip()}


def _signing_secret() -> str:
    return (os.getenv("SLACK_SIGNING_SECRET") or "").strip()


def _verify_signature(raw_body: bytes, headers) -> None:  # noqa: ANN001
    secret = _signing_secret()
    if not secret:
        raise HTTPException(status_code=503, detail="Slack signing secret is not configured")
    ts = str(headers.get("x-slack-request-timestamp") or headers.get("X-Slack-Request-Timestamp") or "")
    sig = str(headers.get("x-slack-signature") or headers.get("X-Slack-Signature") or "")
    try:
        ts_i = int(ts)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid Slack timestamp") from exc
    if abs(int(time.time()) - ts_i) > 60 * 5:
        raise HTTPException(status_code=401, detail="Stale Slack request")
    base = b"v0:" + ts.encode("utf-8") + b":" + raw_body
    expected = "v0=" + hmac.new(secret.encode("utf-8"), base, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(status_code=401, detail="Invalid Slack signature")


async def _verified_form(request: Request) -> dict[str, str]:
    raw = await request.body()
    _verify_signature(raw, request.headers)
    parsed = parse_qs(raw.decode("utf-8"), keep_blank_values=True)
    return {k: (v[0] if v else "") for k, v in parsed.items()}


def _authorized(actor: dict[str, str]) -> bool:
    users = _csv_env("INTEGRITY_SLACK_ALLOWED_USERS", "SLACK_ALLOWED_USERS")
    channels = _csv_env("INTEGRITY_SLACK_ALLOWED_CHANNELS", "SLACK_ALLOWED_CHANNELS")
    if users and actor.get("user_id") not in users:
        return False
    if channels and actor.get("channel_id") not in channels and actor.get("channel_name") not in channels:
        return False
    return True


def _slash_actor(form: dict[str, str]) -> dict[str, str]:
    return {
        "user_id": form.get("user_id") or "",
        "user_name": form.get("user_name") or "",
        "channel_id": form.get("channel_id") or "",
        "channel_name": form.get("channel_name") or "",
        "team_id": form.get("team_id") or "",
    }


def _payload_actor(payload: dict) -> dict[str, str]:
    user = payload.get("user") or {}
    channel = payload.get("channel") or {}
    team = payload.get("team") or {}
    return {
        "user_id": str(user.get("id") or ""),
        "user_name": str(user.get("username") or user.get("name") or ""),
        "channel_id": str(channel.get("id") or ""),
        "channel_name": str(channel.get("name") or ""),
        "team_id": str(team.get("id") or ""),
    }


def _post_response(response_url: str | None, text: str) -> None:
    if not response_url:
        return
    try:
        requests.post(
            response_url,
            json={"response_type": "ephemeral", "replace_original": False, "text": text[:3000]},
            timeout=10,
        ).raise_for_status()
    except Exception as e:
        log.warning("Slack operator response post failed: %s", e)


def _run_and_post(command_text: str, actor: dict[str, str], response_url: str | None) -> None:
    try:
        result = OC.run_command(command_text, source="slack", actor=actor)
        text = OC.format_result(result)
    except Exception as e:
        log.exception("Slack /dawo command failed: %s", e)
        text = f"*Dawo operator command failed*: `{str(e)[:300]}`"
    _post_response(response_url, text)


@router.post("/dawo/command")
async def dawo_slash_command(request: Request, background_tasks: BackgroundTasks):
    form = await _verified_form(request)
    actor = _slash_actor(form)
    if not _authorized(actor):
        return {"response_type": "ephemeral", "text": "You are not authorized to run Dawo operator commands from this Slack context."}
    text = str(form.get("text") or "").strip()
    if not text or text.split()[0].lower() in {"help", "-h", "--help"}:
        return {"response_type": "ephemeral", "text": OC.HELP_TEXT}
    response_url = form.get("response_url") or None
    background_tasks.add_task(_run_and_post, text, actor, response_url)
    return {"response_type": "ephemeral", "text": f"Queued `/dawo {text}`. I will post the result here when the engine finishes."}


def _command_from_action(action: dict) -> str | None:
    return OC.command_from_slack_action(action)


@router.post("/dawo/actions")
async def dawo_interactive_actions(request: Request, background_tasks: BackgroundTasks):
    form = await _verified_form(request)
    payload_raw = form.get("payload") or "{}"
    try:
        payload = json.loads(payload_raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Malformed Slack payload") from exc
    actor = _payload_actor(payload)
    if not _authorized(actor):
        return {"response_type": "ephemeral", "replace_original": False, "text": "You are not authorized to run Dawo operator commands from this Slack context."}
    actions = payload.get("actions") or []
    command_text = _command_from_action(actions[0] if actions else {})
    if not command_text:
        return {"response_type": "ephemeral", "replace_original": False, "text": "I did not recognize that Dawo action."}
    response_url = payload.get("response_url") or None
    background_tasks.add_task(_run_and_post, command_text, actor, response_url)
    return {"response_type": "ephemeral", "replace_original": False, "text": f"Queued `{command_text}`. I will post the result here when the engine finishes."}
