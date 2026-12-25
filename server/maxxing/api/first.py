"""The first start's own routes (kokpit_first.py, kokpit_lan.py). See docs/dev/API.md#first-start."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import kokpit_first as first
from .. import kokpit_lan as lan
from ..kokpit_models import ModelError
from ..security import require_auth

router = APIRouter(prefix="/api/first", tags=["first"], dependencies=[Depends(require_auth)])


_door: asyncio.DatagramTransport | None = None      # what answers the app looking for this Hub


async def startup() -> None:
    global _door
    _door = await lan.answer()


async def shutdown() -> None:
    if _door is not None:
        _door.close()


class ModelIn(BaseModel):
    model: str = Field(min_length=1, max_length=200)


async def _do(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except (first.FirstError, ModelError) as e:
        raise HTTPException(409, detail={"error": "refused", "message": str(e)}) from None


@router.get("")
async def state():
    return await first.state()


@router.post("/scan")
async def scan():
    """The machines of the home network that answer, asked for by the owner."""
    return {"machines": await lan.scan()}


@router.post("/pull")
async def pull(body: ModelIn):
    return await _do(first.pull, body.model.strip())


@router.post("/choose")
async def choose(body: ModelIn):
    return await _do(first.choose, body.model.strip())
