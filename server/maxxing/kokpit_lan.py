"""Kokpit: the home network of this server. Its address there, the machines that answer on it, and the little answer that
lets the Windows app find the Hub without typing an address.

Only private addresses are ever looked at or answered, and only when the owner asks (`scan`) or chose the network access
(install.sh ACCESS=lan: `bind` is then this machine's private address).
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import shutil
import socket
import subprocess

from . import config

log = logging.getLogger("maxxing.kokpit_lan")

ASK = b"KOKPIT?1"                    # what the app broadcasts (apps/windows/src/find.rs, MainActivity.hubs)
VIRTUAL = ("docker", "br-", "veth", "virbr", "tailscale", "wg", "tun", "zt", "cni", "flannel", "podman", "vmnet", "vbox")
# what a machine answers on tells what it is; nothing is sent, the connection is closed at once
PORTS = {22: "ssh", 80: "web", 135: "windows", 443: "web", 445: "share", 1234: "ai", 2049: "nfs", 3389: "windows",
         5000: "nas", 5001: "nas", 8080: "web", 9100: "printer", 11434: "ai"}
SCAN_MOST, AT_ONCE, WAIT_S = 1024, 200, 0.6


def interfaces() -> list[ipaddress.IPv4Interface]:
    """This machine's private IPv4 addresses on real networks, with their masks."""
    out = []
    try:
        raw = subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True, timeout=4).stdout
        links = json.loads(raw or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        links = []
    for link in links if isinstance(links, list) else []:
        if str(link.get("ifname") or "").startswith(VIRTUAL):
            continue
        for a in link.get("addr_info") or []:
            try:
                i = ipaddress.IPv4Interface(f"{a['local']}/{a['prefixlen']}")
            except (KeyError, ValueError):
                continue
            if home(str(i.ip)):
                out.append(i)
    return out


def home(ip: str) -> bool:
    """An address of a private network (not this machine's own loopback)."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and a.is_private and not (a.is_loopback or a.is_link_local or a.is_unspecified)


def follow(cfg: dict) -> str:
    """The address to listen on: `bind`, or this machine's address of today when the router gave it another one."""
    bind = str(cfg.get("bind") or "127.0.0.1")
    mine = [str(i.ip) for i in interfaces()]
    if not home(bind) or not mine or bind in mine:
        return bind
    port = cfg.get("port") or 8787
    moved = {"bind": mine[0]}
    if cfg.get("public_url") == f"http://{bind}:{port}":
        moved["public_url"] = f"http://{mine[0]}:{port}"
    config.update_config(**moved)
    return mine[0]


def kind(ports: set[int]) -> str:
    """The role (kokpit_machines.ROLES) a machine's open ports suggest; "" = nothing worth listing."""
    has = {PORTS[p] for p in ports if p in PORTS}
    if "printer" in has or not has:
        return ""
    if "ai" in has:
        return "server"
    if "nfs" in has or ("nas" in has and has & {"share", "ssh", "web"}) or ({"share", "web"} <= has and "windows" not in has):
        return "storage"
    if "windows" in has:
        return "main"
    return "other" if "ssh" in has else ""


async def _open(host: str, port: int, gate: asyncio.Semaphore) -> int | None:
    async with gate:
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(host, port), WAIT_S)
        except (OSError, asyncio.TimeoutError):
            return None
        w.close()
        return port


def _name(host: str) -> str:
    try:
        return socket.gethostbyaddr(host)[0].split(".")[0]
    except OSError:
        return ""


async def scan() -> list[dict]:
    """The machines of the home network that answer: [{host, name, role}]."""
    mine = await asyncio.to_thread(interfaces)
    own = {str(i.ip) for i in mine}
    near = [i.network if i.network.num_addresses <= SCAN_MOST else ipaddress.IPv4Interface(f"{i.ip}/24").network for i in mine]
    hosts = list(dict.fromkeys(str(h) for n in near for h in n.hosts() if str(h) not in own))[:SCAN_MOST]
    gate = asyncio.Semaphore(AT_ONCE)

    async def one(host: str) -> dict | None:
        ports = {p for p in await asyncio.gather(*(_open(host, p, gate) for p in PORTS)) if p}
        role = kind(ports)
        return {"host": host, "role": role} if role else None
    found = [m for m in await asyncio.gather(*(one(h) for h in hosts)) if m]
    names = await asyncio.gather(*(asyncio.to_thread(_name, m["host"]) for m in found))
    return [{**m, "name": n or m["host"]} for m, n in zip(found, names)]


class _Answer(asyncio.DatagramProtocol):
    def __init__(self, url: str):
        self.reply = json.dumps({"kokpit": 1, "name": socket.gethostname(), "url": url}).encode()

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        if data == ASK and home(addr[0]):
            self.transport.sendto(self.reply, addr)


async def answer() -> asyncio.DatagramTransport | None:
    """Answer the app looking for this Hub (UDP, the Hub's port), in network access only. None: not opened."""
    cfg = await asyncio.to_thread(config.load_config)
    bind, port = str(cfg.get("bind") or ""), config.local_port()
    if not home(bind):
        return None
    url = str(cfg.get("public_url") or f"http://{bind}:{port}")
    try:
        t, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: _Answer(url), local_addr=("0.0.0.0", port), allow_broadcast=True)
    except OSError as e:
        log.warning("the app cannot find this Hub by itself: UDP %s: %s", port, e)
        return None
    return t


def virtual() -> str:
    """The hypervisor this machine runs in ("" = a real one)."""
    if not shutil.which("systemd-detect-virt"):
        return ""
    try:
        v = subprocess.run(["systemd-detect-virt"], capture_output=True, text=True, timeout=4).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    return "" if v == "none" else v
