"""The skills of this install, read-only (Settings -> Skills). See docs/dev/API.md#skills."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends

from .. import skills
from ..security import require_auth

router = APIRouter(prefix="/api/skills", tags=["skills"], dependencies=[Depends(require_auth)])


@router.get("")
async def list_skills(path: str = ""):
    """`path` = a topic (`projects/<p>/topics/<t>`): only the skills its sessions see (the composer's / menu)."""
    if not path:
        return {"skills": await asyncio.to_thread(skills.list_skills)}

    def seen() -> list[dict]:                                # and what the installed plugins add to the menu
        from .. import kokpit_market
        out = skills.for_topic(path)
        have = {s["name"] for s in out}
        return out + [{**c, "folder": c["name"], "origin": "plugin", "path": f"plugin:{c['name']}", "hidden": False}
                      for c in kokpit_market.commands() if c["name"] not in have]
    return {"skills": await asyncio.to_thread(seen)}
