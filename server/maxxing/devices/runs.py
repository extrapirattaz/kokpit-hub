"""A harness that runs on one of the owner's computers: the way there, and the harnesses installed there.

The way: pc_run.py (a turn's process on this server) connects to `<state>/devices/run.sock`, says which computer in one
JSON line (with the server's local token: a file no sandboxed turn can read) and gets a `run` stream of Harness Link
(link/run.go), its bytes carried as they are. The end of one side ends the other: a turn killed here kills the harness
there.

The harnesses: looked for and installed on the computer by its own terminal function, in a folder of their own
(%LOCALAPPDATA%\\HarnessLink\\harness), at the versions this server was tested with. What was found is kept in
`<state>/devices/harness/<device>.json`, read by the turns (another process, which cannot ask the computer).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from pathlib import Path

from .. import bus, config
from . import home, store
from .hub import DeviceError, Offline, hub
from .relay import Socks
from .render import token_ok

log = logging.getLogger("maxxing.devices")
HEAD_WAIT_S = 10
INSTALL_S = 15 * 60
LOOK_S = 60                                   # a harness installed another way is seen after this long
DEVICE_RE = re.compile(r"[A-Za-z0-9_-]{1,80}")

_server: asyncio.AbstractServer | None = None


def sock() -> Path:
    return home() / "run.sock"


async def startup() -> None:
    global _server
    sock().unlink(missing_ok=True)
    old = os.umask(0o177)
    try:
        _server = await asyncio.start_unix_server(_client, str(sock()))
    finally:
        os.umask(old)


async def shutdown() -> None:
    global _server
    if _server is not None:
        _server.close()
        _server = None
    sock().unlink(missing_ok=True)


async def _client(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    s = None
    try:
        head = json.loads(await asyncio.wait_for(r.readline(), HEAD_WAIT_S))
        if not token_ok(str(head.get("token") or "")):
            return
        if head.get("install"):                          # `maxxing engines install <id> --pc`
            w.write(json.dumps(await _install(str(head.get("device") or ""), str(head["install"]))).encode() + b"\n")
            await w.drain()
            return
        try:
            s = await hub().open_stream(str(head.get("device") or ""), "run")
            error = ""
        except Offline:
            error = "this computer is not connected (open Kokpit Hub on it)"
        except DeviceError as e:
            error = e.message
        except asyncio.TimeoutError:
            error = "this computer did not answer"
        w.write(json.dumps({"error": error}).encode() + b"\n")
        await w.drain()
        if s is not None:
            await asyncio.gather(Socks._up(r, s), Socks._down(s, w))
    except (ValueError, AttributeError, asyncio.TimeoutError, ConnectionError, OSError):
        pass
    finally:
        if s is not None:
            await s.close()
        with contextlib.suppress(Exception):
            w.close()


async def _install(device: str, engine: str) -> dict:
    try:
        return {"harnesses": await install(device, engine)}
    except Offline:
        return {"error": "this computer is not connected (open Kokpit Hub on it)"}
    except (DeviceError, ValueError) as e:
        return {"error": str(getattr(e, "message", "") or e)}
    except asyncio.TimeoutError:
        return {"error": "this computer did not answer in time"}


# ---- the harnesses of a computer ---------------------------------------------------------------------------------
# {engine: (npm package for this computer, version, its program in the package, started by Node.js)}
def packages(arch: str = "x64") -> dict[str, tuple[str, str, str, bool]]:
    from .. import harness_update
    from ..engines import codex, copilot, deepseek_harness, opencode, pi, qwen
    v = {m.ID: harness_update.wanted(m.ID, m.PIN) for m in (codex, copilot, deepseek_harness, opencode, pi, qwen)}
    rust = codex.RUST.get(("win32", arch), "x86_64-pc-windows-msvc")
    return {
        "codex": (f"@openai/codex-win32-{arch}@npm:@openai/codex@{v[codex.ID]}-win32-{arch}", v[codex.ID],
                  f"@openai/codex-win32-{arch}/vendor/{rust}/bin/codex.exe", False),
        "opencode": (f"{opencode.NPM_SCOPE}/cli-windows-{arch}@{v[opencode.ID]}", v[opencode.ID],
                     f"{opencode.NPM_SCOPE}/cli-windows-{arch}/bin/opencode.exe", False),
        **{m.ID: (f"{m.PACKAGE}@{v[m.ID]}", v[m.ID], m.PACKAGE, True) for m in (pi, qwen, copilot, deepseek_harness)},
    }


# PowerShell: the program of a package started by Node.js is the first `bin` of its package.json
_FIND = r"""
$ErrorActionPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8
$h=Join-Path $(if($env:HARNESS_LINK_WORK_DIR){$env:HARNESS_LINK_WORK_DIR}else{Join-Path $env:LOCALAPPDATA 'HarnessLink'}) 'harness'; $node=Join-Path $h 'node\node.exe'; $out=@{}
$own=(Get-Command node.exe -CommandType Application | Select-Object -First 1).Source
$asked=ConvertFrom-Json '%s'; foreach($p in $asked){   # (looped over directly, Windows' PowerShell 5.1 gives the whole list at once)
  $m=Join-Path $h ('npm\'+$p.id+'\node_modules'); $f=Join-Path $m $p.at
  if($p.node){   # Kokpit Hub's, else the one its person installed with npm
    foreach($r in @(@($node,$f),@($own,(Join-Path $env:APPDATA ('npm\node_modules\'+$p.at))))){
      if($out[$p.id] -or -not $r[0] -or -not (Test-Path $r[0])){ continue }
      $j=Get-Content -Raw -Encoding UTF8 (Join-Path $r[1] 'package.json') | ConvertFrom-Json
      if($j){ $b=$j.bin; if($b -isnot [string]){$b=@($b.PSObject.Properties)[0].Value}
        $out[$p.id]=@{argv=@($r[0],(Join-Path $r[1] $b)); version=$j.version} } }
  } elseif(Test-Path $f){
    $j=Get-Content -Raw -Encoding UTF8 (Join-Path $m ((($p.at -split '/')[0..1] -join '/')+'/package.json')) | ConvertFrom-Json
    $out[$p.id]=@{argv=@($f); version=($j.version -replace '-win32.*$','')} }
}
if(-not $out['codex']){   # the one its person installed with npm
  $f=Get-Item (Join-Path $env:APPDATA 'npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-*\vendor\*\bin\codex.exe') | Select-Object -First 1
  if($f){ $out['codex']=@{argv=@($f.FullName); version=((& $f.FullName --version) -split ' ')[-1]} }
}
$c=(Get-Command claude.exe -CommandType Application | Select-Object -First 1).Source
if($c){ $out['claude-code']=@{argv=@($c); version=((& $c --version) -split ' ')[0]} }
ConvertTo-Json -Compress -Depth 5 $out
"""

_NODE = r"""
$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
$h=Join-Path $(if($env:HARNESS_LINK_WORK_DIR){$env:HARNESS_LINK_WORK_DIR}else{Join-Path $env:LOCALAPPDATA 'HarnessLink'}) 'harness'; $node=Join-Path $h 'node\node.exe'
New-Item -ItemType Directory -Force $h | Out-Null
if(-not (Test-Path $node) -or (& $node --version) -ne 'v%(node)s'){
  $n='node-v%(node)s-win-%(arch)s'; $z=Join-Path $h ($n+'.zip'); $u='%(dist)s/v%(node)s/'
  $sum=((Invoke-WebRequest -UseBasicParsing ($u+'SHASUMS256.txt')).Content -split "`n" | Where-Object {$_ -like ('*  '+$n+'.zip')}) -split ' ' | Select-Object -First 1
  Invoke-WebRequest -UseBasicParsing ($u+$n+'.zip') -OutFile $z
  if(-not $sum -or (Get-FileHash $z -Algorithm SHA256).Hash -ne $sum){ Remove-Item $z; throw 'Node.js: the download does not match its published checksum' }
  Expand-Archive $z $h -Force; Remove-Item $z
  if(Test-Path (Join-Path $h 'node')){ Remove-Item -Recurse -Force (Join-Path $h 'node') }
  Rename-Item (Join-Path $h $n) 'node'
}
$env:PATH=(Join-Path $h 'node')+';'+$env:PATH
"""
_NPM = r"""
$ErrorActionPreference='Continue'
& $node (Join-Path $h 'node\node_modules\npm\bin\npm-cli.js') install --prefix (Join-Path $h 'npm\%(id)s') --no-save --ignore-scripts --no-audit --no-fund '%(pkg)s'
exit $LASTEXITCODE
"""
# Claude Code's own installer (claude.ai/install.ps1), as its documentation says
_CLAUDE = "$ProgressPreference='SilentlyContinue'; irm https://claude.ai/install.ps1 | iex"


def _file(device: str) -> Path:
    if not DEVICE_RE.fullmatch(device or ""):
        raise ValueError("bad device id")
    return home() / "harness" / f"{device}.json"


def known(device: str) -> dict:
    """{engine: {argv, version}} found on this computer the last time it was asked."""
    try:
        return dict(json.loads(_file(device).read_text())["harnesses"])
    except (OSError, ValueError, KeyError, TypeError):
        return {}


_looking: dict[str, asyncio.Task] = {}


def look_again(device: str) -> None:
    """Asks the computer again, aside, when the last answer is old: the page is told when something changed."""
    async def look() -> None:
        before = known(device)
        with contextlib.suppress(Offline, DeviceError, asyncio.TimeoutError):
            if await find(device) != before:
                bus.invalidate("devices")
    try:
        at = float(json.loads(_file(device).read_text())["at"])
    except (OSError, ValueError, KeyError, TypeError):
        at = 0.0
    if time.time() - at > LOOK_S and (device not in _looking or _looking[device].done()):
        _looking[device] = asyncio.create_task(look())


async def _exec(device: str, cmd: str, timeout: int) -> str:
    await hub().need(device, "terminal")
    r = await hub().request(device, {"t": "exec", "cmd": cmd, "timeout": timeout}, timeout + 15)
    if r.get("code"):
        raise DeviceError("failed", str(r.get("err") or r.get("out") or "the command failed").strip()[-600:])
    return str(r.get("out") or "")


async def find(device: str) -> dict:
    """Asks the computer which harnesses it has: {engine: {argv, version}}, kept for the turns."""
    dev = await asyncio.to_thread(store.get, device) or {}
    if dev.get("os") != "windows":
        raise DeviceError("unsupported", "harnesses run on Windows computers only")      # shortcut: a Mac when asked
    arch = "arm64" if dev.get("arch") == "arm64" else "x64"
    asked = [{"id": e, "at": at, "node": by_node} for e, (_, _, at, by_node) in packages(arch).items()]
    out = await _exec(device, _FIND % json.dumps(asked), 60)
    try:
        got = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise DeviceError("failed", "this computer's answer could not be read") from None
    got = {e: {"argv": [str(a) for a in v["argv"]], "version": str(v.get("version") or "")}
           for e, v in got.items() if isinstance(v, dict) and v.get("argv")}
    f = _file(device)
    f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    await asyncio.to_thread(config.write_json, f, {"at": time.time(), "harnesses": got}, mode=0o600)
    return got


async def install(device: str, engine: str) -> dict:
    """Installs one harness on the computer, then says what it has."""
    from ..engines import deepseek_harness
    dev = await asyncio.to_thread(store.get, device) or {}
    arch = "arm64" if dev.get("arch") == "arm64" else "x64"
    if engine == "claude-code":
        cmd = _CLAUDE
    elif engine in packages(arch):
        cmd = (_NODE % {"node": deepseek_harness.NODE_PIN, "arch": arch, "dist": deepseek_harness.NODE_DIST}
               + _NPM % {"id": engine, "pkg": packages(arch)[engine][0]})
    else:
        raise DeviceError("unsupported", "this harness does not run on a Windows computer")
    await _exec(device, cmd, INSTALL_S)
    got = await find(device)
    if engine not in got:
        raise DeviceError("failed", "installed, but its program was not found on this computer")
    return got
