"""A turn whose harness runs on one of the owner's computers: the official program there, in a folder there, on the
models of this server.

`Trip` prepares it from what the driver would have started here: the folder, the harness's own home and the skills
become marks the computer fills in (`{{kokpit:...}}`, link/run.go), the model server and the MCP servers of this server
become ports of 127.0.0.1 there, joined to them through the same connection. Neither the environment of this server
nor its vault goes; a remote MCP server is called from there, with the sign-in it was given here. `main()` is the turn's process here: its input, output, errors and signals
are the harness's own, so the drivers read it as if it ran here.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

HOME, CWD, SKILLS, LINK = "{{kokpit:home}}", "{{kokpit:cwd}}", "{{kokpit:skills}}", "{{kokpit:link}}"
PROGRAM = "{{kokpit:program}}"               # what a driver is given as its binary: replaced by the program found there
NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z")            # link/run.go plainName
SKILL_MAX = 60 * 1024 * 1024                 # kokpit_plugins.SKILL_BYTES_MAX: what an import can add
FILE_MAX = 20 * 1024 * 1024                  # one attached file
# variables of the computer that would change where a harness goes or what it reads: never passed on to it
UNSET = ["ANTHROPIC_", "CLAUDE_CODE_USE_", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR", "CLAUDECODE", "OPENAI_", "OPENROUTER_", "CODEX_",
         "OPENCODE", "XDG_", "PI_", "QWEN_", "COPILOT_", "GITHUB_COPILOT_", "DSH_", "MAXXING_"]
# of Claude Code's launch here, what goes there
CLAUDE_ENV = ("ANTHROPIC_", "CLAUDE_CODE_", "MCP_", "BASH_MAX_OUTPUT_LENGTH")
POWERSHELL = "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"      # on every Windows, whatever the PATH
LOST = "the connection with this computer was lost"
ARG_MAX = 6000                               # a Windows command line is 32 767 characters in all: longer goes as a file


class PcError(ValueError):
    pass


# ---- where a conversation runs -----------------------------------------------------------------------------------
def place(path: str) -> dict:
    """The folder of a project on a computer: {device, dir} ({} = none)."""
    from . import workspace
    parts = (path or "").split("/")
    if len(parts) < 2 or parts[0] != "projects":
        return {}
    try:
        pc = workspace._meta(parts[1]).get("pc")
    except (OSError, ValueError):
        return {}
    return {"device": str(pc["device"]), "dir": str(pc["dir"])} if isinstance(pc, dict) and pc.get("device") \
        and pc.get("dir") else {}


def target(meta: dict, engine: str) -> dict | None:
    """{device, name, dir, argv} of a conversation whose harness runs on a computer, None when it runs here. PcError
    says why it cannot: it never runs here instead."""
    if meta.get("on") != "pc":
        return None
    from . import engines
    from .devices import runs, store
    from .sessions import store as sessions
    pc = place(str(meta.get("path") or ""))
    dev = store.get(pc["device"]) if pc else None
    if not dev or not dev.get("confirmed"):
        raise PcError("this project has no folder on a computer yet: choose it on the project's page")
    found = runs.known(pc["device"]).get(engine)
    if not found:
        raise PcError(f"{engines.caps(engine)['label']} is not installed on {dev.get('name')}: Settings -> Engine")
    return {"device": pc["device"], "name": str(dev.get("name") or ""), "dir": pc["dir"], "argv": found["argv"],
            **({"log": str(sessions.log_path(str(meta["id"])))} if meta.get("id") else {})}


# ---- what goes there ---------------------------------------------------------------------------------------------
def _private(host: str) -> bool:
    import ipaddress
    try:
        a = ipaddress.ip_address(host)
    except ValueError:
        return host == "localhost" or "." not in host or host.endswith((".local", ".lan", ".home", ".internal"))
    return a.is_private or a.is_loopback


def digest(folder: Path) -> str:
    """Changes when a file of the skill does ("" = too large to go)."""
    h, size = hashlib.sha256(), 0
    for f in sorted(folder.rglob("*")):
        if f.is_file() and not f.is_symlink():
            st = f.stat()
            size += st.st_size
            h.update(f"{f.relative_to(folder)}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    return h.hexdigest() if size <= SKILL_MAX else ""


class Trip:
    """One run on a computer, built step by step, then written for main()."""

    def __init__(self, pc: dict, home: str, cwd: str) -> None:
        self.pc, self.home, self.cwd = pc, home, cwd
        self.targets: list[dict] = []
        self.files: dict[str, bytes] = {}
        self.skills: dict[str, dict] = {}
        self.maps: list[tuple[str, str]] = [(cwd, CWD)]

    def _port(self, target: dict) -> str:
        if target not in self.targets:
            self.targets.append(target)
        return "{{kokpit:port:%d}}" % self.targets.index(target)

    def url(self, url: str) -> str:
        """An address of this server or its network, as the harness there reaches it; any other one stays."""
        u = urlsplit(url)
        if u.scheme != "http" or not u.hostname or not _private(u.hostname):
            return url
        port = self._port({"tcp": [u.hostname, u.port or 80]})
        return url.replace(f"http://{u.netloc}", f"http://127.0.0.1:{port}", 1)

    def command(self, argv: list[str], env: dict | None) -> list[str]:
        """An MCP server started here, for a harness there."""
        return [LINK, "connect", self._port({"cmd": argv, "env": {k: str(v) for k, v in (env or {}).items()}})]

    def provider(self, model: str) -> None:
        """The model server: wherever its address is written, it becomes the port there."""
        from . import providers
        p = providers.get(model.partition("/")[0]) or {}
        for v in p.values():
            if isinstance(v, str) and v.startswith("http://") and self.url(v) != v:
                u = urlsplit(v)
                base = f"http://{u.netloc}"
                self.maps.append((base, self.url(base)))

    def with_skills(self, cwd: str) -> None:
        """The skills the harness is told about, readable there."""
        from .engines import skills
        for s in skills.found(cwd).values():
            d = Path(s["path"]).parent
            if NAME_RE.match(d.name) and (key := digest(d)):
                self.skills[d.name] = {"dir": str(d), "digest": key}
                if (str(d.parent), SKILLS) not in self.maps:
                    self.maps.append((str(d.parent), SKILLS))

    def text(self, s: str) -> str:
        for a, b in sorted(set(self.maps), key=lambda m: -len(m[0])):
            s = s.replace(a, b)
        return s

    def add(self, rel: str, data: str) -> str:
        """A file written in the harness's home there, its paths filled in."""
        self.files[rel] = self.text(data).encode()
        return f"{HOME}/{rel}"

    def write(self, argv: list[str], env: dict[str, str], screen: bool = False, own: bool = False) -> list[str]:
        """The command to start here (main()), its orders in a file only this user reads, removed once read. `screen`:
        the harness opens on a terminal, joined to the one main() is started on. `own`: it is not a harness but the
        person's own shell, their variables stay as they are."""
        from .devices import home as devices_home
        from .devices.render import local_token
        from .devices.runs import sock
        d = devices_home() / "runs"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        for old in d.glob("*.json"):                       # left by a process that never started
            with contextlib.suppress(OSError):
                if time.time() - old.stat().st_mtime > 3600:
                    old.unlink()
        i = argv.index(PROGRAM)
        spec = {"home": self.home, "files": {k: base64.b64encode(v).decode() for k, v in self.files.items()},
                "skills": {k: v["digest"] for k, v in self.skills.items()},
                "argv": [*self.pc["argv"], *(self.text(a) for a in argv[i + 1:])],
                "env": {**({} if own else {"NO_PROXY": "127.0.0.1,localhost"}), **{k: self.text(v) for k, v in env.items()}},
                "unset": [] if own else UNSET, "cwd": self.pc["dir"], "ports": len(self.targets), **({"pty": [100, 30]} if screen else {})}
        f = d / f"{os.getpid()}-{time.time_ns()}.json"
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump({"sock": str(sock()), "token": local_token(), "device": self.pc["device"], "name": self.pc["name"],
                       "log": self.pc.get("log") or "", "spec": spec, "targets": self.targets, "skills": {k: v["dir"] for k, v in self.skills.items()}}, fh)
        return [sys.executable, "-I", str(Path(__file__).resolve()), str(f)]


