"""New versions of the harnesses, never at the price of one that works. See docs/dev/INTERNALS.md#maxxingharness_update.

A harness is the official program, started with its public options and never changed. What a new version may break is how
Kokpit starts and reads it, so a version is judged by one whole turn of the real program (harness_check.py):

- `update`: the new version is installed beside the one in use (<state>/engines/<id>/builds/<version>), does its turn
  there, and only then takes its place (two renames). It fails: the one in use was never touched, and that version is not
  tried again.
- `tick`, every POLL_S: a version that changed without us (Claude Code updates itself, someone ran npm) does its turn too,
  and the owner is told when it fails. With `harness_auto_update` (on by default) a version first seen MIN_AGE_S ago - a
  bad release is usually withdrawn before - is installed while nothing runs.

Claude Code is installed for the whole machine: claude_update.py moves it, with the same turn as its judge.

State: <state>/harness-updates.json = {<id>: {checked_at, latest, seen_at, tested: {version, ok, error, at},
refused: {version, error, at} | null, last: {from, to, at} | null}}. Tests replace `latest_version`, `install_beside`, `works`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import config, engines, feed, harness_check

log = logging.getLogger("maxxing.harness_update")

POLL_S = 600
FIRST_DELAY_S = 120
CHECK_EVERY_S = 6 * 3600
MIN_AGE_S = 3 * 86400
INSTALL_S = 1200
NPM = "https://registry.npmjs.org"
PARTS = ("npm", "venv", "node")          # what an engine's `install` writes in its home
UPDATED = ("codex", "opencode", "copilot", "pi", "qwen", "deepseek-harness", "vibe")
CHECKED = ("claude-code", *UPDATED)
_VERSION = re.compile(r"(\d{1,6})\.(\d{1,6})\.(\d{1,9})(?:-rc\.(\d{1,6}))?")
_lock = threading.Lock()
_task: asyncio.Task | None = None


class UpdateError(Exception):
    pass


def state_file() -> Path:
    return config.STATE / "harness-updates.json"


def load() -> dict:
    d = config.read_json(state_file(), {})
    return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}


def _save(eid: str, **changes) -> dict:
    d = load()
    d[eid] = {**d.get(eid, {}), **changes}
    config.write_json(state_file(), d, mode=0o600)
    return d[eid]


def enabled(cfg: dict | None = None) -> bool:
    return bool((cfg or config.load_config()).get("harness_auto_update", True))


def order(version: str | None) -> tuple | None:
    """What tells an older version from a newer one; None for anything else than x.y.z or x.y.z-rc.n."""
    m = _VERSION.fullmatch(version or "")
    return (*map(int, m.group(1, 2, 3)), int(m.group(4)) if m.group(4) else 10**9) if m else None


def newer(a: str | None, b: str | None) -> bool:
    x, y = order(a), order(b)
    return bool(x and y and x > y)


# ---- probes (replaced in tests) ---------------------------------------------------------------------------------
def installed_version(eid: str) -> str | None:
    if eid == engines.DEFAULT:
        from . import claude_update
        return claude_update.installed_version()
    return engines.module(eid).version()


def latest_version(eid: str) -> str | None:
    """The version its publisher gives to everybody (npm `latest`, PyPI)."""
    mod = engines.module(eid)
    if eid == "vibe":
        url, read = f"https://pypi.org/pypi/{mod.PACKAGE}/json", lambda d: d["info"]["version"]
    else:
        name = {"codex": "@openai/codex", "opencode": f"{getattr(mod, 'NPM_SCOPE', '')}/cli"}.get(eid) or mod.PACKAGE
        url, read = f"{NPM}/-/package/{name.replace('/', '%2f')}/dist-tags", lambda d: d["latest"]
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            v = str(read(json.loads(r.read())))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return v if order(v) else None


def works(eid: str, programs: Path | None = None) -> str:
    """"" when a whole turn of the real program succeeds, else why not."""
    ok, why = harness_check.run(eid, programs)
    return "" if ok else why or "the check failed"


def builds(eid: str) -> Path:
    return config.STATE / "engines" / eid / "builds"


def install_beside(eid: str, version: str) -> Path:
    """The engine's own `install`, in a state of its own: the folder that holds what it wrote."""
    at = builds(eid) / version
    shutil.rmtree(at, ignore_errors=True)
    at.mkdir(parents=True)
    harness_check.lend_tools(at)
    r = subprocess.run([sys.executable, "-c", "import sys; from maxxing import engines; "
                        "ok, said = engines.module(sys.argv[1]).install(sys.argv[2]); print(said); sys.exit(not ok)", eid, version],
                       env={**os.environ, "MAXXING_STATE": str(at)}, capture_output=True, text=True, timeout=INSTALL_S,
                       check=False, cwd=str(Path(__file__).resolve().parent.parent))
    if r.returncode:
        raise UpdateError((r.stdout.strip() or r.stderr.strip() or "the installation failed")[-400:])
    return at / "engines" / eid


def running(eid: str) -> bool:
    """A conversation is working with this harness now."""
    from .sessions import store
    cfg = config.load_config()
    return any((m := store.read_cached(s)) and m.get("state") == "running" and engines.of_session(m, cfg) == eid
               for s in store.list_ids())


def _busy(eid: str) -> bool:
    from . import claude_update
    return running(eid) or bool(claude_update.busy_reason())


# ---- one harness ------------------------------------------------------------------------------------------------
def tested(eid: str) -> str:
    """The version this server saw do a whole turn, "" when none is known: what its computers install too."""
    t = load().get(eid, {}).get("tested") or {}
    return str(t.get("version") or "") if t.get("ok") else ""


