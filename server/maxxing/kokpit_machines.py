"""Kokpit: the machines that run AI, seen from this server, and the sync services it watches.

Nothing new is probed: the model servers come from local_models.discover() (this server's ports, the devices paired
with Harness Link, the servers added in Settings -> Local models), grouped here by machine. The owner names a
machine and gives it a role (`maxxing kokpit machine HOST --label NAME --role ROLE`); the sync services watched are
user systemd units (`kokpit_sync_services`, default kno-sync).
"""
from __future__ import annotations

import asyncio
import os
import platform
import re
import shutil
import socket
import subprocess
from urllib.parse import urlsplit

from . import config
from . import local_models as lm
from . import register

ROLES = ("main", "server", "storage", "center", "datacenter", "vps", "phone", "other")
UNIT_RE = re.compile(r"^[A-Za-z0-9@_][A-Za-z0-9@._-]{0,79}\Z")    # never starts with "-": not an option
DEFAULT_SYNC = ("kno-sync",)
HERE = "here"


def _cfg() -> dict:
    return config.load_config()


def labels() -> dict:
    raw = _cfg().get("kokpit_machines") or {}
    return {str(k): v for k, v in raw.items() if isinstance(v, dict)} if isinstance(raw, dict) else {}


NOTE_MAX = 200                       # what the machine is for, in the owner's words


def set_label(key: str, label: str | None, role: str | None, note: str | None = None) -> dict:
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
    if note is not None:
        entry["note"] = " ".join(note.split())[:NOTE_MAX]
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
    out = _run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits"])
    found = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        said = [int(float(p)) if p.replace(".", "", 1).isdigit() else None for p in parts[1:]]      # ("[N/A]" on some cards)
        if len(said) >= 3 and None not in said[:3]:
            found.append({"name": parts[0], "used_mb": said[0], "total_mb": said[1], "busy": said[2],
                          **{k: v for k, v in zip(("celsius", "watts"), said[3:]) if v is not None}})
    return found


def _meminfo() -> dict[str, int]:
    out = {}
    with open("/proc/meminfo", encoding="ascii") as f:
        for line in f:
            k, _, v = line.partition(":")
            out[k] = int(v.split()[0]) * 1024
    return out


def stats(path: str = "/") -> dict:
    """This server's load now: processor (load average over its cores), memory, disk of `path`, time up. Linux
    only (/proc); elsewhere what the standard library gives."""
    out: dict = {}
    cpus = os.cpu_count() or 1
    try:
        out["cpu"] = min(100, round(os.getloadavg()[0] / cpus * 100))
    except (OSError, AttributeError):
        pass
    try:
        mem = _meminfo()
        out["ram_used_gb"] = round((mem["MemTotal"] - mem["MemAvailable"]) / 1e9, 1)
        out["ram_total_gb"] = round(mem["MemTotal"] / 1e9, 1)
    except (OSError, KeyError, ValueError):
        pass
    try:
        d = shutil.disk_usage(path)
        out["disk_used_gb"], out["disk_total_gb"] = round(d.used / 1e9), round(d.total / 1e9)
    except OSError:
        pass
    try:
        with open("/proc/uptime", encoding="ascii") as f:
            out["up_s"] = int(float(f.read().split()[0]))
    except (OSError, ValueError, IndexError):
        pass
    return out


def sync_state() -> list[dict]:
    if platform.system() != "Linux" or not shutil.which("systemctl"):
        return []
    return [{"unit": u, "state": _run(["systemctl", "--user", "is-active", u]) or "unknown"} for u in sync_units()
            if u not in DEFAULT_SYNC or _run(["systemctl", "--user", "cat", u])]        # ours only where it is installed


NAS_FILES = ("/etc/synoinfo.conf", "/etc/unraid-version", "/etc/openmediavault", "/etc/version.freenas", "/etc/truenas")


def advise(m: dict) -> dict:
    """The role advised for a machine, and why (a key of the page's texts): {role, why}."""
    os_name = str(m.get("os") or "").lower()
    vram = sum(g.get("total_mb") or 0 for g in m.get("gpus") or [])
    if any(x in os_name for x in ("android", "ios")):
        return {"role": "phone", "why": "phone"}
    if m.get("nas"):
        return {"role": "storage", "why": "nas"}
    if any(x in os_name for x in ("windows", "darwin", "macos")):
        return {"role": "main", "why": "desktop"}
    if vram >= 8000:
        return {"role": "server", "why": "gpu"}
    if m.get("servers"):
        return {"role": "server", "why": "models"}
    if m.get("virtual") and not m.get("home"):
        return {"role": "vps", "why": "virtual"}
    if (m.get("ram_gb") or 0) >= 24:
        return {"role": "server", "why": "ram"}
    return {"role": "center", "why": "small"}


LOOPBACK = ("127.0.0.1", "localhost", "::1")      # an address added by hand for an engine of this very server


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
        elif s.get("added") and (urlsplit(s.get("base") or "").hostname or "") not in LOOPBACK:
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
    from . import kokpit_lan as lan
    home = await asyncio.to_thread(lan.interfaces)
    here.update(name=socket.gethostname(), home=[str(i.ip) for i in home], virtual=await asyncio.to_thread(lan.virtual),
                nas=any(os.path.exists(p) for p in NAS_FILES), **{**lm.machine(), "os": register.os_name()}, gpus=await asyncio.to_thread(gpus),
                stats=await asyncio.to_thread(stats, str(config.files_root())))
    named = labels()
    await _declared(machines, named)
    for m in machines.values():
        entry = named.get(m["key"].lower()) or named.get(str(m.get("name", "")).lower()) or {}
        m["label"] = entry.get("label") or m.get("name") or m["key"]
        m["role"] = entry.get("role") or ("server" if m["key"] == HERE else "other")
        m["note"] = entry.get("note") or ""
        m["advice"] = advise({**m, "servers": [s for s in m["servers"] if s["count"]]})
        m["asked"] = not entry.get("role")            # the owner has not said what it is: the first start proposes
    return {"local_models": lm.enabled(), "machines": list(machines.values()), "labels": named,
            "sync": await asyncio.to_thread(sync_state)}
