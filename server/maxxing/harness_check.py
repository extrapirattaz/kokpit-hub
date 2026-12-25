"""Does an installed harness still do its work through Kokpit? One whole turn of the real program - its answer, a command
it runs, the end - on a model server made here for the check: no model, no key, no network, a few seconds.

    python -m maxxing.harness_check <engine>        exit 0, or 1 and why on stdout

A harness is never changed: Kokpit starts the official program with its public options and reads what it prints. A new
version may rename one of them: harness_update.py runs this after each change of version and goes back when it fails.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "kokpit-check"
RUNS, SAYS = "kokpit-ran-it", "KOKPIT-CHECK-DONE"
COMMAND = f"echo {RUNS}"
TURN_S = 45
TOOL_ARGS = ("command", "cmd")            # how a harness's shell tool calls what it runs
SHELL = re.compile(r"shell|bash|exec|terminal", re.I)     # (others take a command too: a monitor, a background task)
CALLS = 3                                 # then the model says it is done: a harness that lost the output ends too


# ---- the model server: an Ollama that asks for one command, then says it is done ----------------------------------
def _schema(tool: dict) -> dict:
    f = tool.get("function") if isinstance(tool.get("function"), dict) else tool
    return f.get("parameters") or f.get("input_schema") or {}


def _name(tool: dict) -> str:
    return str((tool.get("function") or tool).get("name") or "")


def call_for(tools: list[dict]) -> tuple[str, dict] | None:
    """(name, arguments) of the shell tool among a harness's: whatever its name, the one that takes a command."""
    for t in sorted(tools, key=lambda t: not SHELL.search(_name(t))):
        s = _schema(t)
        props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
        key = next((k for k in TOOL_ARGS if k in props), "")
        if not key:
            continue
        args: dict = {key: ["sh", "-c", COMMAND] if props[key].get("type") == "array" else COMMAND}
        for k in s.get("required") or []:
            p = props.get(k) or {}
            kind = p.get("type")
            args.setdefault(k, p["enum"][0] if p.get("enum") else False if kind == "boolean"
                            else 10000 if kind in ("number", "integer") else "check")
        return _name(t), args
    return None


class _Model(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a) -> None:
        pass

    def _json(self, d: dict) -> None:
        b = json.dumps(d).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _events(self, events: list[tuple[str, dict | str]]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for name, d in events:
            self.wfile.write(((f"event: {name}\n" if name else "") + "data: "
                              + (d if isinstance(d, str) else json.dumps(d)) + "\n\n").encode())
        self.close_connection = True

    def do_HEAD(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        if self.path.startswith("/v1/models"):
            return self._json({"object": "list", "data": [{"id": MODEL, "object": "model"}]})
        if self.path == "/api/version":
            return self._json({"version": "99.0.0"})
        return self._json({"models": [{"name": MODEL, "model": MODEL, "size": 1, "details": {"family": "check"}}]})

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.loads(raw or b"{}")
        if self.path == "/api/show":
            return self._json({"model_info": {"check.context_length": 131072}, "capabilities": ["completion", "tools"],
                               "parameters": "num_ctx 131072"})
        if "count_tokens" in self.path:
            return self._json({"input_tokens": 100})
        ran = RUNS in raw.decode("utf-8", "replace").replace(COMMAND, "")
        call = None if ran or self.server.calls >= CALLS else call_for(body.get("tools") or [])
        name, args = call or ("", {})
        said, cid = json.dumps(args), f"call_{uuid.uuid4().hex[:12]}"
        self.server.calls += bool(call)
        if self.path.startswith("/v1/messages"):
            return self._anthropic(body, call, cid, name, args, said)
        if self.path.startswith("/v1/responses"):
            return self._responses(call, cid, name, said)
        return self._chat(body, call, cid, name, said)

    def _anthropic(self, body, call, cid, name, args, said) -> None:
        msg = {"id": f"msg_{cid}", "type": "message", "role": "assistant", "model": body.get("model"), "content": [],
               "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 100, "output_tokens": 1}}
        why = "tool_use" if call else "end_turn"
        block = {"type": "tool_use", "id": f"toolu_{cid}", "name": name, "input": {}} if call else {"type": "text", "text": ""}
        if not body.get("stream"):
            return self._json({**msg, "stop_reason": why,
                               "content": [{**block, "input": args} if call else {"type": "text", "text": SAYS}]})
        delta = {"type": "input_json_delta", "partial_json": said} if call else {"type": "text_delta", "text": SAYS}
        return self._events([
            ("message_start", {"type": "message_start", "message": msg}),
            ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": block}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta", "delta": {"stop_reason": why, "stop_sequence": None},
                               "usage": {"output_tokens": 9}}),
            ("message_stop", {"type": "message_stop"})])

    def _responses(self, call, cid, name, said) -> None:
        item = ({"type": "function_call", "id": f"fc_{cid}", "call_id": cid, "name": name, "arguments": said, "status": "completed"}
                if call else {"type": "message", "id": f"m_{cid}", "role": "assistant", "status": "completed",
                              "content": [{"type": "output_text", "text": SAYS, "annotations": []}]})
        r = {"id": f"resp_{cid}", "object": "response", "status": "completed", "model": MODEL, "output": [item],
             "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 9,
                       "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 109}}
        return self._events([
            ("response.created", {"type": "response.created", "response": {**r, "status": "in_progress", "output": []}}),
            ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": item}),
            ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}),
            ("response.completed", {"type": "response.completed", "response": r})])

    def _chat(self, body, call, cid, name, said) -> None:
        why, usage = "tool_calls" if call else "stop", {"prompt_tokens": 100, "completion_tokens": 9, "total_tokens": 109}
        tool = {"id": cid, "type": "function", "function": {"name": name, "arguments": said}}
        msg = {"role": "assistant", "content": None, "tool_calls": [tool]} if call else {"role": "assistant", "content": SAYS}
        head = {"id": f"c_{cid}", "created": int(time.time()), "model": MODEL}
        if not body.get("stream"):
            return self._json({**head, "object": "chat.completion", "usage": usage,
                               "choices": [{"index": 0, "message": msg, "finish_reason": why}]})
        delta = {**msg, "tool_calls": [{**tool, "index": 0}]} if call else msg
        head["object"] = "chat.completion.chunk"
        return self._events([
            ("", {**head, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}),
            ("", {**head, "choices": [{"index": 0, "delta": {}, "finish_reason": why}]}),
            ("", {**head, "choices": [], "usage": usage}), ("", "[DONE]")])


