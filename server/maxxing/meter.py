"""Stats mode: a relay between a harness (or a chat) and its local model server that times what goes through it.

    python -I /path/to/maxxing/meter.py BASE DIR [MODEL KEY]    prints the port it listens on, on 127.0.0.1

With MODEL and KEY (a member's sandbox), it is also a gate: this model may be asked for words and described, and nothing else of the
server (no model removed, downloaded or changed, no other one used or named, no address opened by the server itself), under this KEY only.
What goes through is written again from what was understood, never copied: headers, path, model. It listens on a unix socket too ("PORT PATH"
printed), which the walls of the sandbox let in.

STDLIB ONLY, runs as a script (kokpit_stats.py starts it). Started only while `stats_mode` is on: by the turn runner for
its session, and once by the server for the chats. An address is `http://127.0.0.1:PORT/KEY/<path of the model server>`;
KEY is the session or the chat. The bytes are copied as they come, in both directions: nothing is added, held back or
rewritten, except the connection headers and `Accept-Encoding` (a compressed answer could not be counted). A client that
leaves closes the request on the model server too.

DIR/KEY.json = {v, at, live: [call], calls: [the last CALLS_MAX], total}, figures and the model's name only, never a word
of the conversation. A call: {at, end, route, model, status, ttft_ms, gen_ms, ms, in, out, cached, reasoning, exact, chars,
messages, tools, max_tokens, temperature, stop}. `out` is estimated while `exact` is false: one token per chunk, or the
characters per token this model had in its last answer when a chunk carries several tokens.

It ends once the process that started it is gone and nothing is going through it any more.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

KEY_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,99}\Z")
ROUTES = ("/chat/completions", "/messages", "/responses", "/completions", "/api/chat", "/api/generate")
# through a gate (the last one: the context window of a model of Ollama)
ASKED = ("/v1/chat/completions", "/v1/messages", "/v1/messages/count_tokens", "/v1/responses", "/v1/completions", "/api/show")
CALLS_MAX, KEYS_MAX = 200, 50
HEAD_MAX, LINE_MAX = 256 * 1024, 4 * 1024 * 1024
WRITE_S, ORPHAN_S = 0.5, 2.0
BODY_MAX = 512 * 1024 * 1024
HOP = {"connection", "keep-alive", "proxy-connection", "accept-encoding", "host", "transfer-encoding", "content-length", "expect"}
SUMS = ("in", "out", "cached", "reasoning", "ttft_ms", "gen_ms", "ms")
CRLF = "\r\n"
GATE_HEADERS = ("accept", "authorization", "x-api-key", "anthropic-version", "anthropic-beta")
PICTURES = ("url", "image_url", "data")
# never sent on by a gate: another model or adapter of the owner, a server to ask, an answer too long to be counted
UNHEARD = {"model", "name", "models", "fallbacks", "draft_model", "adapters", "lora", "lora_path", "mcp_servers", "logprobs", "top_logprobs",
           "n_probs"}


def _num(v: object) -> int:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e12 else 0


def _dict(v: object) -> dict:
    return v if isinstance(v, dict) else {}


def _list(v: object) -> list:
    return v if isinstance(v, list) else []


def _chars(*texts: object) -> int:
    return sum(len(x) for x in texts if isinstance(x, str))


# ---- what an answer says ---------------------------------------------------------------------------------------------
def usage_of(event: dict) -> dict:
    """{in, out, cached, reasoning} of an answer or a stream event, whatever the protocol; `in` counts the cached ones."""
    if "eval_count" in event:                                        # Ollama's own API
        return {"in": _num(event.get("prompt_eval_count")), "out": _num(event["eval_count"]), "cached": 0, "reasoning": 0}
    out: dict[str, int] = {}
    for u in (event.get("usage"), _dict(event.get("message")).get("usage"), _dict(event.get("response")).get("usage")):
        if not isinstance(u, dict):
            continue
        read = _num(u.get("cache_read_input_tokens"))                # Anthropic counts them apart
        details = _dict(u.get("completion_tokens_details") or u.get("output_tokens_details"))
        got = {"in": _num(u.get("prompt_tokens")) or _num(u.get("input_tokens")) + read + _num(u.get("cache_creation_input_tokens")),
               "out": _num(u.get("completion_tokens") or u.get("output_tokens")),
               "cached": read or _num(_dict(u.get("prompt_tokens_details") or u.get("input_tokens_details")).get("cached_tokens")),
               "reasoning": _num(u.get("reasoning_tokens") or details.get("reasoning_tokens"))}
        out = {k: max(v, out.get(k, 0)) for k, v in got.items()}
    return out


def written(event: dict) -> int:
    """Characters the model wrote in this event: words, reasoning, arguments of a tool."""
    n = 0
    for c in map(_dict, _list(event.get("choices"))):
        d = _dict(c.get("delta"))
        n += _chars(d.get("content"), d.get("reasoning") or d.get("reasoning_content"), c.get("text"))
        for call in map(_dict, _list(d.get("tool_calls"))):
            fn = _dict(call.get("function"))
            n += _chars(fn.get("name"), fn.get("arguments"))
    kind, d = event.get("type"), event.get("delta")
    if kind == "content_block_delta":
        n += _chars(*(_dict(d).get(k) for k in ("text", "thinking", "partial_json")))
    elif isinstance(kind, str) and kind.startswith("response.") and kind.endswith(".delta"):
        n += _chars(d)
    elif "done" in event:                                            # Ollama's own API
        said = _dict(event.get("message"))
        n += _chars(said.get("content"), said.get("thinking"), event.get("response"))
    return n


def stop_of(event: dict) -> str:
    """Why the model stopped ("" = it goes on)."""
    ended = event.get("type") in ("response.completed", "response.incomplete", "response.failed")
    why = _dict(next(iter(_list(event.get("choices"))), None)).get("finish_reason") or _dict(event.get("delta")).get("stop_reason") \
        or event.get("stop_reason") or event.get("done_reason") or (_dict(event.get("response")).get("status") if ended else "")
    return why[:40] if isinstance(why, str) else ""


class Call:
    """One request to the model, as it goes. `ratio`: characters per token of each model, from its last whole answer."""

    def __init__(self, route: str, body: bytes, ratio: dict[str, float]) -> None:
        try:
            asked = _dict(json.loads(body))
        except (ValueError, RecursionError):
            asked = {}
        heat = asked.get("temperature")
        self.ratio, self.t0, self.first, self.last, self.chunks = ratio, time.monotonic(), 0.0, 0.0, 0
        self.held, self.mode, self.unread = bytearray(), "", 0
        self.row = {"at": time.time(), "end": None, "route": route.rsplit("/v1", 1)[-1][:40], "model": str(asked.get("model") or "")[:200],
                    "status": 0, "ttft_ms": None, "gen_ms": 0, "ms": 0, "in": 0, "out": 0, "cached": 0, "reasoning": 0, "exact": False,
                    "chars": 0, "messages": len(_list(asked.get("messages") or asked.get("input"))), "tools": len(_list(asked.get("tools"))),
                    "max_tokens": _num(asked.get("max_tokens") or asked.get("max_completion_tokens") or asked.get("max_output_tokens")),
                    "temperature": heat if isinstance(heat, (int, float)) and abs(heat) < 1e6 else None, "stop": ""}

    def answer(self, status: int, kind: str) -> None:
        self.row["status"] = status
        self.mode = "lines" if "event-stream" in kind or "ndjson" in kind else "json"

    def feed(self, data: bytes) -> None:
        if self.mode == "skip":
            self.unread += len(data)
            return
        self.held += data
        if self.mode == "lines" and b"\n" in data:
            *whole, rest = bytes(self.held).split(b"\n")
            self.held = bytearray(rest)
            for raw in whole:
                self._event(raw)
        if len(self.held) > LINE_MAX:                                # an image, a line without end: not counted
            self.unread = len(self.held)
            self.held.clear()
            self.mode = "skip"

    def _event(self, raw: bytes) -> None:
        raw = raw.strip()
        raw = raw[5:].strip() if raw.startswith(b"data:") else raw
        if not raw.startswith(b"{"):
            return
        try:
            event = _dict(json.loads(raw))
        except (ValueError, RecursionError):
            return
        r = self.row
        n, said = written(event), usage_of(event)
        if n:
            self.last = time.monotonic()
            self.first = self.first or self.last
            self.chunks += 1
            r["chars"] += n
        for k in ("in", "cached", "reasoning"):
            r[k] = max(r[k], said.get(k, 0))
        r["stop"] = stop_of(event) or r["stop"]
        if said.get("out"):                                          # partial until the model has stopped
            r["out"], r["exact"] = said["out"], bool(r["stop"])
        elif n and not r["exact"]:
            known = self.ratio.get(r["model"])
            r["out"] = max(self.chunks, round(r["chars"] / known) if known else 0)
        self.time()

    def time(self) -> None:
        r = self.row
        r["ms"] = round((time.monotonic() - self.t0) * 1000)
        if self.first:
            r["ttft_ms"], r["gen_ms"] = round((self.first - self.t0) * 1000), round((self.last - self.first) * 1000)

    def done(self) -> dict:
        r = self.row
        if self.held and self.mode in ("lines", "json"):
            self._event(bytes(self.held))
        if self.mode == "json":                                      # not a stream: no first word to time
            self.first = 0.0
            r.update(ttft_ms=None, gen_ms=0, exact=r["out"] > 0)
        self.time()
        r["end"] = time.time()
        if r["exact"] and r["out"] > 20 and r["chars"]:
            self.ratio[r["model"]] = r["chars"] / r["out"]
        return r


# ---- the figures kept ------------------------------------------------------------------------------------------------
class Book:
    """The calls of one session or chat, and its file."""

    def __init__(self, path: Path) -> None:
        self.path, self.dirty = path, False
        self.live: list[Call] = []
        try:
            old = _dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            old = {}
        self.calls = [c for c in _list(old.get("calls")) if isinstance(c, dict)][-CALLS_MAX:]
        self.total = {k: _num(_dict(old.get("total")).get(k)) for k in ("calls", *SUMS)}

    def end(self, call: Call) -> None:
        row = call.row
        self.live.remove(call)
        self.calls = [*self.calls, row][-CALLS_MAX:]
        self.total = {"calls": self.total["calls"] + 1, **{k: self.total[k] + (row[k] or 0) for k in SUMS}}
        self.dirty = True

    def write(self) -> None:
        for c in self.live:
            c.time()
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "at": time.time(), "live": [c.row for c in self.live], "calls": self.calls, "total": self.total}, f)
        os.replace(tmp, self.path)
        self.dirty = False


# ---- the relay -------------------------------------------------------------------------------------------------------
class Unchunk:
    """The content of a chunked body, from its bytes as they come. `over`: its last line was read."""

    def __init__(self) -> None:
        self.held, self.left, self.ending, self.over = b"", 0, False, False

    def feed(self, data: bytes) -> bytes:
        self.held += data
        out = []
        while not self.over:
            if self.left:
                part, self.held = self.held[:self.left], self.held[self.left:]
                self.left -= len(part)
                out.append(part)
                if self.left:
                    break
                continue
            line, found, rest = self.held.partition(b"\n")
            if not found:
                break
            self.held, line = rest, line.strip()
            if self.ending:                                          # the trailers, up to an empty line
                self.over = not line
            elif line:                                               # (empty: the end of the chunk before)
                self.left = int(line.split(b";")[0], 16)
                self.ending = not self.left
        return b"".join(out)


Headers = list[tuple[str, str]]


async def _head(reader: asyncio.StreamReader) -> tuple[str, Headers]:
    first, *lines = (await reader.readuntil(b"\r\n\r\n"))[:-4].decode("latin-1").split(CRLF)
    if any(c in x for x in (first, *lines) for c in "\r\n\0"):          # read as another request further on
        raise ValueError("a broken header")
    return first, [(k.strip(), v.strip()) for k, _, v in (x.partition(":") for x in lines)]


def _get(headers: Headers, name: str) -> str:
    return next((v for k, v in headers if k.lower() == name), "")


def _bytes(first: str, headers: Headers) -> bytes:
    return CRLF.join([first, *(f"{k}: {v}" for k, v in headers), "", ""]).encode("latin-1")


async def _body(reader: asyncio.StreamReader, headers: Headers) -> bytes:
    if "chunked" not in _get(headers, "transfer-encoding").lower():
        size = int(_get(headers, "content-length") or 0)
        if size > BODY_MAX:
            raise ValueError("too large")
        return await reader.readexactly(size)
    whole, out, size = Unchunk(), [], 0
    while not whole.over:
        data = await reader.read(65536)
        size += len(data)
        if not data or size > BODY_MAX:
            raise ConnectionError("the request was cut")
        out.append(whole.feed(data))
    return b"".join(out)


def _opens(v: object, key: str = "") -> bool:
    """A picture or a file given by its address: the model server would fetch it itself, from the owner's network. Whatever the
    case of its name (a server in Go reads them all) and what is around it calls itself; only the arguments of a tool are words."""
    if isinstance(v, str):
        return bool(v) and key.lower().endswith("url") and not v.lower().startswith("data:")
    if isinstance(v, list):
        return any(_opens(x, key) for x in v)
    return isinstance(v, dict) and any(_opens(x, k) for k, x in v.items() if not (k == "input" and v.get("type") == "tool_use"))


def _about(body: bytes) -> int:
    """The tokens of a request the server said nothing of: four bytes each, a picture for a thousand at most (where a server
    looks at one: in the arguments of a tool, the same characters are words). All of it: what the server had kept is not known."""
    def size(v: object, key: str = "", words: bool = False) -> int:
        if isinstance(v, str):
            n = len(v.encode("utf-8", "replace")) // 4 + 1
            return min(n, 1000) if key in PICTURES and not words else n
        if isinstance(v, list):
            return sum(size(x, key, words) for x in v)
        if not isinstance(v, dict):
            return 1
        return sum(size(k) + size(x, k, words or k == "tools" or v.get("type") == "tool_use") for k, x in v.items())
    try:
        return size(json.loads(body))
    except (ValueError, RecursionError):
        return len(body) // 4


async def _until_gone(reader: asyncio.StreamReader) -> None:
    while await reader.read(65536):
        pass


class Meter:
    def __init__(self, base: str, folder: Path, only: str = "", key: str = "", window: str = "") -> None:
        at, self.only, self.key, self.window = urlsplit(base), only, key, window
        self.host, self.port, self.prefix, self.folder = at.hostname or "127.0.0.1", at.port or 80, at.path.rstrip("/"), folder
        self.books: dict[str, Book] = {}
        self.ratio: dict[str, float] = {}
        self.open = 0

    def book(self, key: str) -> Book:
        if key not in self.books:
            if len(self.books) >= KEYS_MAX:
                self.books = {k: b for k, b in self.books.items() if b.live or b.dirty}
            self.books[key] = Book(self.folder / f"{key}.json")
        return self.books[key]

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.open += 1
        try:
            await self._relay(reader, writer)
        except (OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            pass                                                     # one side left: the other sees its connection close
        finally:
            self.open -= 1
            writer.close()

    async def _relay(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        first, headers = await _head(reader)
        method, target, _ = first.split(" ", 2)
        _, key, path = target.split("/", 2)
        if not KEY_RE.match(key) or urlsplit("//" + _get(headers, "host")).hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("not for this relay")                   # (another host's name: a web page that points it here)
        if "100-continue" in _get(headers, "expect").lower():
            writer.write(b"HTTP/1.1 100 Continue\r\n\r\n")
        body = await _body(reader, headers)
        route = f"{self.prefix}/{path}"
        where = urlsplit(route).path
        if self.only:
            if key == self.key and method == "GET" and where == f"{self.prefix}/v1/models":
                window = {"max_model_len": int(self.window)} if self.window else {}       # (providers.served_window)
                said = json.dumps({"object": "list", "data": [{"id": self.only, "object": "model", **window}]}).encode()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s"
                             % (len(said), said))
                return await writer.drain()
            body = self.asked(where, body) if key == self.key and method == "POST" else b""
            if not body:
                writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return await writer.drain()
            route = where
            headers = [("Content-Type", "application/json"), *((k, v) for k, v in headers if k.lower() in GATE_HEADERS)]
        if method != "POST" or not where.endswith(ROUTES):
            return await self._pass(reader, writer, method, route, headers, body, None)
        book, call = self.book(key), Call(where, body, self.ratio)
        book.live.append(call)
        if self.only:                                                # seen at once, and read as soon as the turn ends
            book.write()                                             # (kokpit_stats.spent)
        try:
            await self._pass(reader, writer, method, route, headers, body, call)
        finally:
            row = call.done()
            if self.only and row["status"] in (0, 200):              # cut, or a server that says nothing
                row["in"], row["out"] = row["in"] or _about(body), max(row["out"], call.unread // 4)
            book.end(call)
            if self.only:
                book.write()

    def asked(self, where: str, body: bytes) -> bytes:
        """The request as it goes on through a gate, b"" = refused. Its model is the gate's, whatever the request says and
        however it writes it (Ollama reads `Model` as `model`)."""
        at = where.removeprefix(self.prefix)
        try:
            d = json.loads(body)
            if at not in ASKED or not isinstance(d, dict) or d.get("model") != self.only:
                return b""
            tools = [t for k, v in d.items() if k.lower() == "tools" for t in _list(v) if isinstance(t, dict)]
            if any(k.lower() == "server_url" for t in tools for k in t) or any(_opens(v, k) for k, v in d.items() if k.lower() != "tools"):
                return b""
            d = {**{k: v for k, v in d.items() if k.lower() not in UNHEARD}, "model": self.only}
            if at.endswith("/completions") and d.get("stream"):      # else its tokens are not said
                d["stream_options"] = {**_dict(d.get("stream_options")), "include_usage": True}
            return json.dumps(d).encode()
        except (ValueError, RecursionError):
            return b""

    async def _pass(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, method: str, route: str, headers: Headers,
                    body: bytes, call: Call | None) -> None:
        try:
            up, to = await asyncio.open_connection(self.host, self.port, limit=HEAD_MAX)
        except OSError:                                              # as if the server had been asked: it does not answer
            if call:
                call.row["status"] = 502
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return await writer.drain()
        host = f"[{self.host}]" if ":" in self.host else self.host
        kept = [*((k, v) for k, v in headers if k.lower() not in HOP), ("Host", f"{host}:{self.port}"), ("Accept-Encoding", "identity"),
                ("Connection", "close"), *([("Content-Length", str(len(body)))] if body or method not in ("GET", "HEAD") else [])]
        to.write(_bytes(f"{method} {route} HTTP/1.1", kept) + body)
        copy, gone = asyncio.ensure_future(self._answer(up, writer, call)), asyncio.ensure_future(_until_gone(reader))
        try:
            await asyncio.wait({copy, gone}, return_when=asyncio.FIRST_COMPLETED)
            if copy.done():
                copy.result()
        finally:
            for task in (copy, gone):
                task.cancel()
            await asyncio.gather(copy, gone, return_exceptions=True)
            to.close()                                               # the model stops writing for nobody

    async def _answer(self, up: asyncio.StreamReader, writer: asyncio.StreamWriter, call: Call | None) -> None:
        first, headers = await _head(up)
        while first.split(" ")[1] == "100":
            first, headers = await _head(up)
        if call:
            call.answer(int(first.split(" ")[1]), _get(headers, "content-type").lower())
        writer.write(_bytes(first, [*((k, v) for k, v in headers if k.lower() not in ("connection", "keep-alive")), ("Connection", "close")]))
        whole = Unchunk() if "chunked" in _get(headers, "transfer-encoding").lower() else None
        size = _get(headers, "content-length")
        left = int(size) if size and not whole else None
        while left != 0 and not (whole and whole.over) and (data := await up.read(65536)):
            writer.write(data)
            await writer.drain()
            left = None if left is None else max(left - len(data), 0)
            plain = whole.feed(data) if whole else data
            if call:
                call.feed(plain)
        await writer.drain()

    async def keep(self, parent: int) -> None:
        """Writes the figures as they move; returns once nobody can use this program any more."""
        checked = time.monotonic()
        while True:
            await asyncio.sleep(WRITE_S)
            for b in [b for b in self.books.values() if b.live or b.dirty]:
                try:
                    b.write()
                except OSError:                                      # a full disk stops no answer
                    pass
            if time.monotonic() - checked > ORPHAN_S:
                checked = time.monotonic()
                if os.getppid() != parent and not self.open:
                    return


async def main(base: str, folder: str, only: str = "", key: str = "", window: str = "") -> None:
    parent = os.getppid()
    meter = Meter(base, Path(folder), only, key, window)
    server = await asyncio.start_server(meter.serve, "127.0.0.1", 0, limit=HEAD_MAX)
    door = tempfile.mkdtemp(prefix="mx-mtr-") if only else ""
    try:
        if door:
            await asyncio.start_unix_server(meter.serve, f"{door}/s", limit=HEAD_MAX)
        print(server.sockets[0].getsockname()[1], door and f"{door}/s", flush=True)
        async with server:
            await meter.keep(parent)
    finally:
        if door:
            shutil.rmtree(door, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:6]))
