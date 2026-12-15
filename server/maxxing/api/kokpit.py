"""Kokpit routes.

/api/kokpit/*   the owner (Harness sign-in): members, devices, what each may use
/kokpit/*       members: their page, and /kokpit/api/* behind their own device token

/kokpit/api is outside /api on purpose, so none of Harness's sign-in code ever accepts a member; it is also outside
`bodylimit`, so every member body is read here, with its own cap.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse

from .. import kokpit_access as access
from .. import kokpit_chat as chat
from .. import kokpit_graph as graph
from .. import kokpit_machines as machines
from ..security import client_key, is_https, require_auth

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
            "added": [m["id"] for m in models if m["added"]]}


@router.get("/api/kokpit/machines", dependencies=OWNER)
async def owner_machines():
    return await machines.overview()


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
    return await _run(access.add_member, (await _body(request, 4096)).get("name"))


@router.patch("/api/kokpit/members/{mid}", dependencies=OWNER)
async def owner_update(mid: str, request: Request):
    return await _run(access.update_member, mid, await _body(request, 64 * 1024))


@router.delete("/api/kokpit/members/{mid}", dependencies=OWNER)
async def owner_remove(mid: str):
    await _run(access.remove_member, mid)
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


@router.post("/kokpit/api/forget")
async def forget(request: Request):
    _csrf(request)
    await _run(access.forget_device, request.cookies.get(COOKIE) or "")
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE, path="/kokpit")
    return response


@router.get("/kokpit/api/me")
async def me(member: dict = Depends(_member)):
    models = [{"id": m["id"], "loaded": m["loaded"]} for m in await chat.models_of(member)]
    return {"name": member["name"], "features": member["features"], "models": models,
            "advisers": chat.adviser_list(), "used_today": member["used_today"],
            "daily_tokens": member["daily_tokens"], "minutes_today": member["minutes_today"],
            "daily_minutes": member["daily_minutes"], "hours": member["hours"]}


@router.get("/kokpit/api/ping")
async def ping(member: dict = Depends(_member)):
    """Called every minute while the page is in front: open time counts toward the daily minutes."""
    return {"minutes_today": member["minutes_today"], "daily_minutes": member["daily_minutes"]}


@router.post("/kokpit/api/transcribe")
async def member_transcribe(request: Request, member: dict = Depends(_member)):
    """Dictation: the raw audio of one recording, heard by the local Whisper only (never a paid API on the owner's
    keys), two minutes at most, deleted at once."""
    from .. import config, voice
    if not member["features"]:
        raise HTTPException(403, detail={"error": "blocked", "message": "Nothing is allowed for this member"})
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
        heard = await asyncio.to_thread(voice.transcribe_file, tmp, None, "local", (), None, VOICE_SECONDS)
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
    if mode not in access.FEATURES or not isinstance(adviser, str) \
            or (adviser not in chat.ADVISERS if mode == "advisers" else adviser != ""):
        raise HTTPException(422, detail={"error": "invalid", "message": "Unknown mode or adviser"})
    await _run(access.check, member, mode)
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
    return StreamingResponse(
        chat.answer(member["id"], cid, content, title, model, lambda: access.member_of(token)),
        media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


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
    # framed by the control room's Kokpit page (extensions/kokpit), same origin only
    return _page("admin.html", "text/html", csp=CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'"))


@router.get("/kokpit/static/{name}", include_in_schema=False)
async def static(name: str):
    if name not in FILES:
        raise HTTPException(404, detail={"error": "not_found", "message": name})
    return _page(name, FILES[name])
