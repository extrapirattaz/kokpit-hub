"""A folder of a computer kept the same as a folder of this server, both ways, while the Kokpit app is open there.
The Windows app reads and writes the computer's side (apps/windows/src/files.rs), the page carries the files
(web/src/features/kokpit/FolderSync.tsx), this module decides what goes where.

Each pair has its folder here, <home>/Kokpit-PC/<computer>/<folder name>, where a project of the server can work. What
both sides looked like after the last exchange (size and time of each file) is kept in <state>/kokpit-sync/<id>.json:
that tells a change on one side from a change on the other. Nothing is deleted: a file removed on one side goes to
the other side's `.kokpit-corbeille/`, and when both sides changed one file, the server's version is kept beside it."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import stat
import threading
import time
from pathlib import Path

from . import config

TRASH = ".kokpit-corbeille"
TMP = ".kokpit-tmp"
# shortcut: folders rebuilt on each machine or kept by a tool (git has its own history); a list per pair if asked
SKIP = (".git", "node_modules", ".venv", "venv", "__pycache__", "target", TRASH)
# shortcut: a file crosses the page as base64 in one piece; bigger ones stay on their side (reported as "big")
FILE_MAX = 32 * 1024 * 1024
FILES_MAX = 20_000
_ID = re.compile(r"[0-9a-f]{16}")
_BAD = re.compile(r'[\x00-\x1f\\/:*?"<>|]')
_lock = threading.Lock()


class SyncError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def root() -> Path:
    return Path.home() / "Kokpit-PC"


def shared_root() -> Path:
    """The folder every computer keeps the same as this one (chosen at the first start; config `kokpit_shared`).
    By default the folder where the agents make their projects, so what they create comes back to each computer."""
    return Path(str(config.load_config().get("kokpit_shared") or config.workspace() / "projects"))


def set_shared(path: str) -> Path:
    """Choose the shared folder: an absolute path of this server, made when missing."""
    p = Path((path or "").strip()).expanduser()
    if not p.is_absolute() or len(str(p)) > 400 or any(part == ".." for part in p.parts):
        raise SyncError(422, "invalid", "An absolute folder of this server is needed")
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise SyncError(409, "io", f"Cannot make {p}: {e.strerror}") from None
    config.update_config(kokpit_shared=str(p))
    return p


def _label(s: str) -> str:
    """A folder name made of a computer's or a folder's name."""
    return re.sub(r'[\x00-\x1f\\/:*?"<>|]+', "-", s).strip(" .-")[:80] or "dossier"


def _ok(rel: object) -> bool:
    """A path both sides can hold: plain names between '/', none Windows refuses (it drops a final dot or space)."""
    parts = rel.split("/") if isinstance(rel, str) and len(rel) <= 1024 else []
    return bool(parts) and all(p and p not in (".", "..") and p == p.rstrip(". ") and not _BAD.search(p) for p in parts)


def _rel(rel: object) -> str:
    if not _ok(rel):
        raise SyncError(422, "bad_path", f"Invalid path: {str(rel)[:200]}")
    return rel  # type: ignore[return-value]


def _skipped(rel: str) -> bool:
    return any(p in SKIP for p in rel.split("/")[:-1])


def _stat_in(v: object) -> list[int]:
    if not (isinstance(v, list) and len(v) == 2 and all(type(n) is int and n >= 0 for n in v)):
        raise SyncError(422, "invalid", "A size and a time are needed")
    return v


# ---- pairs -------------------------------------------------------------------------------------------------------
def _state(pid: str) -> Path:
    if not _ID.fullmatch(pid or ""):
        raise SyncError(404, "not_found", "No such synced folder")
    return config.state_dir("kokpit-sync") / f"{pid}.json"


def _load(pid: str) -> dict:
    try:
        return json.loads(_state(pid).read_text())
    except FileNotFoundError:
        raise SyncError(404, "not_found", "No such synced folder") from None


def _save(pair: dict) -> None:
    f = _state(pair["id"])
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(pair))
    os.replace(tmp, f)


def _public(pair: dict) -> dict:
    return {"id": pair["id"], "dir": pair["dir"], "folder": pair["folder"], "skip": list(SKIP),
            "files": len(pair["files"]), "at": pair["at"], "shared": bool(pair.get("shared"))}


def pairs(device: str) -> list[dict]:
    out = []
    for f in sorted(config.state_dir("kokpit-sync").glob("*.json")):
        try:
            pair = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if pair.get("device") == device:
            out.append(_public(pair))
    return out


def add(device: str, folder_there: str, shared: bool = False) -> dict:
    """Start keeping `folder_there` (a folder of the computer `device`) the same as a new folder of this server, or
    as the shared folder (`shared`: the same one for every computer)."""
    device, folder_there = (device or "").strip(), (folder_there or "").strip()
    if not device or len(device) > 64 or not folder_there or len(folder_there) > 400:
        raise SyncError(422, "invalid", "A computer and a folder are needed")
    pid = hashlib.sha256(f"{device}\n{folder_there}{chr(10) + 'shared' if shared else ''}".encode()).hexdigest()[:16]
    with _lock:
        if _state(pid).exists():
            return _public(_load(pid))
        if shared:       # one shared folder per computer: choosing another one replaces it (both folders stay as they are)
            for old in pairs(device):
                if old["shared"]:
                    _state(old["id"]).unlink(missing_ok=True)
        base =root() / _label(device) / _label(re.split(r"[\\/]", folder_there.rstrip("\\/"))[-1])
        taken = {p["folder"] for p in pairs(device)}
        here, n = (shared_root(), 0) if shared else (base, 2)
        while not shared and str(here) in taken:
            here, n = base.with_name(f"{base.name}-{n}"), n + 1
        try:
            here.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise SyncError(409, "io", f"Cannot make {here}: {e.strerror}") from None
        pair = {"id": pid, "device": device, "dir": folder_there, "folder": str(here), "files": {}, "at": 0,
                "shared": shared}
        _save(pair)
    return _public(pair)


def remove(pid: str) -> None:
    """Stop keeping the pair the same; both folders stay as they are."""
    with _lock:
        _load(pid)
        _state(pid).unlink()


# ---- what to carry -----------------------------------------------------------------------------------------------
def scan(folder: Path) -> dict[str, list[int]]:
    """path -> [size, time in ms] of every file of `folder` (links and skipped folders left out)."""
    out: dict[str, list[int]] = {}
    for top, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for name in names:
            p = Path(top, name)
            try:
                st = p.lstat()
            except OSError:
                continue
            rel = p.relative_to(folder).as_posix()
            if stat.S_ISREG(st.st_mode) and not name.endswith(TMP) and _ok(rel):
                out[rel] = [st.st_size, st.st_mtime_ns // 1_000_000]
    return out


def _beside(rel: str, stamp: str) -> str:
    """Where the server's version of a file both sides changed is kept on the computer: next to it."""
    folder, _, name = rel.rpartition("/")
    stem, dot, ext = name.rpartition(".")
    name = f"{stem} (serveur {stamp}).{ext}" if stem and dot else f"{name} (serveur {stamp})"
    return f"{folder}/{name}" if folder else name


