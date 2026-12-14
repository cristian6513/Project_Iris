"""Executed as a file by Hermes' Python; deliberately imports no Iris modules.

A turn lost while Hermes' gateway restarted mid-answer is fenced ``unknown`` and blocks its
session: every later message is admitted to the queue behind it and refused with
``unknown_execution`` (Hermes 0.23 session authority). Hermes' own recovery is ``hermes sessions
discard <session>`` (``hermes_cli/sessions_discard.py``): resume the session on the running gateway
and acknowledge the exact lost admission with ``prompt.resolve_unknown``. The lost input is never
replayed.

Iris does the same through the same gateway calls, plus one thing the command does not: the
messages the person sent afterwards were each answered «no respondió» in Iris, yet they stay
queued, so once the head is acknowledged they would all run in a row, unseen. They are retired
with ``prompt.cancel`` first, while the lost head still holds the queue, and only then is the
head acknowledged.

Only an already running gateway is dialled (discovery never starts one), and nothing is done
unless the session really has a lost turn. Prints one line ``IRIS_LOST_TURN=<json>``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path


def _emit(payload: dict) -> None:
    print("IRIS_LOST_TURN=" + json.dumps(payload, ensure_ascii=False), flush=True)


async def _run(session: str, apply: bool) -> dict:
    from hermes_cli.gateway_client import GatewayClientError, connect_gateway
    from hermes_cli.gateway_runtime import attachable, discover_gateway_endpoint, gateway_profile_home
    from hermes_constants import get_hermes_home

    home = gateway_profile_home(get_hermes_home())
    # Right after a restart the owner answers HTTP before its control socket reports «ready»:
    # wait a little for that, never start one.
    for _ in range(40):
        found = await asyncio.to_thread(discover_gateway_endpoint, home)
        if found.state != "starting":
            break
        await asyncio.sleep(0.5)
    if not attachable(found) or found.state != "ready":
        return {"ok": False, "reason": "gateway_unavailable", "state": str(found.state)}
    async with connect_gateway(endpoint=found.endpoint) as client:
        snapshot = await client.rpc("session.resume", session_id=session, omit_messages=True)
        runtime_id = snapshot.get("session_id") or snapshot.get("stored_session_id") or session
        pending = [row for row in snapshot.get("pending") or [] if isinstance(row, dict)]
        unknown = [row for row in pending if row.get("status") == "unknown"]
        queued = [row for row in pending if row.get("status") == "queued"]
        result = {"ok": True, "lost": len(unknown), "queued": len(queued), "discarded": 0, "cancelled": 0}
        if not unknown or not apply:
            return result
        for row in queued:
            try:
                await client.rpc("prompt.cancel", session_id=runtime_id, admission_id=row["admission_id"])
                result["cancelled"] += 1
            except GatewayClientError as exc:
                result.setdefault("cancel_errors", []).append(str(exc)[:120])
        for row in unknown:
            await client.rpc("prompt.resolve_unknown", session_id=runtime_id, admission_id=row["admission_id"],
                             execution_generation=row["execution_generation"])
            result["discarded"] += 1
        return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hermes-root", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--apply", action="store_true", help="Recover; without it only report")
    args = parser.parse_args()
    root = str(Path(args.hermes_root).resolve())
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        payload = asyncio.run(_run(args.session, args.apply))
    except Exception as exc:  # noqa: BLE001 - one bounded line for Core, never a traceback with paths
        name = type(exc).__name__
        reason = str(exc)[:160] if name in {"GatewayClientError", "GatewayUnavailableError"} else ""
        payload = {"ok": False, "reason": "gateway_error", "error": name, "detail": reason}
    _emit(payload)
    return 0 if payload.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