def wanted(eid: str, pin: str) -> str:
    """The version to install: the one Kokpit was released with, or a newer one that did its turn here."""
    v = tested(eid)
    return v if newer(v, pin) else pin


def check(eid: str) -> dict:
    """The turn of the version installed now, kept."""
    v = installed_version(eid)
    why = works(eid) if v else "not installed"
    return _save(eid, tested={"version": v, "ok": not why, "error": why, "at": time.time()})["tested"]


def _use(eid: str, new: Path) -> None:
    """What was built beside takes the place of what is in use."""
    home, old = config.STATE / "engines" / eid, builds(eid) / "before"
    shutil.rmtree(old, ignore_errors=True)
    for name in PARTS:
        if not (new / name).is_dir():
            continue
        here, link = home / name, home / f"{name}.new"
        link.unlink(missing_ok=True)
        link.symlink_to(new / name)               # (a virtualenv names its own path: it stays where it was built)
        if here.is_dir() and not here.is_symlink():
            old.mkdir(parents=True, exist_ok=True)
            os.replace(here, old / name)
        os.replace(link, here)
    keep = {new.parent.parent}
    for d in builds(eid).iterdir():
        if d not in keep:
            shutil.rmtree(d, ignore_errors=True)


def update(eid: str, version: str) -> str:
    """Install `version` beside, have it do its turn, then use it: "" or why the one in use stays."""
    if eid not in UPDATED or not order(version):
        raise UpdateError("nothing to update")
    if not _lock.acquire(blocking=False):
        raise UpdateError("another harness is being updated")
    try:
        before = installed_version(eid)
        if before and not newer(version, before):        # it would be built over the one in use
            return ""
        try:
            new = install_beside(eid, version)
            why = works(eid, new)
        except (UpdateError, OSError, subprocess.SubprocessError) as e:
            why = str(e) or type(e).__name__
        if not why and running(eid):
            raise UpdateError("a conversation is using it: try again once it is done")
        now = time.time()
        if why:
            shutil.rmtree(builds(eid) / version, ignore_errors=True)
            _save(eid, refused={"version": version, "error": why[:400], "at": now})
            return why
        _use(eid, new)
        _save(eid, refused=None, last={"from": before, "to": version, "at": now},
              tested={"version": installed_version(eid) or version, "ok": True, "error": "", "at": now})
        return ""
    finally:
        _lock.release()


def public(eid: str, installed: str | None, pinned: str | None) -> dict:
    """What Settings -> Engine shows of it: `tested` says something of the version installed only, `available`: a newer
    one to move to, `install`: Kokpit's own version is the one to take (none here, an older one, or one that fails)."""
    d = load().get(eid, {})
    t, no = d.get("tested") or {}, d.get("refused") or {}
    t = t if installed and t.get("version") == installed else {}
    latest = d.get("latest")
    return {"tested": t or None, "refused": no or None, "last": d.get("last"), "auto": enabled(),
            "available": latest if eid in UPDATED and newer(latest, installed) and no.get("version") != latest else None,
            "install": not installed or bool(pinned and (newer(pinned, installed) or (t and not t["ok"] and installed != pinned)))}


# ---- the pass ---------------------------------------------------------------------------------------------------
def _look(eid: str, now: float) -> dict:
    """The publisher's version, asked every CHECK_EVERY_S; `seen_at`: when this one was first seen."""
    d = load().get(eid, {})
    if now - float(d.get("checked_at") or 0) < CHECK_EVERY_S:
        return d
    v = latest_version(eid)
    return _save(eid, checked_at=now, **({"latest": v, "seen_at": now} if v and v != d.get("latest") else {}))


def tick(now: float | None = None) -> dict:
    """One pass: {harness: checked | broken | updated | refused}."""
    now, out = time.time() if now is None else now, {}
    for eid in CHECKED:
        v = installed_version(eid)
        if not v:
            continue
        label = engines.caps(eid)["label"]
        if (load().get(eid, {}).get("tested") or {}).get("version") != v:
            t = check(eid)
            out[eid] = "checked" if t["ok"] else "broken"
            if not t["ok"]:
                feed.system(f"{label} {v} does not work with Kokpit Hub yet", t["error"], "error", "system", "/settings/engine",
                            dedupe=f"harness-broken:{eid}:{v}")
        if eid not in UPDATED:
            continue
        d = _look(eid, now)
        latest = d.get("latest")
        if (not enabled() or not newer(latest, v) or (d.get("refused") or {}).get("version") == latest
                or now - float(d.get("seen_at") or now) < MIN_AGE_S or _busy(eid)):
            continue
        try:
            why = update(eid, latest)
        except UpdateError as e:                  # not now: the next pass
            log.info("%s %s: %s", eid, latest, e)
            continue
        out[eid] = "refused" if why else "updated"
        if why:
            feed.system(f"{label} {latest} was not installed", f"It does not work with Kokpit Hub yet: {v} stays.\n{why}",
                        "warning", "system", "/settings/engine", dedupe=f"harness-refused:{eid}:{latest}")
        else:
            feed.system(f"{label} updated to {latest}", f"From {v}, after a whole turn that worked.", "success", "system",
                        "/settings/engine")
    return out


async def _loop() -> None:
    await asyncio.sleep(FIRST_DELAY_S)
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:  # noqa: BLE001 - the next pass
            log.exception("harness update pass failed")
        await asyncio.sleep(POLL_S)


def start() -> None:
    global _task
    from . import claude_update
    if claude_update.runs_here() and (_task is None or _task.done()):
        _task = asyncio.get_running_loop().create_task(_loop())


def stop() -> None:
    global _task
    if _task:
        _task.cancel()
        _task = None
