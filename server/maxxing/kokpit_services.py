"""Kokpit: the programs and folders of this server the overview shows (features/kokpit/OverviewPage.tsx).

Only the entries below, found on this machine: a program is shown when its port answers or its user unit exists. Start
and restart go to user systemd units of this list, never to a name sent by the page.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config
from .logs import redact

# key: (name, port on 127.0.0.1, user unit or "" when the page only shows it)
SERVICES: dict[str, tuple[str, int, str]] = {
    "router": ("Delta - moteurs locaux", 9940, "kokpit-inference-router.service"),
    "ollama": ("Ollama", 11434, ""),
    "comfyui": ("ComfyUI", 8188, "hermes-comfyui.service"),
    "hermes": ("Hermès", 9119, "kokpit-hermes.service"),
    "n8n": ("n8n", 5678, ""),
    "cockpit": ("Cockpit", 9090, ""),
}
# key: (folder of the home, user unit that mounts it or "")
FOLDERS: dict[str, tuple[str, str]] = {
    "windows": ("Kokpit-Windows", "kokpit-windows.service"),
    "context": ("Kokpit-Contexte", "kokpit-context.service"),
    "brain": ("Kokpit-Brain", ""),
    "kno": ("KNO", ""),
    "pc": ("Kokpit-PC", ""),
}
ACTIONS = ("start", "restart")
LOG_LINES = 200
PORT_S, COMMAND_S = 0.6, 40


def _answers(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), PORT_S):
            return True
    except OSError:
        return False


def _command(*args: str, timeout: float = COMMAND_S) -> subprocess.CompletedProcess:
    return subprocess.run([*config.sd(args[0]), *args[1:]], capture_output=True, text=True, timeout=timeout)


def _states(units: list[str]) -> dict[str, str]:
    """Active state of the user units that exist."""
    if not config.user_mode() or not shutil.which("systemctl"):
        return {}
    try:
        out = _command("systemctl", "show", *units, "-p", "Id,LoadState,ActiveState", timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    for block in out.split("\n\n"):
        p = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if p.get("LoadState") == "loaded":
            found[p.get("Id", "")] = p.get("ActiveState", "unknown")
    return found


def _mounted() -> set[str]:
    """Read from /proc: a folder whose computer is gone would block the first look inside it."""
    try:
        lines = Path("/proc/self/mounts").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return set()
    return {line.split(" ")[1].replace("\\040", " ") for line in lines if " " in line}


def overview() -> dict:
    states = _states([u for _, _, u in SERVICES.values() if u])
    with ThreadPoolExecutor(len(SERVICES)) as pool:
        up = dict(zip(SERVICES, pool.map(lambda s: _answers(s[1]), SERVICES.values())))
    services = [{"key": k, "name": name, "port": port, "up": up[k], "state": states.get(unit, ""), "unit": unit in states}
                for k, (name, port, unit) in SERVICES.items() if up[k] or unit in states]
    home, mounted, root = Path.home(), _mounted(), config.files_root().resolve()
    folders = [{"key": k, "path": str(home / name), "mounted": (str(home / name) in mounted) if unit else None,
                "readable": home == root or root in home.parents}
               for k, (name, unit) in FOLDERS.items() if os.path.lexists(home / name)]
    return {"host": socket.gethostname(), "services": services, "folders": folders}


def _unit(key: str) -> str:
    unit = SERVICES.get(key, ("", 0, ""))[2]
    if not unit:
        raise KeyError(key)
    return unit


def act(key: str, action: str) -> None:
    unit = _unit(key)
    if action not in ACTIONS:
        raise ValueError("bad_action")
    r = _command("systemctl", action, unit)
    if r.returncode:
        raise RuntimeError(redact(r.stderr.strip())[-300:] or "failed")


def journal(key: str) -> str:
    r = _command("journalctl", "-u", _unit(key), "-n", str(LOG_LINES), "--no-pager", "-o", "short-iso", timeout=10)
    return redact(r.stdout)
