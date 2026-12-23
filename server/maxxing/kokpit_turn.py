"""Kokpit: while its agent works, or waits for the next message, the process of a conversation is `kokpit-core`
(core/src/turn.rs, 2 MB) instead of this Python (40 MB).

sessions/runner.py prepares a turn and starts Claude Code, then `hand()` replaces the process by the Rust reader: the
same process id, unit, run lock and child. It writes the journal, and starts this Python again (`resume()`) with what it
read once the turn is over, or at once when something else than plain reading is to do (a signal, a question, the time
limit, a line it does not know): `Runner._read` then goes on as if it had read everything itself.

The state goes through a descriptor in memory, never a file: it holds the turn's environment. Without the program
(KOKPIT_CORE=0, another system), and with the other harnesses, the runner reads by itself."""
from __future__ import annotations

import base64
import dataclasses
import io
import json
import os
import pickle
import signal
import subprocess
import sys
import threading
import time
from typing import TYPE_CHECKING

from .sessions import store

if TYPE_CHECKING:
    from .sessions.runner import Attempt, Runner, _Proc

SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1, signal.SIGUSR2)
# what the runner knows of the turn in progress; its flags are all down when the process is handed over
KEPT = ("engine", "raw_log", "thread", "remote", "turn_id", "turn_at", "current", "interrupted", "injected_refs", "asks",
        "keep_proc", "proc_launch", "proc_core", "proc_plan", "warm_turn", "warm_proc", "warm_end", "proc_tokens", "_via",
        "rest", "run_fd")
PROC = ("turn_done", "owed", "own_at", "task_at", "tasks", "agents", "inits")
TURN = ("t0", "prev_total", "prev_est", "saw_init", "result", "usage", "final_text", "real_model", "context_tokens",
        "first_context", "turn_cost", "thread_total", "start_s", "first_s", "mcp_used", "connectors", "touched", "held",
        "warn_sent", "handover", "warm")
SETS = ("tasks", "agents", "mcp_used", "touched")


class Child:
    """The agent's process, started before this program was replaced: what the runner uses of a Popen."""

    def __init__(self, pid: int, returncode: int | None, stdin, stdout, stderr) -> None:
        self.pid, self.returncode, self.stdin, self.stdout, self.stderr = pid, returncode, stdin, stdout, stderr
        self._lock = threading.Lock()

    def poll(self) -> int | None:
        with self._lock:
            if self.returncode is None:
                try:
                    pid, status = os.waitpid(self.pid, os.WNOHANG)
                    if pid:
                        self.returncode = os.waitstatus_to_exitcode(status)
                except ChildProcessError:              # its end was read already
                    self.returncode = 0
            return self.returncode

    def wait(self, timeout: float | None = None) -> int:
        end = None if timeout is None else time.monotonic() + timeout
        while (rc := self.poll()) is None:
            if end is not None and time.monotonic() >= end:
                raise subprocess.TimeoutExpired("agent", timeout or 0)
            time.sleep(0.02)
        return rc


class _Rest(io.RawIOBase):
    """The agent's output: what the Rust reader had read and not used, then the pipe."""

    def __init__(self, first: bytes, fd: int) -> None:
        self.first, self.fd = first, fd

    def readable(self) -> bool:
        return True

    def fileno(self) -> int:
        return self.fd

    def readinto(self, into) -> int:
        data = self.first[:len(into)] or (os.read(self.fd, len(into)) if self.fd >= 0 else b"")
        self.first = self.first[len(data):]
        into[:len(data)] = data
        return len(data)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _program() -> str | None:
    from . import config
    asked = os.environ.get("KOKPIT_CORE", "")
    if asked == "0" or not sys.platform.startswith("linux"):
        return None
    p = asked or str(config.CODE / "core" / "bin" / f"kokpit-core-{os.uname().machine}")
    return p if os.access(p, os.X_OK) else None