def servers(trip: Trip, found: dict) -> dict:
    """helper.servers_of's MCP servers as a harness there uses them: they keep running here."""
    out = {}
    for name, s in found.items():
        if s.get("type") == "remote":
            out[name] = {**s, "url": trip.url(str(s["url"]))}
        elif s.get("command"):
            out[name] = {"type": "local", "command": trip.command(list(s["command"]), s.get("environment"))}
    return out


def claude_mcp(trip: Trip, spec, rel: str) -> list[str]:
    """Claude Code's flag for the MCP servers of this server, which keep running here; `rel`: their file there."""
    from .engines import mcp_bridge
    own = {}
    for name, s in mcp_bridge.servers(spec, spec.cwd, "claude-code")[0].items():
        if s.get("url"):
            own[name] = {**s, "url": trip.url(str(s["url"]))}
        elif s.get("command"):
            cmd = trip.command([str(s["command"]), *map(str, s.get("args") or [])], s.get("env"))
            own[name] = {"command": cmd[0], "args": cmd[1:]}
    return ["--mcp-config", trip.add(rel, json.dumps({"mcpServers": own}))] if own else []


def claude(plan, spec):
    """Claude Code's launch (engines/claude_code.py), there: in a home of its own (never the person's ~/.claude, whose
    plugins and hooks change what it does and slow it down), with the skills and the MCP servers of this server."""
    from .engines import contract as C
    from .engines import helper
    trip = Trip(spec.pc, "claude", spec.cwd)
    trip.with_skills(spec.cwd)
    own_dir = f"runs/{helper.safe_name(spec.thread)}"
    env = {k: v for k, v in plan.env.items() if k.startswith(CLAUDE_ENV) and k != "CLAUDE_CODE_OAUTH_TOKEN"}
    for k, v in list(env.items()):
        env[k] = trip.url(v) if v.startswith("http://") else v
    env["CLAUDE_CONFIG_DIR"] = HOME
    argv = [PROGRAM]
    rest = plan.argv[plan.argv.index("-p"):]
    while rest:
        a = rest.pop(0)
        if a == "--mcp-config":
            rest.pop(0)
            continue
        if a == "--strict-mcp-config":
            continue
        if a == "--add-dir":
            rest.pop(0)                                    # a folder of this server
            continue
        if a in ("--append-system-prompt", "--settings") and rest and len(rest[0]) > ARG_MAX:
            text = rest.pop(0)
            argv += [a if a == "--settings" else "--append-system-prompt-file",
                     trip.add(own_dir + ("/settings.json" if a == "--settings" else "/system.md"), text)]
            continue
        argv.append(a)
    argv += claude_mcp(trip, spec, own_dir + "/mcp.json")
    argv += ["--strict-mcp-config"] if spec.mcp_strict else []
    return C.LaunchPlan(argv=trip.write(argv, env), env=plan.env, cwd=plan.cwd, first=plan.first)


