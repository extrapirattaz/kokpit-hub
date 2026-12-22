"""Kokpit Hub: the "Talk to it" panel of Local models, for the image and video models of the server's ComfyUI (the
other kinds go through the local models' own address, api/local_models.py). Outside a project nothing is kept by
Kokpit: an image ends in ComfyUI's temp folder, a video in its `kokpit-try` output folder, and the page gets the data.
In a project (`project`) the creation is also written in the project's `Créations` folder, by the server: it is there
even if the page is closed before the end. Owner only."""
from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import mimetypes
import re
import secrets
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import kokpit_media as media
from .. import kokpit_projects as projects
from ..local_models import COMFY_URL
from ..security import require_auth

router = APIRouter(prefix="/api/kokpit/try", tags=["kokpit"], dependencies=[Depends(require_auth)])
log = logging.getLogger(__name__)
WAIT_S = 1800                                            # a first video also loads tens of GB
POLL_S = 1.5
JOBS_KEPT = 3                                            # their media stays in memory until newer ones push them out
KEEP_MAX = 48 * 1024 * 1024                              # characters of a data URL given to /keep
_busy = asyncio.Lock()                                   # one try at a time: ComfyUI is shared with real work
_jobs: dict[str, dict] = {}
_tasks: set[asyncio.Task] = set()


class ComfyIn(BaseModel):
    model: str = Field(max_length=300)                   # comfyui/<folder>/<file>
    prompt: str = Field(min_length=1, max_length=4000)
    project: str = Field(default="", max_length=80)


class KeepIn(BaseModel):
    project: str = Field(min_length=1, max_length=80)
    prompt: str = Field(min_length=1, max_length=4000)
    data: str = Field(max_length=KEEP_MAX)               # data:<type>;base64,...


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"error": code, "message": message})


def _project(name: str) -> None:
    try:
        projects.place(name)
    except projects.ProjectError as e:
        raise _error(e.status, e.code, e.message) from None
    except Exception:  # noqa: BLE001 - a name that is not one
        raise _error(404, "not_found", "No such project") from None


async def _options(cl: httpx.AsyncClient, node: str, field: str) -> list[str]:
    r = await cl.get(f"{COMFY_URL}/object_info/{node}")
    found = (((r.json().get(node) or {}).get("input") or {}).get("required") or {}).get(field) or [[]]
    return found[0] if isinstance(found[0], list) else (found[1] or {}).get("options", [])


@router.post("/comfy")
async def comfy(body: ComfyIn):
    if not media.family(body.model):
        raise _error(400, "bad_model", "no ready workflow for this model")
    if body.project:
        _project(body.project)
    if _busy.locked():
        raise _error(429, "busy", "a creation is already being made")
    await _busy.acquire()
    try:
        async with httpx.AsyncClient(timeout=60) as cl:
            clips = await _options(cl, "CLIPLoader", "clip_name")
            vaes = await _options(cl, "VAELoader", "vae_name")
            graph = media.workflow(body.model, body.prompt, secrets.randbelow(2**31), clips, vaes)
            r = await cl.post(f"{COMFY_URL}/prompt", json={"prompt": graph, "client_id": "kokpit-try"})
        if r.status_code != 200:
            raise _error(400, "refused", f"ComfyUI refused it: {r.text[:400]}")
        pid = r.json()["prompt_id"]
    except ValueError as e:
        _busy.release()
        raise _error(400, "missing", str(e)) from None
    except httpx.HTTPError as e:
        _busy.release()
        raise _error(502, "comfy_down", f"ComfyUI does not answer: {e}") from None
    except BaseException:
        _busy.release()
        raise
    job = secrets.token_urlsafe(9)
    _jobs[job] = {"state": "working"}
    for old in list(_jobs)[:-JOBS_KEPT]:
        del _jobs[old]
    task = asyncio.create_task(_finish(job, pid, body.project, body.prompt))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"job": job}


@router.get("/comfy/{job}")
async def status(job: str):
    if job not in _jobs:
        raise _error(404, "gone", "this creation is no longer known: the server restarted")
    return _jobs[job]


async def _result(cl: httpx.AsyncClient, pid: str) -> tuple[bytes, str]:
    """(bytes, file name) of what the node "out" made. ValueError: ComfyUI failed or took too long."""
    end = time.monotonic() + WAIT_S
    while time.monotonic() < end:
        await asyncio.sleep(POLL_S)
        try:
            h = (await cl.get(f"{COMFY_URL}/history/{pid}")).json().get(pid) or {}
            made = [f for v in ((h.get("outputs") or {}).get("out") or {}).values() if isinstance(v, list)
                    for f in v if isinstance(f, dict) and f.get("filename")]
            if made:
                f = made[0]
                v = await cl.get(f"{COMFY_URL}/view", params={"filename": f["filename"], "subfolder": f.get("subfolder", ""),
                                                             "type": f.get("type", "output")})
                v.raise_for_status()
                return v.content, f["filename"]
        except (httpx.HTTPError, ValueError):            # busy loading a model: asked again
            continue
        told = h.get("status") or {}
        if told.get("status_str") == "error":
            why = next((m[1].get("exception_message") for m in told.get("messages", []) if m[0] == "execution_error"), "")
            raise ValueError(f"ComfyUI could not make it: {str(why).strip()[:300]}")
    raise ValueError(f"nothing made after {WAIT_S // 60} minutes")


async def _finish(job: str, pid: str, project: str, prompt: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=120) as cl:
            data, name = await _result(cl, pid)
        kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
        done = {"state": "done", "kind": kind.split("/")[0],
                "media": f"data:{kind};base64," + base64.b64encode(data).decode()}
        if project:
            try:
                done["saved"] = await asyncio.to_thread(media.keep, project, prompt, data, name.rsplit(".", 1)[-1])
            except (OSError, ValueError, projects.ProjectError) as e:
                done["unsaved"] = str(e)
        _jobs[job] = done
    except ValueError as e:
        _jobs[job] = {"state": "failed", "message": str(e)}
    except Exception as e:  # noqa: BLE001 - the page must always get an end
        log.exception("kokpit try")
        _jobs[job] = {"state": "failed", "message": f"{type(e).__name__}: {e}"[:300]}
    finally:
        _busy.release()


KEPT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "audio/wav": "wav", "audio/x-wav": "wav",
        "audio/mpeg": "mp3", "video/mp4": "mp4"}


@router.post("/keep")
async def keep(body: KeepIn):
    """What a model reached through the local models' address made (image, voice), kept in the project."""
    _project(body.project)
    head = re.match(r"data:([\w/+.-]+)(?:;[^,;]*)*;base64,", body.data[:200])
    ext = KEPT.get(head[1]) if head else None
    if not ext:
        raise _error(400, "bad_type", "only an image, a sound or a video")
    try:
        data = base64.b64decode(body.data[head.end():], validate=True)
        return {"saved": await asyncio.to_thread(media.keep, body.project, body.prompt, data, ext)}
    except (binascii.Error, OSError, ValueError) as e:
        raise _error(400, "not_kept", str(e)[:300]) from None
