"""Folders of a computer kept the same as folders of this server (kokpit_sync.py): the owner's Windows app asks. The
requests of an exchange (plan, file, done, trash) only come here when the Rust front does not answer them itself."""
from __future__ import annotations

import asyncio
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .. import kokpit_projects as projects
from .. import kokpit_sync as sync
from .. import workspace
from ..security import require_auth

router = APIRouter(prefix="/api/kokpit/sync", dependencies=[Depends(require_auth)])


class PairIn(BaseModel):
    device: str
    dir: str
    shared: bool = False             # the shared folder of every computer, not a folder of its own
    project: str = ""                # the folder of this project: it is then kept on this computer too


class SharedIn(BaseModel):
    path: str


class PlanIn(BaseModel):
    files: dict[str, Any]
    unread: list[str] = []           # what the computer could not read: neither there nor removed


class FileIn(BaseModel):
    path: str
    data: str
    pc: Any = None
    srv: Any = None


class DoneIn(BaseModel):
    path: str
    pc: Any = None
    srv: Any = None


class TrashIn(BaseModel):
    path: str
    to: str
    srv: Any = None


async def _call(fn: Callable[..., Any], *args: Any) -> Any:
    try:
        return await asyncio.to_thread(fn, *args)
    except (sync.SyncError, projects.ProjectError, workspace.WorkspaceError) as e:
        raise HTTPException(e.status, detail={"error": e.code, "message": e.message}) from None


@router.get("")
async def pairs(device: str):
    return await _call(sync.pairs, device)


@router.post("")
async def add(body: PairIn):
    folder = str(await _call(projects.place, body.project)) if body.project else ""
    return await _call(sync.add, body.device, body.dir, body.shared and not folder, folder)


@router.get("/shared")
async def shared():
    p = sync.shared_root()
    return {"path": str(p), "exists": p.is_dir()}


@router.put("/shared")
async def set_shared(body: SharedIn):
    p = await _call(sync.set_shared, body.path)
    return {"path": str(p), "exists": True}


@router.delete("/{pid}")
async def remove(pid: str):
    await _call(sync.remove, pid)
    return {"ok": True}


@router.post("/{pid}/plan")
async def plan(pid: str, body: PlanIn):
    return await _call(sync.check, pid, body.files, body.unread)


@router.get("/{pid}/file")
async def read(pid: str, path: str):
    return await _call(sync.read, pid, path)


@router.put("/{pid}/file")
async def write(pid: str, body: FileIn):
    return await _call(sync.write, pid, body.path, body.data, body.pc, body.srv)


@router.post("/{pid}/done")
async def done(pid: str, body: DoneIn):
    await _call(sync.settle, pid, body.path, body.pc, body.srv)
    return {"ok": True}


@router.post("/{pid}/trash")
async def trash(pid: str, body: TrashIn):
    await _call(sync.trash, pid, body.path, body.to, body.srv)
    return {"ok": True}
