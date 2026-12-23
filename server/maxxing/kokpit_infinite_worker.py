"""Kokpit Infinite: the only process that sees an Infinite conversation in clear.

One per open Infinite page, started by kokpit_infinite.py and gone with it. The page and this process agree on a key
(ECDH P-256, HKDF, AES-256-GCM) that the Hub between them never has: it relays sealed lines. Nothing is written to a
disk nor logged here, and errors never quote what was said. Python cannot erase a string: what erases the
conversation is the end of this process (the kernel never gives its memory to another one without clearing it).

The model has to read the conversation, so its server holds it in clear while it answers; `forget` asks it to drop
what it kept. Whoever is root on this computer can read any memory, this one included.

Run by path with `python -I` (no import of maxxing): stdin and stdout are JSON lines.
  in   {op: hello, pub} | {op: ask, id, n, ct, base, upstream, engine, chars, most} | {op: file, id, n, ct}
       | {op: stop, id} | {op: ping} | {op: close}
  out  {pub, held} | {id, n, ct} | {id, end} | {forgotten}
"""
from __future__ import annotations

import asyncio
import base64
import ctypes
import json
import os
import resource
import shutil
import sys
from pathlib import Path
from typing import AsyncIterator
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

IDLE_S = 300                 # no sign of the page for this long: it is gone, so is the conversation
LINE_MAX = 64 * 1024 * 1024
PAD = 512                    # sealed texts come in steps of this size: their length says little of the words
ROUNDS = 24                  # times a model may use its tools before it has to answer
CMD_TIMEOUT_S = 120
OUTPUT_CHARS = 12_000        # of a command, given back to the model
FILE_MAX = 20 * 1024 * 1024
BOX_BYTES = 2 * 1024 ** 3    # each of the two folders of the sandbox, in memory
SHM_BYTES = 64 * 1024 * 1024
HOME = "/home/infinite"

CHAT = "You are a helpful assistant. Answer in the language of the person."
BOXED = (f"You work on a real Linux computer through your tools: a sandbox made for this conversation, kept in memory and "
         f"erased when it closes. Your folder is {HOME}; the files you leave there can be downloaded by the person. There "
         "is no network and nothing else of the computer can be reached: never promise to go online. Do the work "
         "with the tools, check the result, then say in a few words what you did. Answer in the language of the person.")