# ---- the turn --------------------------------------------------------------------------------------------------------
def turn(eid: str, cwd: str) -> str:
    """"" when the harness did a whole turn, else what went wrong. In a process of its own (run()), on its own state."""
    from . import engines
    from .engines import contract as C
    drv = engines.driver(eid)
    spec = C.TurnSpec(session=str(uuid.uuid4()), thread=str(uuid.uuid4()), cwd=cwd, model=f"ollama/{MODEL}", mcp_strict=True)
    plan = drv.launch(spec)
    p = subprocess.Popen(plan.argv, cwd=plan.cwd, env=plan.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", start_new_session=True)
    timer = threading.Timer(TURN_S, p.kill)
    timer.start()
    err: list[str] = []
    threading.Thread(target=lambda: err.extend(p.stderr), daemon=True).start()
    stream, ran, said, end = drv.stream(), False, "", None
    try:
        p.stdin.write((plan.first or "") + drv.encode_message(f"Run this command, then say it is done: {COMMAND}"))
        p.stdin.flush()
        for line in p.stdout:
            for e in stream.feed(line.strip()) if line.strip() else ():
                if e["type"] == "tool_result":
                    ran = ran or RUNS in str(e.get("text"))
                elif e["type"] == "assistant":
                    said += str(e.get("text") or "")
                elif e["type"] == "result":
                    end = e
            if end:
                break
    except OSError:
        pass
    finally:
        timer.cancel()
        p.kill()
    tail = " ".join("".join(err).split())[-300:]
    if not end:
        return f"no end of turn{': ' + tail if tail else ''}"
    if not end.get("ok"):
        return ("; ".join(map(str, end.get("errors") or [])) or end.get("final_text") or tail or "the turn failed")[:400]
    return "" if ran and SAYS in said else "the command it was asked for did not run" if not ran else "its answer was not read"


def lend_tools(state: Path) -> None:
    """This server's own Node.js and uv, for a state made for a check or a new version."""
    from . import config
    if (config.STATE / "tools").is_dir():
        (state / "tools").symlink_to(config.STATE / "tools")


def run(eid: str, programs: Path | None = None) -> tuple[bool, str]:
    """(it works, why not) of the version installed now, or of the one in the folder `programs`. Its programs only: the
    user's settings, accounts and conversations are neither read nor changed."""
    from . import config
    from .sessions import spawn
    programs = programs or config.STATE / "engines" / eid
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Model)
    srv.calls = 0
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="kokpit-check-") as t:
            state = Path(t) / "state"
            (state / "engines" / eid).mkdir(parents=True)
            (Path(t) / "work").mkdir()
            (state / "config.json").write_text(json.dumps({"workspace": str(Path(t) / "work")}))
            lend_tools(state)
            for name in ("npm", "venv", "node"):
                if (programs / name).is_dir():
                    (state / "engines" / eid / name).symlink_to((programs / name).resolve())
            env = {**spawn.base_env(), "MAXXING_STATE": str(state), "CLAUDE_CONFIG_DIR": str(Path(t) / "claude"),
                   "MAXXING_OLLAMA_URL": f"http://127.0.0.1:{srv.server_port}", "NO_PROXY": "127.0.0.1"}
            r = subprocess.run([sys.executable, "-m", "maxxing.harness_check", eid, str(Path(t) / "work")], env=env,
                               capture_output=True, text=True, timeout=TURN_S + 60, check=False,
                               cwd=str(Path(__file__).resolve().parent.parent))
            return r.returncode == 0, (r.stdout.strip() or r.stderr.strip()[-400:]) if r.returncode else ""
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"{type(e).__name__}: {e}"[:400]
    finally:
        srv.shutdown()
        srv.server_close()


def main(argv: list[str]) -> int:
    if len(argv) == 2:                                    # started by run()
        why = turn(*argv)
    else:
        why = run(argv[0])[1] if argv else "usage: python -m maxxing.harness_check <engine>"
    if why:
        print(why)
    return 1 if why else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
