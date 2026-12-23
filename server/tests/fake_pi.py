#!/usr/bin/env python3
"""Fake `pi` for tests: `pi --mode json -p [--session ID]` with the message on stdin - shapes copied from a real run of
Pi 1.11.0. Sessions live in $PI_CODING_AGENT_DIR/sessions; an unknown --session is said on stderr, exit 1.
Prompt words: TOOL, SHELL: <command>, SLOW, FAIL, NOEND. A file `forget` in $FAKE_PI_DIR forgets every session."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

STORE = Path(os.environ.get("FAKE_PI_DIR") or f"/tmp/fake-pi-{os.getuid()}")
HOME = Path(os.environ.get("PI_CODING_AGENT_DIR") or STORE / "home")


def say(t: str, **kw) -> None:
    print(json.dumps({"type": t, **kw}), flush=True)


def step(*content: dict, stop: str = "stop", tokens: tuple = (262, 49, 5760), **kw) -> None:
    say("message_end", message={"role": "assistant", "content": list(content), "stopReason": stop, "usage": {
        "input": tokens[0], "output": tokens[1], "cacheRead": tokens[2], "cacheWrite": 0}, **kw})


def tool(name: str, args: dict, out: str) -> None:
    step({"type": "thinking", "thinking": "Thinking."}, {"type": "toolCall", "id": "c1", "name": name, "arguments": args},
         stop="toolUse", tokens=(2000, 50, 0))
    say("tool_execution_end", toolCallId="c1", toolName=name, result={"content": [{"type": "text", "text": out}]}, isError=False)


def main() -> int:
    a = sys.argv[1:]
    if "--version" in a:
        print("1.11.0")
        return 0
    prompt = sys.stdin.read()
    STORE.mkdir(parents=True, exist_ok=True)
    read = lambda n: (HOME / n).read_text() if (HOME / n).is_file() else ""  # noqa: E731
    with open(STORE / "calls.jsonl", "a") as f:
        f.write(json.dumps({"argv": a, "prompt": prompt, "cwd": os.getcwd(), "home": str(HOME),
                            "models": read("models.json"), "instructions": read("AGENTS.md")}) + "\n")
    sessions = HOME / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    sid = a[a.index("--session") + 1] if "--session" in a else str(uuid.uuid4())
    if "--session" in a and ((STORE / "forget").exists() or not (sessions / sid).exists()):
        sys.stderr.write(f"No session found matching '{sid}'\n")
        return 1
    (sessions / sid).write_text(prompt)

    def cut(_sig, _frm) -> None:
        say("agent_settled", aborted=True)
        sys.exit(130)
    signal.signal(signal.SIGINT, cut)
    say("session", version=3, id=sid, cwd=os.getcwd())
    if "FAIL" in prompt:
        step(stop="error", tokens=(0, 0, 0), errorMessage="401: Missing Authentication header")
        say("agent_settled", aborted=False)
        return 0
    if "TOOL" in prompt:
        Path("fake.txt").write_text("hi\n")
        tool("write", {"path": str(Path("fake.txt").resolve()), "content": "hi\n"}, "Wrote file")
    answer = "Fake pi answer to: " + prompt.strip()[:60]
    if "SHELL:" in prompt:
        cmd = prompt.split("SHELL:", 1)[1].strip()
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        out = f"{r.stdout}{r.stderr}exit={r.returncode}"
        tool("bash", {"command": cmd}, out)
        answer = "SHELL OUTPUT: " + out
    if "SLOW" in prompt:
        step({"type": "toolCall", "id": "c2", "name": "bash", "arguments": {"command": "sleep 60"}}, stop="toolUse",
             tokens=(100000, 5000, 0))
        time.sleep(30)
    step({"type": "text", "text": answer})
    if "NOEND" not in prompt:
        say("agent_settled", aborted=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
