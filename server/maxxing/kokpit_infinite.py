"""Kokpit Infinite, the Hub's side: it starts the process that reads a conversation (core/src/infinite.rs), carries
sealed lines between it and the page, and keeps the conversations the person saved. It has no key: nothing said in
Infinite is ever in clear in this process, its logs, its database or its folder.

A saved conversation is sealed in the page with a key that only the person's passphrase opens. STATE/infinite holds
vault.json {salt, iterations, n, ct} (that key, sealed by the passphrase) and <id>.json {head, body}, each {n, ct}.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
from pathlib import Path
from typing import AsyncIterator

from . import config, corelink

LINE_MAX = 64 * 1024 * 1024
MAX_ROOMS = 4
START_S = 20
CLOSE_S = 25                 # the model's server is asked to forget (15 s at most), then the process is stopped
MEMORY = "8G"                # the process and its sandbox together
ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_SAVED = 500
MIN_ITERATIONS = 600_000     # PBKDF2-SHA256


class InfiniteError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ---- the rooms: one process per open page ------------------------------------------------------------------------------
def _command() -> list[str]:
    """In a unit of its own when systemd is there: no swap for it nor its sandbox, a cap on their memory, and outside the
    service's own walls (they keep bubblewrap from mounting /proc)."""
    run = [str(corelink.wanted()), "infinite"]
    root = os.geteuid() == 0
    manager = Path("/run/systemd/private" if root else f"/run/user/{os.geteuid()}/systemd/private")
    if os.environ.get("MAXXING_INFINITE_UNIT") == "0" or not manager.exists() or not shutil.which("systemd-run"):   # "0": tests
        return run
    props = [f"MemoryMax={MEMORY}", "MemorySwapMax=0", "TasksMax=512", "LimitCORE=0", "StandardError=null",
             *(["LimitMEMLOCK=infinity"] if root else [])]
    return ["systemd-run", *([] if root else ["--user"]), "--pipe", "--wait", "--collect", "--quiet", "--description", "Kokpit Infinite",
            *(x for p in props for x in ("--property", p)), "--", *run]


class Room:
    def __init__(self, proc: asyncio.subprocess.Process):
        self.proc = proc
        self.held: dict = {}
        self.forgotten: bool | None = None
        self._waiting: dict[int, asyncio.Queue] = {}
        self._last = 0
        self._reader: asyncio.Task | None = None

    async def hello(self, pub: str) -> str:
        await self.write({"op": "hello", "pub": pub})
        first = json.loads(await asyncio.wait_for(self.proc.stdout.readline(), START_S) or b"{}")
        if not first.get("pub"):
            raise ValueError("no answer")
        self.held = first["held"]
        self._reader = asyncio.create_task(self._read())
        return first["pub"]

    async def write(self, line: dict) -> None:
        self.proc.stdin.write(json.dumps(line).encode() + b"\n")
        await self.proc.stdin.drain()

    async def _read(self) -> None:
        try:
            while raw := await self.proc.stdout.readline():
                line = json.loads(raw)
                if "forgotten" in line:
                    self.forgotten = line["forgotten"] is True
                elif queue := self._waiting.get(line.get("id")):
                    queue.put_nowait(line)
        except (OSError, ValueError):
            pass
        for queue in self._waiting.values():
            queue.put_nowait({"end": True, "error": "closed"})

    async def ask(self, line: dict) -> AsyncIterator[dict]:
        self._last += 1
        mid = self._last
        queue = self._waiting[mid] = asyncio.Queue()
        ended = False
        try:
            await self.write({**line, "id": mid})
            while True:
                got = await queue.get()
                ended = bool(got.get("end"))
                if not ended or got.get("error"):
                    yield got
                if ended:
                    return
        except OSError:
            ended = True
            yield {"end": True, "error": "closed"}
        finally:
            self._waiting.pop(mid, None)
            if not ended:                                     # Stop, or a page that left
                try:
                    await self.write({"op": "stop", "id": mid})
                except OSError:
                    pass

    async def close(self) -> bool:
        """True once the process is gone and the model's server said it kept nothing."""
        try:
            await self.write({"op": "close"})
            self.proc.stdin.close()
            await asyncio.wait_for(self.proc.wait(), CLOSE_S)
        except (OSError, asyncio.TimeoutError):
            pass
        if self.proc.returncode is None:
            self.proc.kill()
            await self.proc.wait()
        if self._reader:
            await self._reader
        return self.forgotten is True


_rooms: dict[str, Room] = {}
_opening = asyncio.Lock()                                     # the limit is read and the room counted in one go


