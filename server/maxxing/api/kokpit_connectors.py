"""Kokpit Hub: the Connectors page (owner only). Catalogue of MCP servers, Google account, Claude Code plugins and
skills, the MCP registry, import from Claude Code. See kokpit_connectors.py, kokpit_plugins.py, kokpit_market.py."""
from __future__ import annotations

import asyncio
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import bus, kokpit_connectors as conn, kokpit_extensions as ext, kokpit_market as market, kokpit_plugins as plugins, skills
from ..security import require_auth

router = APIRouter(prefix="/api/kokpit/connectors", tags=["kokpit"], dependencies=[Depends(require_auth)])
BUNDLE_MAX = 90 * 1024 * 1024                    # the files the Windows app read, base64 (skills included)


async def _run(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except (conn.ConnectorError, plugins.PluginError) as e:
        raise HTTPException(e.status, detail={"error": e.code, "message": e.message}) from None
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - the store's errors (McpError, McpUnavailable, VaultError) say what is wrong
        raise HTTPException(getattr(e, "status", 503), detail={"error": getattr(e, "code", "unavailable"),
                                                               "message": getattr(e, "message", None) or str(e)}) from None


@router.get("")
async def overview():
    return await _run(conn.overview)


class InstallIn(BaseModel):
    values: dict[str, str] = Field(default_factory=dict)
    where: Optional[str] = None


@router.post("/item/{cid}")
async def install(cid: str, body: InstallIn):
    out = await _run(conn.install, cid, body.values, (body.where or "").strip() or None)
    bus.invalidate("mcp")
    return out


@router.delete("/item/{cid}")
async def remove(cid: str):
    out = await _run(conn.remove, cid)
    bus.invalidate("mcp")
    return out


class ClientIn(BaseModel):
    client: str = Field(max_length=20000)


@router.put("/google/client")
async def google_client(body: ClientIn):
    return await _run(conn.google_client, body.client)


class StartIn(BaseModel):
    tools: list[str] = Field(default_factory=list, max_length=20)


@router.post("/google/login")
async def google_start(body: StartIn):
    return await _run(conn.google_start, body.tools)


class FinishIn(BaseModel):
    key: str = Field(max_length=200)
    redirect: str = Field(max_length=8192)


@router.post("/google/finish")
async def google_finish(body: FinishIn):
    out = await _run(conn.google_finish, body.key, body.redirect)
    bus.invalidate("mcp")
    return out


@router.delete("/google")
async def google_forget():
    out = await _run(conn.google_forget)
    bus.invalidate("mcp")
    return out


# ---- plugins and skills ----------------------------------------------------------------------
@router.get("/plugins")
async def plugin_list():
    return await _run(plugins.overview)


@router.get("/plugins/contents")
async def plugin_contents(id: str):
    return await _run(market.contents, id)


@router.get("/registry")
async def registry_search(q: str = "", id: str = ""):
    if id:
        return {"servers": [await _run(market.registry_server, id)]}
    return {"servers": await _run(market.registry_search, q)}


class RegistryIn(BaseModel):
    id: str = Field(max_length=410)
    values: dict[str, str] = Field(default_factory=dict)
    runs: str = Field(max_length=4000)


@router.post("/registry")
async def registry_install(body: RegistryIn):
    out = await _run(market.registry_install, body.id, body.values, body.runs)
    bus.invalidate("mcp")
    return out


class PluginIn(BaseModel):
    id: str = Field(max_length=210)


@router.post("/plugins/install")
async def plugin_install(body: PluginIn):
    return await _run(plugins.install, body.id)


@router.post("/plugins/uninstall")
async def plugin_uninstall(body: PluginIn):
    return await _run(plugins.uninstall, body.id)


class EnableIn(PluginIn):
    on: bool


@router.post("/plugins/enable")
async def plugin_enable(body: EnableIn):
    return await _run(plugins.enable, body.id, body.on)


class MarketIn(BaseModel):
    source: str = Field(max_length=500)


@router.post("/plugins/marketplaces")
async def market_add(body: MarketIn):
    return await _run(plugins.add_marketplace, body.source)


@router.delete("/plugins/marketplaces/{name}")
async def market_remove(name: str):
    return await _run(plugins.remove_marketplace, name)


class RefIn(BaseModel):
    id: str = Field(max_length=300)


@router.get("/skills/find")
async def skill_find(q: str = ""):
    return {"skills": await _run(ext.find_skills, q[:80])}


@router.post("/skills/install")
async def skill_install(body: RefIn):
    return await _run(ext.install_skill, body.id)


@router.delete("/skills/{name}")
async def skill_remove(name: str):
    await _run(ext.remove_skill, name)
    return {"ok": True}


@router.get("/skills")
async def skill_list():
    def every() -> list[dict]:                          # the installed plugins' too: the harnesses get them
        return skills.list_skills() + [s for d in plugins.plugin_skill_dirs() for s in skills._scan(d, "plugin")]
    return {"skills": await asyncio.to_thread(every), "removable": await asyncio.to_thread(ext.installed_skills)}


# ---- import from Claude Code -----------------------------------------------------------------
async def _bundle(request: Request) -> tuple[dict | None, dict]:
    """The page's body: {bundle?: {files}, ...}; no bundle = this server's own Claude Code and Codex."""
    if int(request.headers.get("content-length") or 0) > BUNDLE_MAX:
        raise HTTPException(413, detail={"error": "too_big", "message": "too many files to import at once"})
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > BUNDLE_MAX:
            raise HTTPException(413, detail={"error": "too_big", "message": "too many files to import at once"})
    try:
        body: Any = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(400, detail={"error": "bad_json", "message": "unreadable request"}) from None
    body = body if isinstance(body, dict) else {}
    bundle = await _run(plugins.check_bundle, body["bundle"]) if body.get("bundle") is not None else None
    return bundle, body


@router.post("/import/preview")
async def import_preview(request: Request):
    bundle, _ = await _bundle(request)
    return await _run(plugins.preview, bundle)


@router.post("/import/one")
async def import_one(request: Request):
    bundle, body = await _bundle(request)
    state = await _run(plugins.add_one, bundle, str(body.get("kind")), str(body.get("name")))
    bus.invalidate("mcp")
    return {"state": state}