def plan(pc: dict, srv: dict, last: dict, stamp: str) -> tuple[list[dict], dict]:
    """What to carry between the computer (`pc`) and the server (`srv`), both path -> [size, time], given how they
    looked after the last exchange (`last`: path -> {pc, srv}). The second value is `last` with what needs no
    carrying already settled."""
    acts: list[dict] = []
    keep = dict(last)
    for rel in sorted(set(pc) | set(srv) | set(last)):
        p, s, was = pc.get(rel), srv.get(rel), last.get(rel) or {}
        act = {"path": rel, "pc": p, "srv": s}
        if max(p[0] if p else 0, s[0] if s else 0) > FILE_MAX:
            acts.append({**act, "op": "big"})
            continue
        new_p, new_s = p != was.get("pc"), s != was.get("srv")
        if not (new_p or new_s):
            continue
        if p is None and s is None:
            keep.pop(rel, None)
        elif rel not in last and p and s and p[0] == s[0]:
            keep[rel] = {"pc": p, "srv": s}      # shortcut: both new with one size: taken as one file (no hash)
        elif new_p and not new_s:
            acts.append({**act, "op": "up"} if p else {**act, "op": "trash-srv", "to": f"{TRASH}/{stamp}/{rel}"})
        elif new_s and not new_p:
            acts.append({**act, "op": "down"} if s else {**act, "op": "trash-pc", "to": f"{TRASH}/{stamp}/{rel}"})
        elif s is None:                          # both changed, the server dropped it: the computer's edit stays
            acts.append({**act, "op": "up"})
        elif p is None:
            acts.append({**act, "op": "down"})
        else:
            acts.append({**act, "op": "conflict", "as": _beside(rel, stamp)})
    return acts, keep