NO_TOOLS = "Your tools do not work with this model: say plainly that you could not run anything."
TOOLS = [
    {"type": "function", "function": {"name": "run_command", "description": "Runs a bash command in the sandbox and "
     "returns what it prints.", "parameters": {"type": "object", "required": ["command"], "properties": {
         "command": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "write_file", "description": "Writes a text file in the sandbox.",
     "parameters": {"type": "object", "required": ["path", "content"], "properties": {
         "path": {"type": "string", "description": f"Relative to {HOME}"}, "content": {"type": "string"}}}}},
]

# Runs inside the sandbox, for as long as it lives. A command writes to a file of the sandbox, never to a pipe: one that
# prints without end fills its own small disk, not this computer's memory.
AGENT = r"""
import base64, json, os, signal, subprocess, sys
HOME, OUT, CMD = os.environ["HOME"], "/tmp/.out", "/tmp/.cmd"
def inside(p):
    real = os.path.realpath(os.path.join(HOME, p))
    if real != HOME and not real.startswith(HOME + "/"):
        raise ValueError("outside the folder")
    return real
def run(q):
    with open(CMD, "w", encoding="utf-8") as f:      # never an argument: those are read by every account of the computer
        f.write(q["command"])
    with open(OUT, "wb") as f:
        p = subprocess.Popen(["bash", CMD], stdin=subprocess.DEVNULL, stdout=f, stderr=f, start_new_session=True)
        try:
            code = p.wait(q["timeout"])
        except subprocess.TimeoutExpired:
            code = "stopped after %d s" % q["timeout"]
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait()
    size, most = os.path.getsize(OUT), q["most"]
    with open(OUT, "rb") as f:
        head = f.read(most)
        if size > most:
            f.seek(-(most // 2), 2)
            head = head[: most // 2] + b"\n[...]\n" + f.read()
    os.unlink(OUT)
    return {"code": code, "out": head.decode("utf-8", "replace")}
def write(q):
    p = inside(q["path"])
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(q["content"])
    return {"code": 0, "out": "written"}
def files(q):
    out = []
    for d, dirs, names in os.walk(HOME):
        dirs[:] = [x for x in dirs if not x.startswith(".") and x not in ("node_modules", "__pycache__")]
        for n in names:
            p = os.path.join(d, n)
            if not n.startswith(".") and os.path.isfile(p) and not os.path.islink(p):
                out.append({"path": os.path.relpath(p, HOME), "size": os.path.getsize(p)})
    return {"files": sorted(out, key=lambda f: f["path"])[:50]}
def read(q):
    p = inside(q["path"])
    if not os.path.isfile(p) or os.path.getsize(p) > q["most"]:
        raise ValueError("no such file, or too large")
    with open(p, "rb") as f:
        return {"data": base64.b64encode(f.read()).decode()}
for line in sys.stdin:
    q = json.loads(line)
    try:
        a = {"run": run, "write": write, "files": files, "read": read}[q["do"]](q)
    except Exception as e:
        a = {"code": 1, "out": "%s: %s" % (type(e).__name__, e)}
    print(json.dumps(a), flush=True)
"""


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


# ---- what protects this process ------------------------------------------------------------------------------------
def _no_swap() -> bool:
    """Nothing of this process (nor of the sandbox, in the same group) can reach a swap file."""
    try:
        if len(Path("/proc/swaps").read_text().strip().splitlines()) <= 1:
            return True
        group = Path("/proc/self/cgroup").read_text().strip().rpartition("::")[2]
        return Path(f"/sys/fs/cgroup{group}/memory.swap.max").read_text().strip() == "0"
    except OSError:
        return False


def harden() -> dict:
    """What holds, told to the page as it is. dump: no core dump, no debugger of the same user; swap: never on a disk
    (box_swap: the sandbox neither)."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    libc = ctypes.CDLL(None, use_errno=True)
    dump = libc.prctl(4, 0, 0, 0, 0) == 0                                    # PR_SET_DUMPABLE
    locked = False
    if resource.getrlimit(resource.RLIMIT_MEMLOCK)[1] == resource.RLIM_INFINITY:    # a small limit would make malloc fail
        resource.setrlimit(resource.RLIMIT_MEMLOCK, (resource.RLIM_INFINITY,) * 2)
        locked = libc.mlockall(1 | 2) == 0                                   # MCL_CURRENT | MCL_FUTURE
    swap = _no_swap()
    return {"dump": dump, "swap": swap or locked, "box_swap": swap}


# ---- the key shared with the page ----------------------------------------------------------------------------------
class Channel:
    """Two keys, one per direction; each message has the next number as its nonce, and an old one is refused."""

    def __init__(self, theirs: bytes):
        mine = ec.generate_private_key(ec.SECP256R1())
        self.pub = mine.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))

        def key(way: bytes) -> AESGCM:
            return AESGCM(HKDF(hashes.SHA256(), 32, salt=theirs + self.pub, info=b"kokpit-infinite " + way).derive(shared))

        self._in, self._out, self._seen, self._sent = key(b"up"), key(b"down"), 0, 0

    def open(self, op: str, n: object, ct: object) -> dict:
        if not isinstance(n, int) or not self._seen < n < 2 ** 53 or not isinstance(ct, str):
            raise ValueError("sealed")
        data = json.loads(self._in.decrypt(n.to_bytes(12, "big"), base64.b64decode(ct), op.encode()))
        self._seen = n
        if not isinstance(data, dict):
            raise ValueError("sealed")
        return data

    def seal(self, mid: int, data: dict) -> dict:
        self._sent += 1
        text = json.dumps(data, ensure_ascii=False).encode("utf-8", "replace")
        text += b" " * (-len(text) % PAD)
        return {"id": mid, "n": self._sent, "ct": b64(self._out.encrypt(self._sent.to_bytes(12, "big"), text, b"%d" % mid))}


# ---- the sandbox ---------------------------------------------------------------------------------------------------
def box_command() -> list[str]:
    """Bubblewrap: the programs of this computer, read-only; two folders in memory; no network, no other process, no
    file of anyone. All of it goes when the process ends."""
    args = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv",
            "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin", "--setenv", "HOME", HOME, "--setenv", "LANG", "C.UTF-8",
            "--hostname", "infinite", "--ro-bind", "/usr", "/usr"]
    for d in ("/bin", "/sbin", "/lib", "/lib64"):
        if os.path.islink(d):
            args += ["--symlink", os.readlink(d), d]
        elif os.path.isdir(d):
            args += ["--ro-bind", d, d]
    for f in ("/etc/alternatives", "/etc/ld.so.cache", "/etc/fonts"):
        args += ["--ro-bind-try", f, f]
    return [*args, "--proc", "/proc", "--dev", "/dev", "--size", str(SHM_BYTES), "--tmpfs", "/dev/shm", "--remount-ro", "/dev", "--size", str(BOX_BYTES), "--tmpfs", "/tmp",
            "--size", str(BOX_BYTES), "--tmpfs", HOME, "--remount-ro", "/", "--chdir", HOME,
            "--", "/usr/bin/python3", "-I", "-c", AGENT]


class Box:
    def __init__(self) -> None:
        self._proc: asyncio.subprocess.Process | None = None
        self._turn = asyncio.Lock()

    @property
    def open(self) -> bool:
        return self._proc is not None

    async def do(self, what: str, **args) -> dict:
        # Stop leaves the command under way to end by itself: its answer is read, so the next one gets its own
        return await asyncio.shield(self._do({"do": what, **args}))

    async def _do(self, q: dict) -> dict:
        async with self._turn:
            if self._proc is None or self._proc.returncode is not None:
                if not shutil.which("bwrap"):
                    return {"code": 1, "out": "The sandbox cannot run on this server"}
                self._proc = await asyncio.create_subprocess_exec(
                    *box_command(), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, limit=LINE_MAX)
            try:
                self._proc.stdin.write(json.dumps(q).encode() + b"\n")
                await self._proc.stdin.drain()
                if line := await self._proc.stdout.readline():
                    return json.loads(line)
            except (OSError, ValueError):
                pass
            self.kill()
            return {"code": 1, "out": "The sandbox stopped: its files are gone"}

    def kill(self) -> None:
        if self._proc is not None and self._proc.returncode is None:
            self._proc.kill()
        self._proc = None


# ---- the model -----------------------------------------------------------------------------------------------------
def _local(base: str) -> str:
    """Only this very computer: the conversation never goes on a network."""
    u = urlsplit(base)
    if u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("not local")
    return base


def fit(messages: object, chars: int) -> tuple[list[dict], int]:
    """The latest messages the model can take, from the person first, and how many older ones are left out."""
    clean = [{"role": m["role"], "content": str(m["content"])} for m in (messages if isinstance(messages, list) else [])
             if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")]
    kept: list[dict] = []
    for m in reversed(clean):
        chars -= len(m["content"])
        if chars < 0 and kept:
            break
        kept.append(m)
    while kept and kept[-1]["role"] != "user":
        kept.pop()
    return kept[::-1], len(clean) - len(kept)


async def forget(engine: str, base: str, upstream: str) -> bool:
    """Asks a model server to drop what it kept of the conversation (its cache of the text already read)."""
    asks = {"ollama": ("/api/generate", {"model": upstream, "keep_alive": 0}), "sglang": ("/flush_cache", {}),
            "vllm": ("/reset_prefix_cache", {})}
    if engine not in asks:
        return False
    path, body = asks[engine]
    try:
        async with httpx.AsyncClient(timeout=15, trust_env=False) as c:
            return (await c.post(base + path, json=body)).status_code == 200
    except httpx.HTTPError:
        return False


class Refusal(Exception):
    """The model server said no; its status only."""


async def _stream(client: httpx.AsyncClient, base: str, body: dict) -> AsyncIterator[dict]:
    async with client.stream("POST", f"{base}/v1/chat/completions", json=body) as r:
        if r.status_code != 200:
            raise Refusal(r.status_code)
        async for raw in r.aiter_lines():
            if raw.startswith("data:"):
                try:
                    event = json.loads(raw[5:])
                except ValueError:
                    continue                                  # "[DONE]"
                if isinstance(event, dict):
                    yield ((event.get("choices") or [{}])[0]).get("delta") or {}


def _collect(calls: dict[int, dict], pieces: object) -> None:
    """The tool calls of an answer arrive in fragments, by index."""
    for p in pieces if isinstance(pieces, list) else []:
        call = calls.setdefault(int(p.get("index") or 0), {"id": "", "name": "", "arguments": ""})
        fn = p.get("function") or {}
        call["id"], call["name"] = p.get("id") or call["id"], fn.get("name") or call["name"]
        args = fn.get("arguments") or ""
        call["arguments"] += args if isinstance(args, str) else json.dumps(args)


async def _use(box: Box, call: dict) -> tuple[str, str]:
    """(what the person sees of the call, what it gave)."""
    try:
        args = json.loads(call["arguments"] or "{}")
        if call["name"] == "run_command":
            shown, q = str(args["command"]), {"what": "run", "command": str(args["command"]), "timeout": CMD_TIMEOUT_S, "most": OUTPUT_CHARS}
        elif call["name"] == "write_file":
            shown, q = f"write {args['path']}", {"what": "write", "path": str(args["path"]), "content": str(args["content"])}
        else:
            return call["name"], "Unknown tool"
    except (ValueError, KeyError, TypeError):
        return call["name"], "Unreadable arguments: send them again as JSON"
    got = await box.do(**q)
    out = str(got.get("out") or "")
    return shown, out if got.get("code") == 0 else f"{out}\n[exit: {got.get('code')}]"


async def answer(box: Box, q: dict, data: dict) -> AsyncIterator[dict]:
    """{delta} as it is written, {thinking}, {command, output} for each command, {files}, {older: n} messages left out."""
    boxed = data.get("box") is True
    messages, older = fit(data.get("messages"), int(q["chars"]))
    if not messages:
        yield {"error": "empty"}
        return
    if older:
        yield {"older": older}
    messages = [{"role": "system", "content": BOXED if boxed else CHAT}, *messages]
    offer = TOOLS if boxed else []
    wrote = False
    async with httpx.AsyncClient(timeout=httpx.Timeout(900, connect=10), trust_env=False) as client:
        for turn in range(ROUNDS + 1):
            body = {"model": q["upstream"], "stream": True, "messages": messages, "max_tokens": int(q["most"])}
            if offer:
                body["tools"] = offer
                if turn == ROUNDS:
                    body["tool_choice"] = "none"
            calls: dict[int, dict] = {}
            said, thinking = "", False
            try:
                async for piece in _stream(client, q["base"], body):
                    _collect(calls, piece.get("tool_calls"))
                    if not thinking and (piece.get("reasoning") or piece.get("reasoning_content")):
                        thinking = True
                        yield {"thinking": True}
                    if text := piece.get("content"):
                        if not said and wrote:
                            text = f"\n\n{text}"
                        said, wrote = said + text, True
                        yield {"delta": text}
            except Refusal as e:
                if not offer or turn or e.args[0] not in (400, 422):
                    raise
                offer = []                                    # a model without tools
                messages[0]["content"] += f" {NO_TOOLS}"
                continue
            if not calls or not offer or turn == ROUNDS:
                break
            wanted = [c for _, c in sorted(calls.items())]
            for n, call in enumerate(wanted):
                call["id"] = call["id"] or f"call_{turn}_{n}"
            messages.append({"role": "assistant", "content": said, "tool_calls": [
                {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}} for c in wanted]})
            for call in wanted:
                shown, out = await _use(box, call)
                yield {"command": shown[:4000], "output": out[:4000]}
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": out})
    if box.open:
        yield {"files": (await box.do("files")).get("files") or []}
    if not wrote:
        yield {"error": "empty"}


# ---- the line with the Hub -----------------------------------------------------------------------------------------
class Worker:
    def __init__(self) -> None:
        self.box = Box()
        self.channel: Channel | None = None
        self.tasks: dict[int, asyncio.Task] = {}
        self.used: set[tuple[str, str, str]] = set()

    def say(self, line: dict) -> None:
        sys.stdout.write(json.dumps(line) + "\n")
        sys.stdout.flush()

    async def _ask(self, q: dict, data: dict) -> None:
        mid, wrong = q["id"], ""
        try:
            self.used.add((q["engine"], _local(q["base"]), q["upstream"]))
            async for event in answer(self.box, q, data):
                self.say(self.channel.seal(mid, event))
        except Refusal:
            wrong = "model_error"
        except (httpx.HTTPError, ValueError, KeyError):
            wrong = "server_unreachable"
        if wrong:
            self.say(self.channel.seal(mid, {"error": wrong}))

    async def _file(self, q: dict, data: dict) -> None:
        got = await self.box.do("read", path=str(data.get("path") or ""), most=FILE_MAX) if self.box.open else {}
        self.say(self.channel.seal(q["id"], {"data": got["data"]} if "data" in got else {"error": "not_found"}))

    def _ended(self, mid: int, task: asyncio.Task) -> None:
        self.tasks.pop(mid, None)
        if not task.cancelled():
            task.exception()                                  # read, so that asyncio never prints it
        self.say({"id": mid, "end": True})

    def _take(self, q: dict) -> None:
        op, mid = q.get("op"), q.get("id")
        if op == "stop":
            if task := self.tasks.get(mid):
                task.cancel()
        elif op in ("ask", "file") and self.channel:
            try:
                data = self.channel.open(op, q.get("n"), q.get("ct"))
            except (InvalidTag, ValueError):
                self.say({"id": mid, "end": True, "error": "sealed"})
                return
            task = self.tasks[mid] = asyncio.create_task(self._ask(q, data) if op == "ask" else self._file(q, data))
            task.add_done_callback(lambda t: self._ended(mid, t))

    async def run(self) -> None:
        held = harden()
        lines = asyncio.StreamReader(limit=LINE_MAX)
        await asyncio.get_running_loop().connect_read_pipe(lambda: asyncio.StreamReaderProtocol(lines), sys.stdin)
        try:
            while line := await asyncio.wait_for(lines.readline(), IDLE_S):
                q = json.loads(line)
                if q.get("op") == "hello" and self.channel is None:
                    self.channel = Channel(base64.b64decode(q["pub"]))
                    self.say({"pub": b64(self.channel.pub), "held": held})
                elif q.get("op") == "close":
                    break
                else:
                    self._take(q)
        except (asyncio.TimeoutError, ValueError, KeyError):
            pass
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        self.box.kill()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.say({"forgotten": all(await asyncio.gather(*(forget(*u) for u in self.used)))})


if __name__ == "__main__":
    try:
        asyncio.run(Worker().run())
    except BrokenPipeError:                                   # the Hub is gone: nobody to tell
        pass