def screen(meta: dict, engine: str, model: str, cwd: str, launcher: Path, extra: list[str]) -> list[str]:
    """The harness's own interface, there, on this conversation's model: the command of a terminal here (terminal.py).
    What it needs is what `kokpit launch` writes for the same harness here. Claude Code goes on from a copy of the
    conversation, with its skills and MCP servers; another harness opens on a new one, as it does here."""
    import tempfile

    from . import engines
    from .engines import contract as C
    pc = target(meta, engine)
    claude_code = engine == "claude-code"
    with tempfile.TemporaryDirectory(prefix="kokpit-screen-") as own:
        r = subprocess.run([str(launcher), "launch", engine, "--model", model, "--own", own, "--print", "--", *extra],
                           capture_output=True, text=True, timeout=60, check=False)
        if r.returncode:
            raise PcError((r.stderr or r.stdout).strip()[-300:] or "the launcher failed")
        run = json.loads(r.stdout)
        trip = Trip(pc, "claude" if claude_code else f"screen-{engine}", own)
        trip.maps = [(own, HOME), (run["server"], trip.url(run["server"]))]
        for f in Path(own).rglob("*"):
            if f.is_file():
                trip.add(f.relative_to(own).as_posix(), f.read_text(encoding="utf-8"))
    argv, env = [PROGRAM, *run["args"]], {**run["env"], "TERM": "xterm-256color", "COLORTERM": "truecolor"}
    if claude_code:
        env["CLAUDE_CONFIG_DIR"] = HOME
        trip.with_skills(cwd)
        argv += claude_mcp(trip, C.TurnSpec(session=str(meta.get("id") or ""), cwd=cwd), "screen/mcp.json")
        if engines.thread_engine(meta) == engine and meta.get("csid") and meta.get("turns"):
            argv += ["--resume", str(meta["csid"]), "--fork-session"]
    return trip.write(argv, env, screen=True)


