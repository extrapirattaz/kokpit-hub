"""Kokpit routes.

/api/kokpit/*   the owner (Harness sign-in): members, devices, what each may use
/kokpit/*       members: their page, and /kokpit/api/* behind their own device token

/kokpit/api is outside /api on purpose, so none of Harness's sign-in code ever accepts a member; it is also outside
`bodylimit`, so every member body is read here, with its own cap.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import stat
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from .. import config, corelink, kokpit_memory, workspace
from .. import local_models as lm
from .. import kokpit_access as access
from .. import kokpit_chat as chat
from .. import kokpit_graph as graph
from .. import kokpit_machines as machines
from .. import kokpit_news as news
from .. import kokpit_advisers, kokpit_stats, kokpit_window
from .. import kokpit_projects as projects
from ..security import client_key, is_https, require_auth

log = logging.getLogger("maxxing.kokpit")
router = APIRouter()
OWNER = [Depends(require_auth)]
COOKIE = "kk_device"
COOKIE_MAX_AGE = 365 * 24 * 3600
WEB = Path(__file__).resolve().parent.parent / "kokpit_web"
FILES = {"member.js": "text/javascript", "admin.js": "text/javascript", "mixte.js": "text/javascript",
         "style.css": "text/css",
         "manifest.webmanifest": "application/manifest+json", "icon.svg": "image/svg+xml"}
CSP = ("default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; "
       "frame-ancestors 'none'")
PAIR_WINDOW, PAIR_PER_IP, PAIR_TOTAL = 15 * 60, 8, 1000
VOICE_CAP, VOICE_SECONDS = 10 * 1024 * 1024, 130    # the page stops at 115 s: a little margin for the encoder
OWNER_ID = chat.OWNER                                   # the owner's own conversations (Talk page)
_hearing: set[str] = set()                           # members with a transcription running: one each
_bad_codes: list[tuple[float, str]] = []


def _http(e: access.Refused) -> HTTPException:
    return HTTPException(e.status, detail={"error": e.code, "message": e.message})


async def _run(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except access.Refused as e:
        raise _http(e) from None


async def _body(request: Request, cap: int) -> dict:
    size, parts = 0, []
    async for chunk in request.stream():
        size += len(chunk)
        if size > cap:
            raise HTTPException(413, detail={"error": "too_large", "message": "Request too large"})
        parts.append(chunk)
    try:
        data = json.loads(b"".join(parts) or b"{}")
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise HTTPException(422, detail={"error": "invalid", "message": "A JSON object is needed"})
    return data


# ---- owner -------------------------------------------------------------------------------------
@router.get("/api/kokpit", dependencies=OWNER)
async def owner_overview():
    models = await chat.text_models()
    members = await _run(access.overview)
    for m in members:
        m["activity"] = chat.activity(m["id"])
    return {"members": members, "paused_all": await _run(access.paused_all),
            "features": list(access.FEATURES), "models": [m["id"] for m in models],
            "added": [m["id"] for m in models if m["added"]],
            "voice_models": _voice_models({"voice_models": None}), "advisers": chat.adviser_list()}


@router.get("/api/kokpit/machines", dependencies=OWNER)
async def owner_machines():
    return await machines.overview()


@router.put("/api/kokpit/machines/{key}", dependencies=OWNER)
async def name_machine(key: str, request: Request):
    """Name a machine and give it a role; an IP or a host name not seen yet is added (a NAS, a VPS...)."""
    body = await _body(request, 4096)
    label, role, note = body.get("label"), body.get("role"), body.get("note")
    if any(v is not None and not isinstance(v, str) for v in (label, role, note)):
        raise HTTPException(422, detail={"error": "invalid", "message": "label, role and note are text"})
    try:
        return await asyncio.to_thread(machines.set_label, key, label, role, note)
    except ValueError as e:
        raise HTTPException(422, detail={"error": str(e), "message": f"A name of 1 to 120 characters, a role among {', '.join(machines.ROLES)}"}) from None


@router.delete("/api/kokpit/machines/{key}", dependencies=OWNER)
async def forget_machine(key: str):
    await asyncio.to_thread(machines.forget, key)
    return {"ok": True}


SUDOERS = "/etc/sudoers.d/kokpit-full-access"


def _full_access() -> dict:
    """"Allow everything" on this server: root commands need sudo without a password, which only the owner can turn
    on, once, in a terminal (the app never asks for or keeps his password)."""
    import getpass
    import shutil
    import subprocess
    user = getpass.getuser()
    ready = False
    if shutil.which("sudo"):
        try:
            ready = subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=5).returncode == 0
        except (OSError, subprocess.SubprocessError):
            ready = False
    line = f"{user} ALL=(ALL) NOPASSWD: ALL"
    return {"user": user, "root_ready": ready, "is_root": user == "root",
            "setup": f"echo '{line}' | sudo tee {SUDOERS} >/dev/null && sudo chmod 440 {SUDOERS} && "
                     f"sudo visudo -cf {SUDOERS}",
            "undo": f"sudo rm {SUDOERS}"}


@router.get("/api/kokpit/full-access", dependencies=OWNER)
async def full_access():
    return await asyncio.to_thread(_full_access)


@router.get("/api/kokpit/news", dependencies=OWNER)
async def owner_news(since: float = 0):
    """Unread notifications and new agent answers since `since` (the `now` of the last look): the apps ring."""
    return await asyncio.to_thread(news.since, since)


# ---- Mixte: the plan graph ---------------------------------------------------------------------
async def _graph(fn, *args):
    from ..sessions.service import SessionError
    try:
        return await asyncio.to_thread(fn, *args)
    except graph.GraphError as e:
        raise HTTPException(422, detail={"error": "invalid", "message": str(e)}) from None
    except SessionError as e:
        raise HTTPException(e.status, detail={"error": e.code, "message": e.message}) from None


@router.get("/api/kokpit/mixte", dependencies=OWNER)
async def mixte_list():
    return {"presets": await asyncio.to_thread(graph.presets), "models": [m["id"] for m in await chat.text_models()]}


@router.get("/api/kokpit/mixte/{pid}", dependencies=OWNER)
async def mixte_get(pid: str):
    found = await asyncio.to_thread(graph.get, pid)
    if not found:
        raise HTTPException(404, detail={"error": "not_found", "message": "Unknown preset"})
    return found


@router.delete("/api/kokpit/mixte/{pid}", dependencies=OWNER)
async def mixte_delete(pid: str):
    return {"ok": await asyncio.to_thread(graph.delete, pid)}


@router.post("/api/kokpit/mixte", dependencies=OWNER)
async def mixte_save(request: Request):
    body = await _body(request, 256 * 1024)
    return await _graph(graph.save, body.get("graph"), body.get("replace") is True)


@router.post("/api/kokpit/mixte/draft", dependencies=OWNER)
async def mixte_draft(request: Request):
    """The planner agent: the task in words -> a plan made of the installed models, drafted by the biggest one."""
    task = str((await _body(request, 16 * 1024)).get("task") or "").strip()
    if not task:
        raise HTTPException(422, detail={"error": "invalid", "message": "Say what the plan must do"})
    ids = {m["id"] for m in await chat.text_models() if not m["added"]}
    models = [m for m in (await lm.discover())["models"] if m["id"] in ids]
    lead = graph.planner(models)
    if not lead:
        raise HTTPException(404, detail={"error": "no_model", "message": "No local model to draft the plan"})
    body = {"model": lead.get("upstream") or lead["id"], "stream": False, "format": "json",
            "messages": [{"role": "user", "content": graph.draft_prompt(task, models)}]}
    try:
        async with lm.client(httpx.Timeout(600, connect=10)) as client:
            r = await client.post(f"{lead['base']}/api/chat", json=body)
        answer = r.json().get("message", {}).get("content", "") if r.status_code == 200 else ""
    except (httpx.HTTPError, ValueError):
        answer = ""
    return {"planner": lead["id"], "graph": await _graph(graph.from_answer, answer)}


@router.post("/api/kokpit/mixte/check", dependencies=OWNER)
async def mixte_check(request: Request):
    g = await _graph(graph.clean, (await _body(request, 256 * 1024)).get("graph"))
    return {"graph": g, "waves": graph.waves(g)}


@router.post("/api/kokpit/mixte/run", dependencies=OWNER)
async def mixte_run(request: Request):
    body = await _body(request, 256 * 1024)
    return await _graph(graph.run, body.get("graph"), body.get("topic") or "general/inbox")


@router.post("/api/kokpit/members", dependencies=OWNER)
async def owner_add(request: Request):
    body = await _body(request, 4096)
    return await _run(access.add_member, body.get("name"), body.get("password"), body.get("role") or "user")


@router.get("/api/kokpit/advisers", dependencies=OWNER)
async def owner_advisers():
    return {"advisers": await asyncio.to_thread(chat.adviser_list)}


@router.put("/api/kokpit/advisers/{aid}", dependencies=OWNER)
async def owner_save_adviser(aid: str, request: Request):
    body = await _body(request, 16 * 1024)
    return await _run(access.save_adviser, aid, body.get("name"), body.get("prompt"))


@router.delete("/api/kokpit/advisers/{aid}", dependencies=OWNER)
async def owner_remove_adviser(aid: str):
    await _run(access.remove_adviser, aid)
    return {"ok": True}


@router.patch("/api/kokpit/members/{mid}", dependencies=OWNER)
async def owner_update(mid: str, request: Request):
    member = await _run(access.update_member, mid, await _body(request, 64 * 1024))
    await asyncio.to_thread(_tools_end, mid)
    return member


@router.delete("/api/kokpit/members/{mid}", dependencies=OWNER)
async def owner_remove(mid: str):
    try:
        await _run(access.remove_member, mid)
    except sqlite3.OperationalError:            # a disk their sandbox filled: its files first
        await asyncio.to_thread(_tools_end, mid, gone=True)
        await _run(access.remove_member, mid)
    await asyncio.to_thread(_tools_end, mid, gone=True)
    return {"ok": True}


@router.post("/api/kokpit/members/{mid}/code", dependencies=OWNER)
async def owner_code(mid: str):
    return {"code": await _run(access.new_code, mid), "expires_in": access.CODE_TTL}


@router.delete("/api/kokpit/devices/{did}", dependencies=OWNER)
async def owner_revoke(did: str):
    await _run(access.revoke_device, did)
    return {"ok": True}


@router.put("/api/kokpit/pause", dependencies=OWNER)
async def owner_pause(request: Request):
    await _run(access.set_paused_all, (await _body(request, 4096)).get("paused") is True)
    await asyncio.to_thread(_tools_end)
    return {"ok": True}


# ---- members -----------------------------------------------------------------------------------
def _csrf(request: Request) -> None:
    if request.method not in ("GET", "HEAD") and request.headers.get("x-kokpit") != "1":
        raise HTTPException(403, detail={"error": "csrf", "message": "Missing X-Kokpit header"})


async def _member(request: Request) -> dict:
    _csrf(request)
    return await _run(access.member_of, request.cookies.get(COOKIE))


@router.post("/kokpit/api/pair")
async def pair(request: Request):
    _csrf(request)
    body = await _body(request, 4096)
    ip, now = client_key(request), time.time()
    _bad_codes[:] = [(t, a) for t, a in _bad_codes if now - t < PAIR_WINDOW]
    if len(_bad_codes) >= PAIR_TOTAL or sum(a == ip for _, a in _bad_codes) >= PAIR_PER_IP:
        raise HTTPException(429, detail={"error": "slow_down", "message": "Too many wrong codes: wait 15 minutes"})
    attempt = (now, ip)
    _bad_codes.append(attempt)                   # reserved before any await; given back unless the code was wrong
    wrong = False
    try:
        token = await asyncio.to_thread(access.pair, body.get("code"), body.get("name"))
    except access.Refused as e:
        wrong = e.code == "bad_code"
        raise _http(e) from None
    finally:
        if not wrong and attempt in _bad_codes:
            _bad_codes.remove(attempt)
    response = JSONResponse({"ok": True})
    response.set_cookie(COOKIE, token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="strict",
                        secure=is_https(request), path="/kokpit")
    return response


@router.post("/kokpit/api/login")
async def member_login(request: Request):
    """An account with a password signs in by name: the same cookie as a paired device."""
    _csrf(request)
    body = await _body(request, 4096)
    ip, now = client_key(request), time.time()
    _bad_codes[:] = [(t, a) for t, a in _bad_codes if now - t < PAIR_WINDOW]
    if len(_bad_codes) >= PAIR_TOTAL or sum(a == ip for _, a in _bad_codes) >= PAIR_PER_IP:
        raise HTTPException(429, detail={"error": "slow_down", "message": "Too many wrong passwords: wait 15 minutes"})
    attempt = (now, ip)
    _bad_codes.append(attempt)                   # same budget as the codes: guessing one or the other costs the same
    wrong = False
    try:
        token = await asyncio.to_thread(access.login, body.get("name"), body.get("password"), body.get("device"))
    except access.Refused as e:
        wrong = e.code == "bad_password"
        raise _http(e) from None
    finally:
        if not wrong and attempt in _bad_codes:
            _bad_codes.remove(attempt)
    response = JSONResponse({"ok": True})
    response.set_cookie(COOKIE, token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="strict",
                        secure=is_https(request), path="/kokpit")
    return response


@router.post("/kokpit/api/forget")
async def forget(request: Request):
    _csrf(request)
    await _run(access.forget_device, request.cookies.get(COOKIE) or "")
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE, path="/kokpit")
    return response


@router.get("/kokpit/api/me")
async def me(member: dict = Depends(_member)):
    models = [{"id": m["id"], "name": m["name"], "loaded": m["loaded"]}
              for m in chat.one_per_model(await chat.models_of(member))]
    return {"name": member["name"], "features": member["features"], "models": models,
            "advisers": chat.adviser_list(member), "voice_models": _voice_models(member),
            "used_today": member["used_today"],
            "daily_tokens": member["daily_tokens"], "minutes_today": member["minutes_today"],
            "daily_minutes": member["daily_minutes"], "hours": member["hours"]}


def _voice_models(member: dict) -> list[str]:
    """The downloaded Whisper models this member may pick for dictation (none listed: the server's own choice)."""
    from .. import voice
    try:
        have = [m for m in voice.MODELS if voice.model_present(m)]
    except Exception:  # noqa: BLE001 - dictation not installed: nothing to pick
        return []
    allowed = member.get("voice_models")
    return [m for m in have if allowed is None or m in allowed]


@router.get("/kokpit/api/ping")
async def ping(member: dict = Depends(_member)):
    """Called every minute while the page is in front: open time counts toward the daily minutes."""
    return {"minutes_today": member["minutes_today"], "daily_minutes": member["daily_minutes"]}


@router.post("/kokpit/api/transcribe")
async def member_transcribe(request: Request, member: dict = Depends(_member)):
    if not member["features"]:
        raise HTTPException(403, detail={"error": "blocked", "message": "Nothing is allowed for this member"})
    return await _transcribe(request, member)


async def _transcribe(request: Request, member: dict) -> dict:
    """Dictation: the raw audio of one recording, heard by the local Whisper only (never a paid API on the owner's
    keys), two minutes at most, deleted at once."""
    from .. import config, voice
    if member["id"] in _hearing:
        raise HTTPException(429, detail={"error": "busy", "message": "A dictation is already being transcribed"})
    _hearing.add(member["id"])
    size, tmp = 0, config.state_dir("voice", "tmp") / f"member-{time.time_ns()}.audio"
    try:
        with open(tmp, "xb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > VOICE_CAP:
                    raise HTTPException(413, detail={"error": "too_large", "message": "Recording too long"})
                out.write(chunk)
        if not size:
            raise HTTPException(422, detail={"error": "invalid", "message": "No audio"})
        lang = request.query_params.get("lang")          # checked by voice: "auto" or an ISO code
        model = request.query_params.get("model") or None    # one the owner allowed this person, else his own
        if member.get("voice_models") is not None and model not in member["voice_models"]:
            allowed = [m for m in member["voice_models"] if voice.model_present(m)]
            if model is not None or not allowed:
                raise HTTPException(403, detail={"error": "blocked", "message": "The owner did not allow this model"})
            model = allowed[0]
        heard = await asyncio.to_thread(voice.transcribe_file, tmp, lang, "local", (), model, VOICE_SECONDS)
        return {"text": heard["text"]}
    except voice.VoiceError as e:
        raise HTTPException(e.status, detail={"error": e.code, "message": e.message}) from None
    finally:
        tmp.unlink(missing_ok=True)
        _hearing.discard(member["id"])


@router.get("/kokpit/api/chats")
async def chats(member: dict = Depends(_member)):
    return [c for c in await _run(access.chats, member["id"]) if c["mode"] in member["features"]]


@router.post("/kokpit/api/chats")
async def new_chat(request: Request, member: dict = Depends(_member)):
    body = await _body(request, 4096)
    mode, adviser = body.get("mode"), body.get("adviser") or ""
    if mode not in access.CHAT_MODES or not isinstance(adviser, str) \
            or (adviser not in chat.all_advisers() if mode == "advisers" else adviser != ""):
        raise HTTPException(422, detail={"error": "invalid", "message": "Unknown mode or adviser"})
    await _run(access.check, member, mode)
    if mode == "advisers":
        await _run(access.check_adviser, member, adviser)
    return await _run(access.new_chat, member["id"], mode, adviser)


@router.get("/kokpit/api/chats/{cid}")
async def read_chat(cid: str, member: dict = Depends(_member)):
    found = await _run(access.chat, member["id"], cid)
    await _run(access.check, member, found["mode"])
    return found


@router.delete("/kokpit/api/chats/{cid}")
async def hide_chat(cid: str, member: dict = Depends(_member)):
    await _run(access.hide_chat, member["id"], cid)
    return {"ok": True}


@router.post("/kokpit/api/chats/{cid}/messages")
async def send(cid: str, request: Request, member: dict = Depends(_member)):
    body = await _body(request, 2 * 1024 * 1024)
    model = body.get("model")
    if not isinstance(model, str) or not model:
        raise HTTPException(422, detail={"error": "invalid", "message": "A model is needed"})
    found = await _run(access.chat, member["id"], cid)
    await _run(access.check, member, found["mode"], model)
    await _run(access.tokens_left, member)
    content = await _run(chat.compose, body.get("text"), body.get("documents") or [])
    token = request.cookies.get(COOKIE)
    title = " ".join(body["text"].split())[:60]
    return await _answer(request, member["id"], cid, content, title, model, lambda: access.member_of(token))


@router.post("/kokpit/api/chats/{cid}/prepare")
async def member_prepare(cid: str, request: Request, member: dict = Depends(_member)):
    """A model was picked in a conversation: it reads the whole thread now, not at the next question."""
    model = await _picked(request)
    found = await _run(access.chat, member["id"], cid)
    await _run(access.check, member, found["mode"], model)
    await _run(access.tokens_left, member)
    token = request.cookies.get(COOKIE)
    return await _answer(request, member["id"], cid, None, "", model, lambda: access.member_of(token))


async def _picked(request: Request) -> str:
    model = (await _body(request, 4096)).get("model")
    if not isinstance(model, str) or not model:
        raise HTTPException(422, detail={"error": "invalid", "message": "A model is needed"})
    return model


async def _answer(request: Request, *what) -> Response:
    """The answer of a model: carried by the front when it asks to (its header tells it this is only the plan). The front
    also knows who has an answer already, whoever carries it."""
    front = request.scope.get("kokpit_plan")
    if front == "busy":
        return _lines(chat.said(*chat.BUSY))
    plan = await chat.plan_for_front(*what) if front else None
    return _lines(chat.answer(*what)) if plan is None else JSONResponse(plan, headers={corelink.PLAN.decode(): "1"})


def _lines(stream) -> StreamingResponse:
    return StreamingResponse(stream, media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ---- projects: a folder, a KNO project ---------------------------------------------------------
async def _project(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except projects.ProjectError as e:
        raise HTTPException(e.status, detail={"error": e.code, "message": e.message}) from None
    except workspace.WorkspaceError as e:              # a bad project name, a topic that cannot be made
        raise HTTPException(e.status, detail={"error": e.code, "message": e.message}) from None


_CONTROL = re.compile(r"[\x00-\x1f\x7f<>]")


@router.get("/api/kokpit/about", dependencies=OWNER)
async def about_get():
    return kokpit_memory.about()


@router.put("/api/kokpit/about", dependencies=OWNER)
async def about_put(request: Request):
    """The owner's full name, e-mail and phone: stored in config.json on this server, read only by the AIs."""
    body = await _body(request, 4096)
    clean = {}
    for key, most in kokpit_memory.ABOUT_FIELDS.items():
        value = body.get(key, "")
        if not isinstance(value, str):
            raise HTTPException(422, detail={"error": "invalid", "message": f"{key}: text"})
        clean[key] = " ".join(_CONTROL.sub("", value).split())[:most]
    if clean["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", clean["email"]):
        raise HTTPException(422, detail={"error": "invalid_email", "message": "e-mail: name@domain.tld"})
    config.update_config(about=clean)
    return kokpit_memory.about()


@router.get("/api/kokpit/kno", dependencies=OWNER)
async def kno_status():
    return await asyncio.to_thread(projects.kno_status)


@router.post("/api/kokpit/kno/connect", dependencies=OWNER)
async def kno_connect():
    return await _project(projects.kno_connect)


@router.post("/api/kokpit/kno/disconnect", dependencies=OWNER)
async def kno_disconnect():
    return await _project(projects.kno_disconnect)


@router.post("/api/kokpit/projects", dependencies=OWNER)
async def project_new(request: Request):
    body = await _body(request, 8192)
    return await _project(projects.create, body.get("name"), str(body.get("folder") or ""), str(body.get("kno") or ""))


@router.patch("/api/kokpit/projects/{name}", dependencies=OWNER)
async def project_edit(name: str, request: Request):
    body = await _body(request, 8192)
    kno: dict | None | bool = False
    if "kno" in body:
        kid = str(body.get("kno") or "")
        kno = next((p for p in await asyncio.to_thread(projects.kno_projects, projects.kno_vault()) if p["id"] == kid),
                   None) if kid else None
        if kid and kno is None:
            raise HTTPException(404, detail={"error": "not_found", "message": "Unknown KNO project"})
    folder = body.get("folder")
    pc = body.get("pc", False)
    if not (pc is False or pc is None or isinstance(pc, dict)):
        raise HTTPException(422, detail={"error": "invalid", "message": "pc: a computer and its folder"})
    return await _project(projects.update, name, None if folder is None else str(folder), kno, pc)


@router.get("/api/kokpit/projects/{name}", dependencies=OWNER)
async def project_page(name: str):
    return await _project(projects.overview, name)


@router.get("/api/kokpit/folders", dependencies=OWNER)
async def folders(path: str = ""):
    """The sub-folders of `path` (default: the home folder), to pick a project's folder."""
    def walk() -> dict:
        try:
            here = Path(path).expanduser() if path else Path.home()
            if not here.is_absolute() or not here.is_dir():
                raise projects.ProjectError(404, "not_found", "No such folder")
            here = here.resolve()
        except (ValueError, RuntimeError, OSError):     # a NUL byte, an unknown ~user
            raise projects.ProjectError(422, "invalid", "This is not a folder path") from None
        try:
            subs = sorted(p.name for p in here.iterdir() if p.is_dir() and not p.name.startswith("."))[:500]
        except OSError as e:
            raise projects.ProjectError(403, "refused", str(e)) from None
        return {"path": str(here), "parent": str(here.parent) if here.parent != here else "", "folders": subs}
    return await _project(walk)


class FolderIn(BaseModel):
    parent: str = Field(min_length=1, max_length=4000)
    name: str = Field(min_length=1, max_length=120)


@router.post("/api/kokpit/folders", dependencies=OWNER)
async def new_folder(body: FolderIn):
    """A new folder in `parent`, for a project."""
    def make() -> dict:
        name = body.name.strip()
        if not name or name in (".", "..") or "/" in name or "\0" in name:
            raise projects.ProjectError(422, "invalid", "This is not a folder name")
        p = Path(projects._folder(body.parent)) / name
        try:
            p.mkdir()
        except FileExistsError:
            raise projects.ProjectError(409, "taken", f"{p} is already there") from None
        except OSError as e:
            raise projects.ProjectError(403, "refused", str(e)) from None
        return {"path": str(p)}
    return await _project(make)


# ---- the owner's own conversations (Talk page): the same local models, no limit ---------------------------
async def _owner() -> dict:
    """The owner as a member: every feature, every text model (added servers too), never paused, first in line."""
    models = [m["id"] for m in await chat.text_models()]
    return {"id": OWNER_ID, "name": "owner", "paused": False, "features": list(access.FEATURES), "models": models,
            "daily_tokens": 0, "used_today": 0, "priority": 1, "hours": "", "daily_minutes": 0, "minutes_today": 0}


_swept = {"at": 0.0}


class ContextIn(BaseModel):
    model: str = Field(min_length=1, max_length=300)
    at: int | Literal["max"] | None = None       # tokens, all the model takes, or as in Settings -> Engine


@router.get("/api/kokpit/context", dependencies=OWNER)
async def context_of(model: str = Query(min_length=1, max_length=300)):
    """How far a conversation goes with this model before it is summarized (kokpit_window.py)."""
    return await asyncio.to_thread(lambda: kokpit_window.view(model, config.load_config()))


@router.put("/api/kokpit/context", dependencies=OWNER)
async def set_context(body: ContextIn):
    try:
        await asyncio.to_thread(kokpit_window.choose, body.model, body.at)
    except ValueError as e:
        raise HTTPException(422, detail={"error": "invalid", "message": str(e)}) from None
    return await context_of(body.model)


@router.get("/api/kokpit/talk", dependencies=OWNER)
async def talk_overview():
    if time.time() - _swept["at"] > 3600:        # an ephemeral Chat nobody closed: also swept when the page opens
        _swept["at"] = time.time()
        await asyncio.to_thread(_tools_sweep)
    me = await _owner()
    return {"chats": await _run(access.chats, OWNER_ID), "advisers": chat.adviser_list(),
            "helpers": chat.helper_list(),
            "models": [{"id": m["id"], "name": m["name"], "loaded": m["loaded"], "machine": m["machine"]}
                       for m in chat.one_per_model(await chat.text_models())],
            "features": me["features"], "tools": (await _run(_sandbox_ok))}


@router.post("/api/kokpit/talk", dependencies=OWNER)
async def talk_new(request: Request):
    body = await _body(request, 4096)
    mode, adviser, project = body.get("mode") or "chat", body.get("adviser") or "", body.get("project") or ""
    known = {**chat.all_advisers(), **(chat.HELPERS if project else {})}
    if mode not in access.CHAT_MODES or not isinstance(adviser, str) \
            or (adviser not in known if mode == "advisers" else adviser != ""):
        raise HTTPException(422, detail={"error": "invalid", "message": "Unknown mode or adviser"})
    if project:
        await _project(projects.place, project)
    return await _run(access.new_chat, OWNER_ID, mode, adviser, project)


@router.get("/api/kokpit/talk/{cid}", dependencies=OWNER)
async def talk_read(cid: str):
    return await _run(access.chat, OWNER_ID, cid)


@router.get("/api/kokpit/talk/{cid}/stats", dependencies=OWNER)
async def talk_stats(cid: str, model: str = Query("", max_length=300)):
    """Stats mode, as GET /api/sessions/{sid}/stats."""
    await _run(access.chat, OWNER_ID, cid)
    return await asyncio.to_thread(kokpit_stats.view, cid, model)


@router.delete("/api/kokpit/talk/{cid}", dependencies=OWNER)
async def talk_hide(cid: str):
    await _run(access.hide_chat, OWNER_ID, cid)
    return {"ok": True}


@router.post("/api/kokpit/talk/{cid}/messages", dependencies=OWNER)
async def talk_send(cid: str, request: Request):
    body = await _body(request, 2 * 1024 * 1024)
    model, harness = body.get("model"), body.get("harness") or ""
    if not harness and (not isinstance(model, str) or not model):
        raise HTTPException(422, detail={"error": "invalid", "message": "A model is needed"})
    if harness not in ("", "hermes"):
        raise HTTPException(422, detail={"error": "invalid", "message": "Unknown harness"})
    await _run(access.chat, OWNER_ID, cid)
    content = await _run(chat.compose, body.get("text"), body.get("documents") or [])
    me = await _owner()
    title = " ".join(body["text"].split())[:60]
    if harness:
        return _lines(chat.hermes(cid, content, title))
    return await _answer(request, OWNER_ID, cid, content, title, model, lambda: me, body.get("control") is True)


@router.post("/api/kokpit/talk/{cid}/prepare", dependencies=OWNER)
async def talk_prepare(cid: str, request: Request):
    model = await _picked(request)
    await _run(access.chat, OWNER_ID, cid)
    me = await _owner()
    return await _answer(request, OWNER_ID, cid, None, "", model, lambda: me)


def _sandbox_ok() -> bool:
    from .. import agent_guard                   # not at import: it loads the engines (test_kokpit_memory)
    return bool(agent_guard.available()["ok"])


# ---- Chat with tools and Internet: a Work turn in a temporary environment, nothing kept ---------------------
TOOLS_STALE_S = 12 * 3600          # an ephemeral Chat left open (page closed) goes after this much idle time


def _tools_error(e: Exception) -> HTTPException:
    return HTTPException(getattr(e, "status", 500), detail={"error": getattr(e, "code", "error"),
                                                             "message": getattr(e, "message", str(e))})


def _tools_session(sid: str, who: str = "") -> dict:
    """An ephemeral Chat of `who` (a member's id; "" = the owner's): any other session is "not found"."""
    from ..sessions import service, store
    s = service.get_session(sid)
    m = store.read(sid) if s else None
    if not s or not s.get("chat_tools") or str((m or {}).get("chat_member") or "") != who:
        raise HTTPException(404, detail={"error": "not_found", "message": "Chat not found"})
    return s


def _box_session(sid: str) -> dict:
    """A conversation of the owner that works in a sandbox and is kept (Chat, `temp_box`)."""
    from ..sessions import service, store
    m = store.read(sid) if service.get_session(sid) else None
    if not m or not m.get("temp_box") or m.get("chat_tools"):
        raise HTTPException(404, detail={"error": "not_found", "message": "Sandbox not found"})
    return m


def _tools_drop(sid: str) -> None:
    """One of them goes for good; what stops it is no reason to keep the next ones."""
    from ..sessions import service
    try:
        service.delete_session(sid, forever=True)
    except service.SessionError:                 # gone meanwhile: nothing left to do
        pass
    except Exception:  # noqa: BLE001
        log.exception("the sandbox %s could not be deleted", sid)


def _tools_sweep() -> None:
    """The ephemeral Chats nobody closed (a page shut mid-chat): gone for good once idle long enough."""
    from ..sessions import service
    now = time.time()
    for s in service.list_sessions(tools=True):
        if s.get("chat_tools") and now - float(s.get("updated") or 0) > TOOLS_STALE_S and (s.get("state") != "running" or _given(s)):
            _tools_drop(s["id"])


MEMBER_BOXES = 3                   # sandboxes a member keeps open (a tablet, a phone, a computer)
_member_sending: dict[str, threading.Lock] = {}


def _member_boxes(who: str = "") -> list[tuple[dict, str]]:
    """(session, member) of the open sandboxes of `who`, "" = of every member, the least recent first."""
    from ..sessions import service, store
    found = [(s, str((store.read(s["id"]) or {}).get("chat_member") or "")) for s in service.list_sessions(tools=True) if s.get("chat_tools")]
    return sorted((x for x in found if x[1] and who in ("", x[1])), key=lambda x: float(x[0].get("updated") or 0))


def _at_work(s: dict) -> bool:
    """A turn runs or waits. One that could not be started leaves its message in the queue (service._spawn): nothing runs."""
    return s.get("state") == "running" or bool(s.get("queue")) and s.get("state") != "error"


def _given(s: dict) -> bool:
    """The last message of this session has its answer: only commands it left in the background still run (a web server never
    ends), and no model is writing."""
    from .. import kokpit_stats
    from ..sessions import service
    return not s.get("queue") and service.answered(s["id"], float(s.get("updated") or 0)) and not kokpit_stats.asking(s["id"])


def _member_room(who: str, sid: str) -> None:
    """One answer at a time for a member, MEMBER_BOXES sandboxes: opening one more (`sid` "") closes the least recent. What an
    answer left running is stopped when they write elsewhere; in that same sandbox it goes on, unless the walls changed
    meanwhile (somebody opened another sandbox: the runner starts the engine again)."""
    from ..sessions import service
    mine = [s for s, _ in _member_boxes(who)]
    left = [s for s in mine if _at_work(s)]
    if not all(map(_given, left)):
        raise service.SessionError(409, "busy", "Wait for the end of the answer being written")
    for s in left:
        if s["id"] != sid:
            service.stop(s["id"])
    for s in mine[:max(len(mine) - MEMBER_BOXES + 1, 0)] if not sid else []:
        _tools_drop(s["id"])


def _tools_end(mid: str = "", gone: bool = False) -> None:
    """After a change of the owner: the Work of the members (`mid`: this one) who may not go on stops now; it is deleted
    with the member (`gone`)."""
    from ..sessions import service

    def end(found: tuple[dict, str]) -> None:
        s, who = found
        if gone:
            _tools_drop(s["id"])
        elif s.get("state") == "running" and access.stopped(who):
            try:
                service.stop(s["id"])
            except Exception:  # noqa: BLE001 - the others still stop
                log.exception("the sandbox %s could not be stopped", s["id"])
    with _member_sending.setdefault(mid, threading.Lock()):  # a message on its way opens its sandbox before, or not at all
        if found := _member_boxes(mid):
            with ThreadPoolExecutor(len(found)) as pool:     # together: each can take 10 s, and the owner waits
                list(pool.map(end, found))


async def _tools_send(request: Request, who: str = "") -> dict:
    """{text, sid?, model?, harness?}: the first message opens a temporary environment (sandbox with every right
    inside, any public site, nothing written outside); the next ones go on in it. `model` and `harness`: the owner's
    choice (a member gets the server's Work model). Answers: {sid}; read them with GET."""
    from ..sessions import service
    body = await _body(request, 64 * 1024)
    text, sid = body.get("text"), body.get("sid") or ""
    if not isinstance(text, str) or not text.strip() or not isinstance(sid, str):
        raise HTTPException(422, detail={"error": "invalid", "message": "A message is needed"})
    if not (await _run(_sandbox_ok)):
        raise HTTPException(409, detail={"error": "no_sandbox", "message": "The sandbox cannot run on this server"})
    try:
        if sid:
            await asyncio.to_thread(_tools_session, sid, who)
        else:
            await asyncio.to_thread(_tools_sweep)
        chosen = {} if who else {k: body[k] for k in ("model", "harness") if isinstance(body.get(k), str) and body[k]}

        def send() -> str:
            lock = _member_sending.setdefault(who, threading.Lock()) if who else None
            if lock and not lock.acquire(blocking=False):           # refused, never waited for: a thread of the server each
                raise service.SessionError(409, "busy", "Wait for the end of the answer being written")
            try:
                if who:
                    if why := access.stopped(who):                  # removed or paused since it was let in
                        raise service.SessionError(403, "paused", why)
                    _member_room(who, sid)
                if sid:
                    service.send_message(sid, text, [], "web")
                    return sid
                return service.create_session("", message=text, title=" ".join(text.split())[:60], source="web", push=False,
                                              temp_box=True, chat_tools=True, chat_member=who, **chosen)["id"]
            finally:
                if lock:
                    lock.release()
        return {"sid": await asyncio.to_thread(send)}
    except service.SessionError as e:
        raise _tools_error(e) from None


async def _tools_read(sid: str, who: str = "") -> dict:
    """{state, given, answer, files}: the answer of the last turn once it is `given` (commands left in the background may still
    run), and what it made."""
    from ..sessions import service
    s = await asyncio.to_thread(_tools_session, sid, who)
    running = _at_work(s)
    given = not running or await asyncio.to_thread(_given, s)
    answer = (await asyncio.to_thread(lambda: service.ended_turn_text(sid, service.last_asked(sid)))
              or (not running and s.get("last_text")) or "") if given else ""
    files = [] if not given else await asyncio.to_thread(_box_files, await asyncio.to_thread(_box_of, sid))
    return {"state": "running" if running else s.get("state") or "idle", "given": given, "answer": answer,
            "error": s.get("error"), "files": files}


BOX_FILES = 50
BOX_SKIPPED = {"inbox", "node_modules", "__pycache__", "venv"}


def _box_of(sid: str) -> Path:
    from ..sessions import store
    return Path(str((store.read(sid) or {}).get("temp_box") or "/nonexistent"))


def _box_files(box: Path) -> list[dict]:
    """The files made in a temporary environment, newest first; hidden ones, links and installed packages left out."""
    found = []
    for folder, dirs, names in os.walk(box):
        dirs[:] = [d for d in dirs if d not in BOX_SKIPPED and not d.startswith(".")]
        for name in names:
            f = Path(folder) / name
            try:
                st = f.lstat()
            except OSError:                                 # a command still running has just removed it
                continue
            if name.startswith(".") or not stat.S_ISREG(st.st_mode):
                continue
            found.append((st.st_mtime, {"path": f.relative_to(box).as_posix(), "size": st.st_size}))
    return [x for _, x in sorted(found, key=lambda x: -x[0])[:BOX_FILES]]


async def _tools_file(sid: str, path: str, who: str = "", kept: bool = False) -> StreamingResponse:
    """Downloads a file of the environment. Checked on the file once open: a link swapped in meanwhile leads nowhere."""
    from urllib.parse import quote
    await (asyncio.to_thread(_box_session, sid) if kept else asyncio.to_thread(_tools_session, sid, who))
    box = await asyncio.to_thread(_box_of, sid)
    try:
        fd = os.open(box / path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (OSError, ValueError):
        raise HTTPException(404, detail={"error": "not_found", "message": "File not found"}) from None
    real, info = Path(os.readlink(f"/proc/self/fd/{fd}")), os.fstat(fd)
    if not real.is_relative_to(box.resolve()) or not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise HTTPException(404, detail={"error": "not_found", "message": "File not found"})
    return StreamingResponse(os.fdopen(fd, "rb"), media_type="application/octet-stream", headers={
        "Content-Length": str(info.st_size), "Content-Disposition": f"attachment; filename*=UTF-8''{quote(real.name)}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


async def _tools_close(sid: str, who: str = "") -> dict:
    """Closing the Chat: its environment and its conversation go, nothing kept (not even in the trash)."""
    from ..sessions import service
    await asyncio.to_thread(_tools_session, sid, who)
    await asyncio.to_thread(service.delete_session, sid, forever=True)
    return {"ok": True}


@router.post("/api/kokpit/talk-tools", dependencies=OWNER)
async def talk_tools_send(request: Request):
    return await _tools_send(request)


@router.get("/api/kokpit/talk-tools/{sid}", dependencies=OWNER)
async def talk_tools_read(sid: str):
    return await _tools_read(sid)


@router.get("/api/kokpit/talk-tools/{sid}/files/{path:path}", dependencies=OWNER)
async def talk_tools_file(sid: str, path: str):
    return await _tools_file(sid, path)


@router.delete("/api/kokpit/talk-tools/{sid}", dependencies=OWNER)
async def talk_tools_close(sid: str):
    return await _tools_close(sid)


# ---- the sandbox of a kept conversation (Chat, on by default) ------------------------------------------------
@router.get("/api/kokpit/box/{sid}", dependencies=OWNER)
async def box_read(sid: str):
    from ..sessions import service
    m = await asyncio.to_thread(_box_session, sid)
    return {"files": await asyncio.to_thread(_box_files, Path(m["temp_box"])), "expires": service.box_expires(m)}


@router.get("/api/kokpit/box/{sid}/files/{path:path}", dependencies=OWNER)
async def box_file(sid: str, path: str):
    return await _tools_file(sid, path, kept=True)


@router.post("/api/kokpit/box/{sid}/leave", dependencies=OWNER)
async def box_leave(sid: str, request: Request):
    from ..sessions import service
    body = await _body(request, 1024)
    try:
        return await asyncio.to_thread(service.leave_box, sid, body.get("copy") is not False)
    except service.SessionError as e:
        raise _tools_error(e) from None


# a member's Work with tools (feature `tools`): the same sandbox, only theirs to read and close
@router.post("/kokpit/api/tools")
async def member_tools_send(request: Request, member: dict = Depends(_member)):
    await _run(access.check, member, "tools")
    await _run(access.tokens_left, member)
    return await _tools_send(request, member["id"])


@router.get("/kokpit/api/tools/{sid}")
async def member_tools_read(sid: str, member: dict = Depends(_member)):
    await _run(access.check, member, "tools")
    return await _tools_read(sid, member["id"])


@router.get("/kokpit/api/tools/{sid}/files/{path:path}")
async def member_tools_file(sid: str, path: str, member: dict = Depends(_member)):
    await _run(access.check, member, "tools")
    return await _tools_file(sid, path, member["id"])


@router.delete("/kokpit/api/tools/{sid}")
async def member_tools_close(sid: str, request: Request):
    _csrf(request)
    member = await _run(access.member_of, request.cookies.get(COOKIE), True)
    return await _tools_close(sid, member["id"])


@router.post("/api/kokpit/talk-transcribe", dependencies=OWNER)
async def talk_transcribe(request: Request):
    return await _transcribe(request, {"id": OWNER_ID})


# ---- pages -------------------------------------------------------------------------------------
def _page(name: str, media: str, csp: str = "") -> FileResponse:
    headers = {"Cache-Control": "no-cache"}
    if csp:
        headers["Content-Security-Policy"] = csp
    return FileResponse(WEB / name, media_type=media, headers=headers)


@router.get("/kokpit", include_in_schema=False)
async def root():
    return RedirectResponse("/kokpit/")


@router.get("/kokpit/", include_in_schema=False)
async def member_page():
    return _page("member.html", "text/html", csp=CSP)


@router.get("/kokpit/admin", include_in_schema=False)
async def admin_page():
    # the people, the machines and Mixte are pages of the app now (/people, /machines, /mixte)
    return RedirectResponse("/people", status_code=307)


@router.get("/kokpit/static/{name}", include_in_schema=False)
async def static(name: str):
    if name not in FILES:
        raise HTTPException(404, detail={"error": "not_found", "message": name})
    return _page(name, FILES[name])


async def startup() -> None:
    kokpit_advisers.start()


async def shutdown() -> None:
    kokpit_advisers.stop()
