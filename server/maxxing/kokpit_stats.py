"""Kokpit, stats mode (Settings -> Features, `stats_mode`, off by default): what the model does, live, in figures.

While it is on, a conversation speaks to its local model through a small relay (meter.py) that times what passes: one per
turn process for a session, one in this server for the Chat of the owner. While it is off nothing is started and the
addresses are the model server's own. A relay that cannot start changes nothing either: the turn goes on without figures.
Not measured: a topic that runs on another server, the guests' chats, Hermes, Infinite mode."""
from __future__ import annotations

import os
import re
import select
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config

ENV = "KOKPIT_METER"            # "<provider>=<address of the relay for this session>", read by providers._local
LAST = "KOKPIT_METER_LAST"      # the same, kept from one turn to the next, and across kokpit-core (kokpit_turn.py)
DOOR = "KOKPIT_METER_DOOR"      # a member's sandbox: the unix socket of its relay, let in its walls (engines/sandbox.py)
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
START_S = 5.0
SHOWN = 50                      # the last calls the page is given
GPU_S, WINDOW_S = 2.0, 60.0
LIVE_S = 5                      # a relay writes as it goes: older, it went away in the middle of a call
_relays: dict[tuple[str, ...], tuple[int, str, subprocess.Popen]] = {}     # {(address of the model server, *gate): its relay}
_kept: dict[str, tuple[float, object]] = {}
_lock = threading.Lock()


def on() -> bool:
    return bool(config.load_config().get("stats_mode"))


def _file(key: str) -> Path:
    return config.STATE / "meter" / f"{key}.json"


def _answers(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
        return True
    except OSError:
        return False


def _relay(base: str, *gate: str) -> tuple[int, str]:
    """(port, unix socket) of the relay to `base`, started when there is none; port 0 when it cannot be. `gate`: the model and
    the session it is for, nothing else passes, and the context window of this model."""
    with _lock:
        port, door, p = _relays.get((base, *gate), (0, "", None))
        if p is not None and p.poll() is None:
            return port, door
        folder = config.state_dir("meter")
        os.chmod(folder, 0o700)
        try:
            p = subprocess.Popen([sys.executable, "-I", str(Path(__file__).with_name("meter.py")), base, str(folder), *gate],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return 0, ""
        with p.stdout:
            said = p.stdout.readline(4096) if select.select([p.stdout], [], [], START_S)[0] else b""
        at, _, door = said.decode("utf-8", "replace").strip().partition(" ")
        if not at.isdigit():
            p.kill()
            p.wait()
            return 0, ""
        _relays[(base, *gate)] = int(at), door, p
        return int(at), door


def through(base: str, key: str) -> str:
    """The address that reaches `base` through a relay noting its figures under `key`; `base` when it is not measured."""
    if not base.startswith("http://") or not KEY.fullmatch(key) or not on():
        return base
    port, _ = _relay(base)
    return f"http://127.0.0.1:{port}/{key}" if port else base


def direct() -> None:
    """The model server's own addresses again: what a turn prepares with, before `measure`."""
    os.environ.pop(ENV, None)
    os.environ.pop(DOOR, None)


def gate(sid: str, model: str) -> str:
    """For the process of a member's turn: its local model behind a relay of its own (meter.py, MODEL), measured whatever
    `stats_mode` says, since their tokens of the day are counted from it. RuntimeError when there is none: the turn does not run."""
    from . import providers
    pid, _, name = model.partition("/")
    os.environ.pop(DOOR, None)
    base = providers.get(pid)["anthropic"] if providers.is_local_provider(pid) else ""
    said = os.environ.pop(LAST, "")
    now, _, rest = said.partition(" ")
    door, _, kept = rest.partition(" ")
    port = now.removeprefix(f"{pid}=http://127.0.0.1:").removesuffix(f"/{sid}")
    if not (kept == f"{base} {name}" and port.isdigit() and _answers(int(port))):
        number, door = 0, ""
        if base.startswith("http://") and name:
            # asked now, before the gate, which gives no list of the owner's models (Ollama says it another way, through it)
            window = providers.served_window(pid, name) if pid != "ollama" else None
            number, door = _relay(base, name, sid, str(window or ""))
        if not number:
            raise RuntimeError("This model cannot be used in a sandbox")
        now = f"{pid}=http://127.0.0.1:{number}/{sid}"
    os.environ[ENV], os.environ[DOOR], os.environ[LAST] = now, door, f"{now} {door} {base} {name}"
    return now


def door() -> tuple[int, str]:
    """(port, unix socket) of the relay of this turn when it is a gate, else (0, "")."""
    path, port = os.environ.get(DOOR, ""), os.environ.get(ENV, "").rpartition("/")[0].rpartition(":")[2]
    return (int(port), path) if path and port.isdigit() else (0, "")


def asking(key: str) -> bool:
    """A model is writing for this session, as its relay said last."""
    return bool((config.read_json(_file(key), None) or {}).get("live"))


def spent(key: str) -> int:
    """The tokens a session asked its model for since it began, what the server had kept left out. Waits a little for a call
    that has just been cut."""
    end = time.monotonic() + 2
    while (kept := config.read_json(_file(key), None) or {}).get("live") and time.monotonic() < end:
        time.sleep(0.1)
    rows = [kept.get("total") or {}, *(kept.get("live") or [])]
    return sum(max(int(r.get("in") or 0) - int(r.get("cached") or 0), 0) + int(r.get("out") or 0) for r in rows)


def measure(sid: str, model: str, elsewhere: bool = False) -> str:
    """For the process of a turn: its harness, whichever it is, is given the relay's address from now on, or the model
    server's own. -> what changes when the harness has to be started again."""
    from . import providers
    pid, before = model.partition("/")[0], os.environ.pop(LAST, "")
    direct()
    if elsewhere or not providers.is_local_provider(pid) or not on():
        return ""
    head, _, port = before.partition(f"/{sid}")[0].rpartition(":")
    if head == f"{pid}=http://127.0.0.1" and port.isdigit() and _answers(int(port)):
        now = before
    else:
        base = providers.get(pid)["anthropic"]
        at = through(base, sid)
        now = f"{pid}={at}" if at != base else ""
    if now:
        os.environ[ENV] = os.environ[LAST] = now
    return now


def forget(key: str) -> None:
    if KEY.fullmatch(key):
        _file(key).unlink(missing_ok=True)


def _fresh(name: str, seconds: float, read):
    at, value = _kept.get(name, (0.0, None))
    if not at or time.monotonic() - at > seconds:
        value = read()
        if len(_kept) > 100:
            _kept.clear()
        _kept[name] = time.monotonic(), value
    return value


def view(key: str, model: str = "") -> dict:
    """What the page shows of one session or chat; `model` as the page names it, for its context window."""
    from . import kokpit_machines, kokpit_window
    if not on():
        return {"on": False}
    kept = config.read_json(_file(key), None) if KEY.fullmatch(key) else None
    kept = kept if isinstance(kept, dict) else {}
    live = kept.get("live") or []
    if live and time.time() - float(kept.get("at") or 0) > LIVE_S:
        live = []
    return {"on": True, "now": time.time(), "live": live, "calls": (kept.get("calls") or [])[-SHOWN:],
            "total": kept.get("total") or {},
            "window": _fresh(f"window {model}", WINDOW_S, lambda: kokpit_window.served(model)) if model else None,
            "gpus": _fresh("gpus", GPU_S, kokpit_machines.gpus)}
