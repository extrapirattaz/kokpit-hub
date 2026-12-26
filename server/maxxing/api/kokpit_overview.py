"""The services of the home page (kokpit_services.py), the Debug page (kokpit_debug.py) and the models made for VS Code
(kokpit_models.py): the owner only."""
from __future__ import annotations

import asyncio
import subprocess

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import kokpit_chat as chat
from .. import kokpit_debug as debug
from .. import kokpit_models as models
from .. import kokpit_services as services
from .. import logsearch
from ..security import require_auth

router = APIRouter(prefix="/api/kokpit", dependencies=[Depends(require_auth)])


class ModelIn(BaseModel):
    model: str = Field(max_length=200)
    context: int = Field(0, ge=0, le=16_777_216)     # 0: the widest it can take
    name: str = Field("", max_length=120)
    vscode: bool = False


def _refused(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"error": code, "message": message})


@router.get("/services")
async def overview():
    return await asyncio.to_thread(services.overview)


@router.post("/services/{key}/{action}")
async def act(key: str, action: str):
    try:
        await asyncio.to_thread(services.act, key, action)
    except (KeyError, ValueError):
        raise _refused(404, "not_found", "Unknown service or action") from None
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        raise _refused(502, "failed", str(e)[:300]) from None
    return {"ok": True}


@router.get("/services/{key}/journal")
async def journal(key: str):
    try:
        return {"text": await asyncio.to_thread(services.journal, key)}
    except KeyError:
        raise _refused(404, "not_found", "Unknown service") from None
    except (OSError, subprocess.SubprocessError) as e:
        raise _refused(502, "failed", str(e)[:300]) from None


@router.get("/debug")
async def debug_view(since: str = "24h", level: str = "warning", q: str = Query("", max_length=logsearch.Q_MAX)):
    try:
        return await asyncio.to_thread(debug.overview, since, level, q)
    except ValueError:
        raise _refused(400, "invalid", "Unknown period or level") from None


async def _run(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except models.ModelError as e:
        raise _refused(422, "invalid", str(e)) from None


@router.get("/vscode")
async def vscode():
    """What VS Code should show: asked every minute by the Windows app."""
    return {"models": await asyncio.to_thread(models.listed)}


@router.get("/models/choices")
async def choices():
    return {"models": await chat.own_models()}


@router.get("/models/details")
async def details(model: str):
    return await _run(models.details, model, await chat.own_models())


@router.post("/models")
async def make(body: ModelIn):
    return await _run(models.make, body.model, body.context, body.name, body.vscode, await chat.own_models())


@router.delete("/vscode")
async def unlist(model: str):
    await asyncio.to_thread(models.unlist, model)
    return {"ok": True}
