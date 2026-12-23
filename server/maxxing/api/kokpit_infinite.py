"""Kokpit Infinite (owner only): sealed conversations. This file and kokpit_infinite.py only carry what the page and the
protected process seal; see docs/kokpit/INFINITE.md for what that covers and what it does not."""
from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from .. import kokpit_infinite as infinite
from ..security import require_auth

router = APIRouter(prefix="/api/kokpit/infinite", tags=["kokpit"], dependencies=[Depends(require_auth)])


def _http(e: infinite.InfiniteError) -> HTTPException:
    return HTTPException(e.status, detail={"error": e.code, "message": e.message})


async def _run(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except infinite.InfiniteError as e:
        raise _http(e) from None


async def _wait(coming):
    try:
        return await coming
    except infinite.InfiniteError as e:
        raise _http(e) from None


async def _body(request: Request) -> dict:
    """Its size is capped by bodylimit.ROUTES."""
    try:
        data = json.loads(await request.body() or b"{}")
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise HTTPException(422, detail={"error": "invalid", "message": "A JSON object is needed"})
    return data


async def shutdown() -> None:
    await infinite.close_all()


@router.get("")
async def overview():
    from .. import agent_guard
    missing = set((await asyncio.to_thread(agent_guard.available))["missing"])
    return {"models": await infinite.models(), "box": missing <= {"socat"},      # the sandbox here has no network to relay
            "vault": await _run(infinite.vault), "saved": await _run(infinite.saved)}


# ---- an open conversation ----------------------------------------------------------------------------------------------
@router.post("/rooms")
async def open_room(request: Request):
    return await _wait(infinite.open_room((await _body(request)).get("pub")))


@router.post("/rooms/{sid}/ping")
async def ping(sid: str):
    await _wait(_ping(sid))
    return {"ok": True}


async def _ping(sid: str) -> None:
    try:
        await infinite.room(sid).write({"op": "ping"})
    except OSError:
        raise infinite.InfiniteError(404, "closed", "This Infinite conversation is closed") from None


@router.delete("/rooms/{sid}")
async def close_room(sid: str):
    """`forgotten`: the process is gone and the model's server confirmed that it dropped the conversation."""
    return {"forgotten": await infinite.close_room(sid)}


async def _relay(room: infinite.Room, line: dict) -> AsyncIterator[bytes]:
    async for got in room.ask(line):
        yield json.dumps(got).encode() + b"\n"


async def _sealed(sid: str, request: Request, op: str) -> StreamingResponse:
    body = await _body(request)
    room = await _wait(_room(sid))
    line = {"op": op, "n": body.get("n"), "ct": body.get("ct")}
    if op == "ask":
        line |= await _wait(infinite.target(str(body.get("model") or "")))
    return StreamingResponse(_relay(room, line), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


async def _room(sid: str) -> infinite.Room:
    return infinite.room(sid)


@router.post("/rooms/{sid}/ask")
async def ask(sid: str, request: Request):
    """{model, n, ct}: the model's name is not sealed (the Hub finds its server), everything said is."""
    return await _sealed(sid, request, "ask")


@router.post("/rooms/{sid}/file")
async def file(sid: str, request: Request):
    return await _sealed(sid, request, "file")


# ---- what was saved ----------------------------------------------------------------------------------------------------
@router.post("/vault")
async def new_vault(request: Request):
    return await _run(infinite.new_vault, await _body(request))


@router.delete("/vault")
async def forget_all():
    await _run(infinite.forget_all)
    return {"ok": True}


@router.get("/saved/{cid}")
async def read(cid: str):
    return await _run(infinite.read, cid)


@router.put("/saved/{cid}")
async def save(cid: str, request: Request):
    await _run(infinite.save, cid, await _body(request))
    return {"ok": True}


@router.delete("/saved/{cid}")
async def remove(cid: str):
    await _run(infinite.remove, cid)
    return {"ok": True}