def check(pid: str, files: object) -> dict:
    """An exchange begins: the computer's files in, what to carry out."""
    if not isinstance(files, dict) or len(files) > FILES_MAX:
        raise SyncError(422, "invalid", f"At most {FILES_MAX} files")
    pc = {rel: _stat_in(v) for rel, v in files.items() if _ok(rel) and not _skipped(rel)}
    with _lock:
        pair = _load(pid)
        folder = Path(pair["folder"])
        folder.mkdir(parents=True, exist_ok=True)
        acts, pair["files"] = plan(pc, scan(folder), pair["files"], time.strftime("%Y%m%d-%H%M%S"))
        pair["at"] = time.time()
        _save(pair)
    return {**_public(pair), "actions": acts}


# ---- the server's side -------------------------------------------------------------------------------------------
def _path(pair: dict, rel: object) -> Path:
    folder = Path(pair["folder"]).resolve()
    p = folder / _rel(rel)
    if folder not in p.resolve().parents:           # a link that leads out
        raise SyncError(403, "forbidden", "Outside the synced folder")
    return p


def _stat(p: Path) -> list[int] | None:
    try:
        st = p.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not stat.S_ISREG(st.st_mode):
        raise SyncError(409, "not_a_file", f"Not a file: {p.name}")
    return [st.st_size, st.st_mtime_ns // 1_000_000]


def _record(pair: dict, rel: str, pc: list[int] | None, srv: list[int] | None) -> None:
    if pc and srv:
        pair["files"][rel] = {"pc": pc, "srv": srv}
    else:
        pair["files"].pop(rel, None)
    _save(pair)


def read(pid: str, rel: str) -> dict:
    p = _path(_load(pid), rel)
    s = _stat(p)
    if s is None:
        raise SyncError(404, "not_found", "No such file on the server")
    if s[0] > FILE_MAX:
        raise SyncError(413, "too_large", "File too large to sync")
    return {"data": base64.b64encode(p.read_bytes()).decode(), "srv": s}


def write(pid: str, rel: str, data: str, pc: object, expect: object) -> dict:
    """The computer's file `rel` (`pc`: its size and time there) onto the server, if the server's is still `expect`."""
    pc, expect = _stat_in(pc), None if expect is None else _stat_in(expect)
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise SyncError(422, "invalid", "The file must be base64") from None
    if len(raw) > FILE_MAX:
        raise SyncError(413, "too_large", "File too large to sync")
    with _lock:
        pair = _load(pid)
        p = _path(pair, rel)
        if _stat(p) != expect:
            raise SyncError(409, "changed", "The file changed on the server meanwhile")
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(p.name + TMP)
            tmp.write_bytes(raw)
            os.replace(tmp, p)
        except OSError as e:
            raise SyncError(409, "io", f"{rel}: {e.strerror}") from None
        s = _stat(p)
        _record(pair, rel, pc, s)
    return {"srv": s}


def settle(pid: str, rel: str, pc: object, srv: object) -> None:
    """The computer took the server's file (`pc`: how it is there now, `srv`: the server's it took), or both sides
    dropped it (both None)."""
    _rel(rel)
    with _lock:
        pair = _load(pid)
        _record(pair, rel, None if pc is None else _stat_in(pc), None if srv is None else _stat_in(srv))


def trash(pid: str, rel: str, to: str, expect: object) -> None:
    """The computer dropped `rel`: the server's copy, if still `expect`, goes to `to` in the pair's trash folder."""
    if not isinstance(to, str) or not to.startswith(TRASH + "/"):
        raise SyncError(422, "bad_path", "Only to the trash folder")
    expect = _stat_in(expect)
    with _lock:
        pair = _load(pid)
        p, dest = _path(pair, rel), _path(pair, to)
        if _stat(p) != expect:
            raise SyncError(409, "changed", "The file changed on the server meanwhile")
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, dest)
        except OSError as e:
            raise SyncError(409, "io", f"{rel}: {e.strerror}") from None
        _record(pair, rel, None, None)
