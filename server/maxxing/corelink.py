"""Kokpit: the server behind its Rust front, `kokpit-core` (core/).

`kokpit serve` opens the ports, hands them to the front and becomes it (same process id: systemd sees one service). The
front starts this same command again as its child, on a private socket, and starts it again when it falls. It answers the
page, the live updates and the refusals by itself; every other request comes here with who the visitor is.

Without the program (another system or processor, KOKPIT_CORE=0) or when it does not run, Python holds the port alone, as
before."""
from __future__ import annotations

import asyncio
import json
import os
import platform
import socket
import subprocess
import sys
from pathlib import Path

from . import bus, config

FD_ENV = "KOKPIT_CORE_SOCKET_FD"
PEER, SCHEME, CALL = b"x-kokpit-core-peer", b"x-kokpit-core-scheme", b"x-kokpit-core-call"
PLAN = b"x-kokpit-core-plan"      # an answer of a model: the front can carry it (kokpit_chat.plan_for_front)
NEWS_S = 5.0            # how often the front hears from here at least; it gives up after 60 s of silence


def wanted() -> Path:
    """The Rust program for this machine, there or not (KOKPIT_CORE=0 only keeps it from the port)."""
    asked = os.environ.get("KOKPIT_CORE", "")
    return Path(asked) if asked not in ("", "0") else config.CODE / "core" / "bin" / f"kokpit-core-{platform.machine()}"


def binary() -> Path | None:
    """The front for this machine, once it has shown that it runs here."""
    if os.environ.get("KOKPIT_CORE") == "0" or not sys.platform.startswith("linux"):
        return None
    p = wanted()
    if not p.is_file():
        return None
    try:
        r = subprocess.run([str(p), "--version"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            return p
        why = f"exit {r.returncode}"
    except (OSError, subprocess.SubprocessError) as e:
        why = str(e)
    print(f"{p} does not run here ({why}): Python holds the port alone", flush=True)
    return None


# -P and the code's own folder: the service runs in the workspace, where an agent may write a `maxxing` or a `uvicorn.py`
START = "import sys; sys.path.insert(0, sys.argv.pop(1)); from maxxing.cli import main; sys.exit(main())"


def become(program: Path, port: int, doors: list[tuple[socket.socket, str | None]]) -> None:
    """Replaces this process by the front. Only returns by an exception (the program cannot be started)."""
    spec = {"state": str(config.STATE), "backend": [sys.executable, "-P", "-c", START, str(config.CODE / "server"), "serve", "--port", str(port)],
            "doors": [{"fd": s.fileno(), "secret": secret} for s, secret in doors]}
    r, w = os.pipe()                                 # not the command line: a secret there shows in `ps`
    with os.fdopen(w, "w") as f:
        json.dump(spec, f)                           # a few hundred bytes: a pipe holds 64 kB
    for s, _ in doors:
        s.listen(2048)
        s.set_inheritable(True)
    os.set_inheritable(r, True)
    sys.stdout.flush()
    os.execv(program, [str(program), "--spec-fd", str(r)])


def inherited() -> socket.socket | None:
    """The private socket, when this process was started by the front."""
    fd = os.environ.pop(FD_ENV, "")                  # not for what this server starts
    if not fd.isdigit():
        return None
    s = socket.socket(fileno=int(fd))
    s.set_inheritable(False)
    return s


def policy(app) -> dict:
    """What the front must know to answer by itself."""
    from . import bodylimit, webbuild
    return {"dist": str(webbuild.active_dist()),
            "own": sorted({p.split("/")[1] for p in app.state.paths if not p.startswith("/api/")}),
            "open_prefixes": list(bodylimit.OPEN_PREFIXES), "open_paths": list(bodylimit.OPEN_PATHS)}


class Behind:
    """ASGI middleware, outermost: the visitor's address and scheme are the ones the front saw (it takes these headers
    out of every request it receives), and the front's own calls are answered."""

    def __init__(self, app, port: int) -> None:
        self.app, self.server = app, (config.local_host().strip("[]"), port)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        ours = {k: v.decode("latin-1") for k, v in scope["headers"] if k in (PEER, SCHEME, CALL, PLAN)}
        if CALL in ours and scope["type"] == "http":
            return await (self._feed(receive, send) if scope["path"] == "/_core/feed" else self._call(scope["path"], receive, send))
        https = ours.get(SCHEME) == "https"
        scope = {**scope, "headers": [(k, v) for k, v in scope["headers"] if k not in (PEER, SCHEME, CALL, PLAN)],
                 "client": (ours.get(PEER, "?"), 0), "server": self.server, "kokpit_plan": ours.get(PLAN, ""),
                 "scheme": {"http": "http", "websocket": "ws"}[scope["type"]] + ("s" if https else "")}
        await self.app(scope, receive, send)

    async def _call(self, path: str, receive, send) -> None:
        body = b""
        while (msg := await receive())["type"] == "http.request":
            body += msg.get("body", b"")
            if not msg.get("more_body"):
                break
        said, answer = json.loads(body), None
        from . import kokpit_chat, kokpit_context
        if path == "/_core/browsers":
            bus.core_browsers(int(said["open"]))
            kokpit_chat.front_answers = said["answers"]
        elif path == "/_core/tool":
            answer = await kokpit_chat.tool_for_front(said)
        elif path == "/_core/saved":
            try:
                await asyncio.to_thread(kokpit_context.save_files, said["member"], said["chat"])
            except OSError as e:                     # the database has it all: a full or read-only folder stops nothing
                kokpit_chat.log.warning("kokpit: conversation %s not written to its folder: %s", said["chat"], e)
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": json.dumps(answer).encode()})

    async def _feed(self, receive, send) -> None:
        """One JSON per line: {"policy": …} first and when it changes, {"topics": […]}, {} to say it is alive."""
        topics = bus.subscribe()

        async def left() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass
        gone = asyncio.create_task(left())

        async def say(news: dict) -> None:
            await send({"type": "http.response.body", "body": json.dumps(news).encode() + b"\n", "more_body": True})
        try:
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/x-ndjson")]})
            told = None
            while not gone.done():
                now = await asyncio.to_thread(policy, self.app)
                if now != told:
                    await say({"policy": now})
                    told = now
                news = asyncio.ensure_future(topics.get())
                await asyncio.wait({news, gone}, timeout=NEWS_S, return_when=asyncio.FIRST_COMPLETED)
                if not news.done():
                    news.cancel()
                    await say({})
                    continue
                merged = set(news.result())
                while not topics.empty():
                    merged.update(topics.get_nowait())
                await say({"topics": sorted(merged)})
        finally:
            gone.cancel()
            bus.unsubscribe(topics)
            bus.core_browsers(0)


def serve(sock: socket.socket, port: int, **opts) -> int:
    """Runs the server on the private socket."""
    import uvicorn

    from .app import create_app
    server = uvicorn.Server(uvicorn.Config(Behind(create_app(), port), proxy_headers=False, **opts))
    server.run(sockets=[sock])
    return 0 if server.started else 3