def shell(device: str, folder: str) -> list[str]:
    """A PowerShell there, in `folder` ("" = the person's own): the command of a terminal here (terminal.py)."""
    from .devices import store
    dev = store.get(device)
    if not dev or not dev.get("confirmed") or dev.get("os") != "windows":
        raise PcError("this is not one of your Windows computers")
    trip = Trip({"device": device, "name": str(dev.get("name") or ""), "dir": folder or "C:/", "argv": [POWERSHELL]}, "shell", "")
    trip.maps = []
    return trip.write([PROGRAM, "-NoLogo", *([] if folder else ["-NoExit", "-Command", "Set-Location ~"])], {}, screen=True, own=True)


# ---- the turn's process ------------------------------------------------------------------------------------------
def _frame(kind: int, data: bytes = b"") -> bytes:
    return struct.pack(">BI", kind, len(data)) + data


ATTACHED = re.compile(rb'(?<=- )/(?:[^"\\\n]|\\u[0-9a-fA-F]{4}|\\\\)+')


def attachments(log: str) -> set[str]:
    """The files attached to this conversation's messages, from its log: the only ones a path in a message may name (a
    pasted text or an earlier answer can write any)."""
    out: set[str] = set()
    with contextlib.suppress(OSError), open(log, "rb") as f:
        for line in f:
            if b'"mx_user"' in line:
                with contextlib.suppress(ValueError, AttributeError, TypeError):
                    d = json.loads(line)
                    if d.get("type") == "mx_user":
                        out.update(map(str, d.get("attachments") or []))
    return out


def _size() -> bytes:
    """This terminal's columns and rows, as the computer takes them."""
    try:
        cols, rows = os.get_terminal_size(0)
    except OSError:
        cols = rows = 0
    return struct.pack(">HH", cols or 100, rows or 30)


class Bridge:
    """The computer's frames (link/run.go) on one side, this process's input and output on the other."""

    def __init__(self, job: dict) -> None:
        self.job, self.s = job, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.lock, self.sent = threading.Lock(), {}
        self.conns: dict[int, object] = {}
        self.code = 1
        self.on_screen = bool(job["spec"].get("pty"))

    def send(self, kind: int, data: bytes = b"") -> None:
        with self.lock:
            self.s.sendall(_frame(kind, data))

    def run(self) -> int:
        self.s.connect(self.job["sock"])
        self.s.sendall(json.dumps({"token": self.job["token"], "device": self.job["device"]}).encode() + b"\n")
        r = self.s.makefile("rb")
        error = json.loads(r.readline() or b'{"error": "the server did not answer"}')["error"]
        if error:
            sys.stderr.write(f"{self.job['name']}: {error}\n")
            return 1
        def later(kind: int, data: Callable[[], bytes]) -> None:
            threading.Thread(target=lambda: self._quietly(kind, data()), daemon=True).start()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: later(3, bytes))
        if self.on_screen:
            signal.signal(signal.SIGWINCH, lambda *_: later(8, _size))
        self.send(0, json.dumps(self.job["spec"]).encode())
        if self.on_screen:
            self.send(8, _size())
        threading.Thread(target=self.stdin, daemon=True).start()
        while head := r.read(5):
            if len(head) < 5:
                break
            kind, n = struct.unpack(">BI", head)
            data = r.read(n)
            if kind == 3:
                end = json.loads(data)
                if end.get("error"):
                    sys.stderr.write(f"{self.job['name']}: {end['error']}\n")
                return int(end.get("code") or 0) if not end.get("error") else 1
            self.on(kind, data)
        sys.stderr.write(f"{self.job['name']}: {LOST}\n")
        return 1

    def _quietly(self, kind: int, data: bytes = b"") -> None:
        with contextlib.suppress(OSError):
            self.send(kind, data)

    def on(self, kind: int, data: bytes) -> None:
        if kind in (1, 2):
            out = sys.stdout.buffer if kind == 1 else sys.stderr.buffer
            out.write(data)
            out.flush()
        elif kind == 4:
            for name in json.loads(data):
                self.send(5, json.dumps(self.skill(name)).encode())
            self.send(6)
        elif kind == 10:
            n, which = struct.unpack(">IH", data)
            self.conns[n] = c = Tcp(self, n, self.job["targets"][which])
            c.start()
        elif kind in (11, 12):
            n = struct.unpack(">I", data[:4])[0]
            c = self.conns.get(n)
            if c is not None:
                c.feed(data[4:] if kind == 11 else None)

    def skill(self, name: str) -> dict:
        d = Path(self.job["skills"][name])
        files = {f.relative_to(d).as_posix(): base64.b64encode(f.read_bytes()).decode()
                 for f in sorted(d.rglob("*")) if f.is_file() and not f.is_symlink()}
        return {"name": name, "digest": self.job["spec"]["skills"][name], "files": files}

    def stdin(self) -> None:
        """This process's input, line by line (a mark is never cut in two), the files attached to a message sent
        with it. On a terminal: each key as it comes."""
        with contextlib.suppress(OSError):
            while self.on_screen and (data := os.read(0, 65536)):
                self.send(1, data)
            for line in sys.stdin.buffer:
                self.send(1, ATTACHED.sub(self.attached, line))
            self.send(2)

    def attached(self, m: re.Match) -> bytes:
        try:
            p = Path(json.loads(b'"' + m.group(0) + b'"'))
            if p not in self.sent and str(p) not in attachments(self.job["log"]):
                return m.group(0)
            if not p.is_file() or p.stat().st_size > FILE_MAX:
                return m.group(0)
            if p not in self.sent:
                self.sent[p] = f"in/{len(self.sent)}-{re.sub(r'[^A-Za-z0-9._-]+', '-', p.name)[-80:]}"
                self.send(7, json.dumps({self.sent[p]: base64.b64encode(p.read_bytes()).decode()}).encode())
            return f"{HOME}/{self.sent[p]}".encode()
        except (OSError, ValueError):
            return m.group(0)