async def open_room(pub: object) -> dict:
    if not isinstance(pub, str) or not 80 <= len(pub) <= 100:
        raise InfiniteError(422, "invalid", "A public key is needed")
    env = {k: os.environ[k] for k in ("PATH", "LANG") if k in os.environ} | {"XDG_RUNTIME_DIR": f"/run/user/{os.geteuid()}"}
    async with _opening:
        for sid in [s for s, r in _rooms.items() if r.proc.returncode is not None]:
            del _rooms[sid]
        if len(_rooms) >= MAX_ROOMS:
            raise InfiniteError(409, "too_many", f"At most {MAX_ROOMS} Infinite pages at once")
        try:
            proc = await asyncio.create_subprocess_exec(
                *_command(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                limit=LINE_MAX, env=env, cwd="/")
        except OSError:
            raise InfiniteError(503, "no_room", "Infinite does not run on this server's system or processor") from None
        room = Room(proc)
        sid = secrets.token_urlsafe(24)
        _rooms[sid] = room                                    # counted while it starts
    try:
        theirs = await room.hello(pub)
    except (OSError, ValueError, asyncio.TimeoutError):
        del _rooms[sid]
        if proc.returncode is None:
            proc.kill()
        raise InfiniteError(503, "no_room", "The protected process could not start on this server") from None
    return {"sid": sid, "pub": theirs, "held": room.held}


def room(sid: str) -> Room:
    found = _rooms.get(sid)
    if found is None or found.proc.returncode is not None:
        raise InfiniteError(404, "closed", "This Infinite conversation is closed")
    return found


async def close_room(sid: str) -> bool:
    found = _rooms.pop(sid, None)
    return await found.close() if found else True


async def close_all() -> None:
    await asyncio.gather(*(close_room(s) for s in list(_rooms)))


# ---- the models --------------------------------------------------------------------------------------------------------
def engine_of(m: dict) -> str:
    """The program serving a model ("" = not known): what `forget` has to ask."""
    if m.get("server") == "ollama":
        return "ollama"
    head = m["id"].partition("/")[0]
    return head if head in ("sglang", "vllm", "llamacpp", "dwarfstar") else ""


async def models() -> list[dict]:
    """The conversation models served by this very computer; `erases`: its engine can be asked to forget."""
    from . import kokpit_chat as chat
    from . import local_models as lm
    here = [m for m in await chat.text_models() if m["machine"] == "here" and not m["added"]]
    known = {m["id"]: m for m in (await lm.discover())["models"]}
    out = [{"id": m["id"], "name": m["name"], "loaded": m["loaded"], "erases": engine_of(known[m["id"]]) in ("ollama", "sglang", "vllm")}
           for m in chat.one_per_model(here) if m["id"] in known]
    return sorted(out, key=lambda m: not m["erases"])


async def target(model: str) -> dict:
    """Where the process sends the conversation, and how much of it this model can take."""
    from . import kokpit_context as context
    from . import kokpit_window
    from . import local_models as lm
    if model not in {m["id"] for m in await models()}:
        raise InfiniteError(404, "model_not_found", "This model is not available right now")
    m = await lm.route(model)
    if m is None:
        raise InfiniteError(404, "model_not_found", "This model is not available right now")
    window = await asyncio.to_thread(context.window, model)
    most = context.output_tokens(window, 8192)
    return {"base": m["base"], "upstream": m.get("upstream") or model, "engine": engine_of(m), "most": most,
            "chars": context.room(window, most, 2000, kokpit_window.choice(model) is not None)}


# ---- what the person saved: sealed by the page, opaque here -----------------------------------------------------------
def _folder() -> Path:
    d = config.state_dir("infinite")
    d.chmod(0o700)
    return d


def _sealed(v: object) -> dict:
    if not isinstance(v, dict) or not isinstance(v.get("n"), str) or not isinstance(v.get("ct"), str) or len(v["n"]) != 16:
        raise InfiniteError(422, "invalid", "Only sealed data is kept here")
    return {"n": v["n"], "ct": v["ct"]}


def _file(cid: str) -> Path:
    if not ID_RE.match(cid):
        raise InfiniteError(404, "not_found", "No such conversation")
    return _folder() / f"{cid}.json"


def vault() -> dict | None:
    return config.read_json(_folder() / "vault.json", None)


def saved() -> list[dict]:
    out = []
    for f in _folder().glob("*.json"):
        if ID_RE.match(f.stem):
            data = config.read_json(f, None)
            if isinstance(data, dict) and "head" in data:
                out.append({"id": f.stem, "head": data["head"]})
    return out


def new_vault(body: dict) -> dict:
    """Made once: written over, it would lose the key of everything saved."""
    salt, iterations = body.get("salt"), body.get("iterations")
    if not isinstance(salt, str) or len(salt) != 24 or not isinstance(iterations, int) or not MIN_ITERATIONS <= iterations <= 10_000_000:
        raise InfiniteError(422, "invalid", "Not a vault")
    data = {"salt": salt, "iterations": iterations, **_sealed(body)}
    whole = _folder() / f".vault-{secrets.token_hex(8)}"      # written whole, then given its name: never half a vault
    try:
        config.write_json(whole, data, mode=0o600)
        os.link(whole, _folder() / "vault.json")
    except FileExistsError:
        raise InfiniteError(409, "exists", "There is already a passphrase") from None
    finally:
        whole.unlink(missing_ok=True)
    return data


def read(cid: str) -> dict:
    data = config.read_json(_file(cid), None)
    if not isinstance(data, dict):
        raise InfiniteError(404, "not_found", "No such conversation")
    return data


def save(cid: str, body: dict) -> None:
    f = _file(cid)
    if vault() is None:
        raise InfiniteError(409, "no_vault", "Choose a passphrase first")
    if not f.exists() and len(saved()) >= MAX_SAVED:
        raise InfiniteError(409, "too_many", f"At most {MAX_SAVED} saved conversations")
    config.write_json(f, {"head": _sealed(body.get("head")), "body": _sealed(body.get("body"))}, mode=0o600)


def remove(cid: str) -> None:
    _file(cid).unlink(missing_ok=True)


def forget_all() -> None:
    """A lost passphrase: the conversations cannot be read by anyone any more, they go with it."""
    for s in saved():
        remove(s["id"])
    (_folder() / "vault.json").unlink(missing_ok=True)
