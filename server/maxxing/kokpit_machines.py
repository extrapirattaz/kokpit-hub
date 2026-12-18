"""Kokpit: the machines that run AI, seen from this server, and the sync services it watches.

Nothing new is probed: the model servers come from local_models.discover() (this server's ports, the devices paired
with Harness Link, the servers added in Settings -> Local models), grouped here by machine. The owner names a
machine and gives it a role (`maxxing kokpit machine HOST --label NAME --role ROLE`); the sync services watched are
user systemd units (`kokpit_sync_services`, default kno-sync).
"""
from __future__ import annotations

import asyncio
import platform
import re
import shutil
import socket
import subprocess
from urllib.parse import urlsplit

from . import config
from . import local_models as lm

ROLES = ("server", "storage", "center", "datacenter", "vps", "phone", "other")
UNIT_RE = re.compile(r"^[A-Za-z0-9@_][A-Za-z0-9@._-]{0,79}\Z")    # never starts with "-": not an option
DEFAULT_SYNC = ("kno-sync",)
HERE = "here"


def _cfg() -> dict:
    return config.load_config()


def labels() -> dict:
    raw = _cfg().get("kokpit_machines") or {}
    return {str(k): v for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}


def set_label(key: str, label: str | None, role: str | None) -> dict:
    key = key.strip().lower()
    if not key or len(key) > 120:
        raise ValueError("bad_key")
    if role is not None and role not in ROLES:
        raise ValueError("bad_role")
    current = labels()
    entry = {**current.get(key, {})}
    if label is not None:
        entry["label"] = label.strip()[:40]
    if role is not None:
        entry["role"] = role
    config.update_config(kokpit_machines={**current, key: entry})
    return entry


def forget(key: str) -> None:
    """Drop the name and role given to a machine (a declared one leaves the list; the others keep their own name)."""
    current = labels()
    current.pop(key.strip().lower(), None)
    config.replace_config(kokpit_machines=current)        # update_config would merge the key back


def sync_units() -> list[str]:
    raw = _cfg().get("kokpit_sync_services")
    units = raw if isinstance(raw, list) else list(DEFAULT_SYNC)
    return [u for u in units if isinstance(u, str) and UNIT_RE.match(u)][:20]


def set_sync_units(units: list[str]) -> list[str]:
    bad = [u for u in units if not UNIT_RE.match(u)]
    if bad:
        raise ValueError("bad_unit")
    config.update_config(kokpit_sync_services=list(dict.fromkeys(units))[:20])
    return sync_units()


def _run(args: list[str]) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=4).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def gpus() -> list[dict]:
    if not shutil.which("nvidia-smi"):
        return []
    out = _run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                "--format=csv,noheader,nounits"])
    found = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 4 and all(p.replace(".", "").isdigit() for p in parts[1:]):
            found.append({"name": parts[0], "used_mb": int(float(parts[1])), "total_mb": int(float(parts[2])),
                          "busy": int(float(parts[3]))})
    return found


def sync_state() -> list[dict]:
    if platform.system() != "Linux" or not shutil.which("systemctl"):
        return []
    return [{"unit": u, "state": _run(["systemctl", "--user", "is-active", u]) or "unknown"} for u in sync_units()]


def _group(servers: list[dict], devices: list[dict]) -> dict[str, dict]:
    """Model servers -> machines: this server, one per paired device, one per host of an added server."""
    names = {d["id"]: d for d in devices}
    out: dict[str, dict] = {HERE: {"key": HERE, "kind": "server", "online": True, "servers": []}}
    for d in devices:
        out[d["id"]] = {"key": d["id"], "kind": "device", "name": d.get("name") or d["id"], "os": d.get("os_name"),
                        "online": bool(d.get("online")), "last_seen": d.get("last_seen"), "servers": []}
    for s in servers:
        if s.get("device") in names:
            key = s["device"]
        elif s.get("device"):
            continue                                 # a device not confirmed: not shown as this server's
        elif s.get("added"):
            key = (urlsplit(s.get("base") or "").hostname or s.get("base") or "?").lower()
            out.setdefault(key, {"key": key, "kind": "added", "name": key, "online": False, "servers": []})
            out[key]["online"] = out[key]["online"] or bool(s.get("ok"))
        else:
            key = HERE
        out[key]["servers"].append({"source": s.get("source"), "ok": bool(s.get("ok")), "count": s.get("count", 0)})
    return out


PROBE_PORTS = (22, 443, 80)          # a named machine with no model server is online when one of these answers
PROBE_TIMEOUT_S = 1.5
HOST_RE = re.compile(r"^[a-z0-9][a-z0-9-]*(\.[a-z0-9-]+)+$")    # an IP or a dotted name: not a device id


async def _reachable(host: str) -> bool:
    async def one(port: int) -> bool:
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), PROBE_TIMEOUT_S)
        except (OSError, asyncio.TimeoutError):
            return False
        writer.close()
        return True
    return any(await asyncio.gather(*(one(p) for p in PROBE_PORTS)))


async def _declared(machines: dict, named: dict) -> None:
    """The machines the owner named (`kokpit kokpit machine HOST`) that serve no model: the NAS, a VPS..."""
    hosts = [k for k in named if k not in machines and HOST_RE.match(k)]
    for host, up in zip(hosts, await asyncio.gather(*(_reachable(h) for h in hosts))):
        machines[host] = {"key": host, "kind": "declared", "name": host, "online": up, "servers": []}


def _devices() -> list[dict]:
    from .devices import store
    from .devices.hub import hub
    h = hub()
    return [{**store.public(d), "online": h.online(d["id"])} for d in store.devices() if d.get("confirmed")]


async def overview() -> dict:
    found = await lm.discover(fresh=True) if lm.enabled() else {"servers": []}
    devices = await asyncio.to_thread(_devices)
    machines = _group(found["servers"], devices)
    here = machines[HERE]
    here.update(name=socket.gethostname(), **lm.machine(), gpus=await asyncio.to_thread(gpus))
    named = labels()
    await _declared(machines, named)
    for m in machines.values():
        entry = named.get(m["key"].lower()) or named.get(str(m.get("name", "")).lower()) or {}
        m["label"] = entry.get("label") or m.get("name") or m["key"]
        m["role"] = entry.get("role") or ("server" if m["key"] == HERE else "other")
    return {"local_models": lm.enabled(), "machines": list(machines.values()),
            "sync": await asyncio.to_thread(sync_state)}