class Tcp:
    """One connection of the harness there to something here: the model server, or an MCP server started for it."""

    def __init__(self, bridge: Bridge, n: int, target: dict) -> None:
        self.b, self.n, self.target, self.id = bridge, n, target, struct.pack(">I", n)
        import queue
        self.q: queue.Queue[bytes | None] = queue.Queue()
        self.end = lambda: None

    def feed(self, data: bytes | None) -> None:
        self.q.put(data)

    def start(self) -> None:
        threading.Thread(target=self.work, daemon=True).start()

    def work(self) -> None:
        try:
            if "cmd" in self.target:
                p = subprocess.Popen(self.target["cmd"], env={**os.environ, **self.target["env"]},
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                read, write, self.end = p.stdout.read1, p.stdin, p.terminate
            else:
                c = socket.create_connection(tuple(self.target["tcp"]), 20)
                c.settimeout(None)
                c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                read, write = c.recv, c.makefile("wb")
                self.end = lambda: c.shutdown(socket.SHUT_RDWR)
        except OSError:
            self.b._quietly(12, self.id)
            return
        threading.Thread(target=self.up, args=(write,), daemon=True).start()
        with contextlib.suppress(OSError):
            while data := read(32768):
                self.b.send(11, self.id + data)
        self.b._quietly(12, self.id)
        self.b.conns.pop(self.n, None)
        self.q.put(None)

    def up(self, write) -> None:
        with contextlib.suppress(OSError, ValueError):
            while (data := self.q.get()) is not None:
                write.write(data)
                write.flush()
        with contextlib.suppress(OSError):
            write.close()
        with contextlib.suppress(OSError):
            self.end()


def main(argv: list[str]) -> int:
    f = Path(argv[0])
    job = json.loads(f.read_text())
    f.unlink()
    if job["spec"].get("pty") and os.isatty(0):
        import tty
        tty.setraw(0)                                      # the keys go there as they are, Ctrl+C included
    try:
        return Bridge(job).run()
    except OSError:
        sys.stderr.write(f"{job['name']}: {LOST}\n")
        return 1


if __name__ == "__main__":
    code = main(sys.argv[1:])
    sys.stdout.flush()
    os._exit(code)                                         # the threads that still read their input