def hand(r: "Runner", pr: "_Proc | None", a: "Attempt | None", hold: bool = False, timeout_s: object = None,
         wake_at: float | None = None) -> None:
    """Becomes the Rust reader. Returns only when it cannot: the runner reads by itself. `a` None: the agent is kept
    for the next message until `wake_at` (monotonic)."""
    from .sessions import runner
    program = _program()
    if program is None or pr is None or pr.started or not pr.stream or r.engine != "claude-code" \
            or (a is not None and r.rest is None):     # a second try inside a turn: rare, read here
        return
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)  # one that comes from now on is for the program that follows
    fds: list[int] = []
    try:
        out, err = (f.fileno() if f else -1 for f in (pr.p.stdout, pr.p.stderr))
        if r.stop_flag.is_set() or r.steer_pending or r.inject_pending or pr.stdin.closed or pr.p.returncode is not None \
                or min(out, err) < 0:                  # the agent is ending
            return
        warm, a = a is None, a or runner.Attempt()
        send = "".join(x[0] for x in list(pr.stdin.q.queue) if x)
        keep = {"runner": {k: getattr(r, k) for k in KEPT if hasattr(r, k)}, "attempt": dataclasses.asdict(a), "hold": hold,
                "timeout_s": timeout_s, "lock_fd": pr.lock_fd, "oom_before": pr.oom_before}
        state = {
            "keep": _b64(pickle.dumps(keep)), "warm": warm, "hold": hold, "csid": a.csid,
            "back": [sys.executable, *sys.orig_argv[1:len(sys.orig_argv) - len(sys.argv) + 1], r.sid],
            "meta": str(store.meta_path(r.sid)), "log": str(store.log_path(r.sid)),
            "raw_log": str(store.raw_log_path(r.sid)) if r.raw_log else None,
            "engine": r.engine, "own": r.thread == r.engine, "warm_turn": r.warm_turn, "wake_at": wake_at,
            "settle_s": runner.TASK_SETTLE_S, "grace_s": runner.STDOUT_GRACE_S, "stderr_most": runner.STDERR_TAIL,
            "min_free": runner.WARM_MIN_FREE,
            "proc": {"pid": pr.p.pid, "stdin": pr.p.stdin.fileno(), "stdout": out, "stderr": err,
                     "send": _b64(send.encode("utf-8", "surrogateescape")),
                     "rest": _b64(pr.rest), "err": "".join(pr.err_chunks), "rc": None, "seen": sorted(pr.parser.seen),
                     **{k: sorted(v) if k in SETS else v for k, v in ((k, getattr(pr, k)) for k in PROC)}},
            "turn": {k: sorted(v) if k in SETS else v for k, v in ((k, getattr(a, k)) for k in TURN)},
        }
        raw = json.dumps(state, ensure_ascii=False, allow_nan=False).encode("utf-8")
        mem = os.memfd_create("kokpit-turn", 0)
        fds = [mem]
        with os.fdopen(os.dup(mem), "wb") as f:
            f.write(raw)
        os.lseek(mem, 0, os.SEEK_SET)
        fds += [x for x in (state["proc"]["stdin"], out, err, pr.lock_fd, r.run_fd) if x is not None]
        for fd in fds:
            os.set_inheritable(fd, True)
        sys.stdout.flush()
        sys.stderr.flush()
        os.execv(program, [program, "runner", r.sid, str(mem)])
    except Exception as e:  # noqa: BLE001 - the turn goes on here, whatever kept the program from starting
        print(f"{program}: {type(e).__name__}: {e} - this turn is read by Python", file=sys.stderr, flush=True)
        for fd in fds[1:]:
            os.set_inheritable(fd, False)
        if fds:
            os.close(fds[0])
        pr.start()                                     # not tried again for this process
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)


def resume(r: "Runner", fd: int) -> dict:
    """The runner as it was, and what was read since: {why, warm, pr, a, hold, timeout_s, signals}. The signals are
    still blocked: `Runner.run` replays the ones received, then lets them in."""
    from .sessions import runner
    with os.fdopen(fd, "rb") as f:
        state = json.loads(f.read())
    keep = pickle.loads(base64.b64decode(state["keep"]))   # written by `hand` in this very process, never on a disk
    for k, v in keep["runner"].items():
        setattr(r, k, v)
    r.driver = runner.engines.driver(r.engine)
    p, t = state["proc"], state["turn"]
    for x in (p["stdin"], p["stdout"], p["stderr"], keep["lock_fd"], r.run_fd):
        if x is not None and x >= 0:
            os.set_inheritable(x, False)

    def text(fd: int | None, mode: str):
        return os.fdopen(fd, mode, encoding="utf-8", errors="surrogateescape" if mode == "w" else "replace") \
            if fd is not None and fd >= 0 else None
    if state["why"] == "exit" and p["stderr"] >= 0:    # read until its end already, or as long as it is worth
        os.close(p["stderr"])
        p["stderr"] = -1
    out = io.TextIOWrapper(io.BufferedReader(_Rest(base64.b64decode(p["rest"]), p["stdout"])), encoding="utf-8", errors="replace")
    child = Child(p["pid"], p["rc"], text(p["stdin"], "w"), out, text(p["stderr"], "r"))
    pr = runner._Proc.of(child, r.driver.stream(), lock_fd=keep["lock_fd"], oom_before=keep["oom_before"])
    pr.rest = base64.b64decode(p["rest"])
    pr.parser.seen = set(p["seen"])
    pr.err_chunks.append(p["err"])
    left = base64.b64decode(p["send"]).decode("utf-8", "surrogateescape")
    if left:
        pr.stdin.send(left)
    if child.stdin is None:
        pr.stdin.closed = True
    known = {f.name for f in dataclasses.fields(runner.Attempt)}    # (written by the version before an update, perhaps)
    a = runner.Attempt(**{k: v for k, v in keep["attempt"].items() if k in known})
    for obj, names, values in ((pr, PROC, p), (a, TURN, t)):
        for k in (k for k in names if k in values):
            setattr(obj, k, set(values[k]) if k in SETS else values[k])
    r.child, r.proc = child, pr
    for info in t.get("limits") or []:
        r.driver.record_limits(info)
    return {"why": state["why"], "warm": state["warm"], "pr": pr, "a": a, "hold": keep["hold"], "timeout_s": keep["timeout_s"],
            "signals": state["signals"]}
