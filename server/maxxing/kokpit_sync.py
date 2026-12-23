"""A folder of a computer kept the same as a folder of this server, both ways, while the Kokpit app is open there.
The Windows app reads and writes the computer's side (apps/windows/src/files.rs), the page carries the files
(web/src/features/kokpit/FolderSync.tsx), the server decides what goes where: the Rust front (core/src/sync.rs), which
answers the requests of an exchange without this module, or this module where that program does not run. Both follow the
same rules on the same files (tests/test_kokpit_sync.py runs both): a change here goes there too. Pairs are made here.

Each pair has its folder here, <home>/Kokpit-PC/<computer>/<folder name>, where a project of the server can work. What
both sides looked like after the last exchange (size and time of each file) is kept in <state>/kokpit-sync/<id>.json,
what was settled since in <id>.<gen>.log (a line per file, the pair is not written again for each):
that tells a change on one side from a change on the other. Nothing is deleted: a file removed on one side goes to
the other side's `.kokpit-corbeille/`, and when both sides changed one file, the server's version is kept beside it."""
from __future__ import annotations

import base64
import binascii
import contextlib
import fcntl
import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path
from typing import Iterable, Iterator

from . import config

TRASH = ".kokpit-corbeille"
TMP = ".kokpit-tmp"
# shortcut: folders rebuilt on each machine or kept by a tool (git has its own history); a list per pair if asked
SKIP = (".git", "node_modules", ".venv", "venv", "__pycache__", "target", TRASH)
# shortcut: a file crosses the page as base64 in one piece; bigger ones stay on their side (reported as "big")
FILE_MAX = 32 * 1024 * 1024
FILES_MAX = 50_000                       # what the app lists at most (apps/windows/src/files.rs)
VENV = "pyvenv.cfg"                      # its folder is a Python environment, whatever its name: tens of thousands of
                                         # files that only work on the machine that made them
_ID = re.compile(r"[0-9a-f]{16}")
_BAD = re.compile(r'[\x00-\x1f\\/:*?"<>|\ud800-\udfff]')      # the last ones: a name that is not UTF-8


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


def _environments(files: Iterable[str]) -> set[str]:
    return {rel[:-len(VENV)] for rel in files if rel.endswith("/" + VENV)}


def _stat_in(v: object) -> list[int]:
    if not (isinstance(v, list) and len(v) == 2 and all(type(n) is int and n >= 0 for n in v)):
        raise SyncError(422, "invalid", "A size and a time are needed")
    return v


@contextlib.contextmanager
def _locked() -> Iterator[None]:
    """One change at a time, in this process and in the Rust front."""
    with open(config.state_dir("kokpit-sync") / ".lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


# ---- pairs -------------------------------------------------------------------------------------------------------
def _state(pid: str) -> Path:
    if not _ID.fullmatch(pid or ""):
        raise SyncError(404, "not_found", "No such synced folder")
    return config.state_dir("kokpit-sync") / f"{pid}.json"


def _log(pair: dict) -> Path:
    return _state(pair["id"]).with_suffix(f".{pair.get('gen', 0)}.log")


def _load(pid: str) -> dict:
    f = _state(pid)
    try:
        pair = json.loads(f.read_text())
        if pair["at"]:
            pair["at"] = f.stat().st_mtime           # an exchange with nothing new only touches the file
    except FileNotFoundError:
        raise SyncError(404, "not_found", "No such synced folder") from None
    try:
        lines = _log(pair).read_bytes().split(b"\n")     # bytes: a line can be cut inside a letter
    except FileNotFoundError:
        lines = []
    for line in lines:
        try:
            rel, now = json.loads(line)
        except ValueError:                           # cut by a power loss: what it settled is compared again
            break
        if now:
            pair["files"][rel] = now
        else:
            pair["files"].pop(rel, None)
    return pair


def _save(pair: dict) -> None:
    f, old = _state(pair["id"]), _log(pair)
    pair["gen"] = pair.get("gen", 0) + 1
    tmp = f.with_suffix(".tmp")
    with open(tmp, "w") as out:
        json.dump(pair, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, f)
    old.unlink(missing_ok=True)


def _forget(pid: str) -> None:
    f = _state(pid)
    for x in (f, *f.parent.glob(f"{pid}.*.log")):
        x.unlink(missing_ok=True)


def _public(pair: dict) -> dict:
    return {"id": pair["id"], "dir": pair["dir"], "folder": pair["folder"], "skip": list(SKIP),
            "files": len(pair["files"]), "at": pair["at"], "shared": bool(pair.get("shared"))}


def _all() -> list[dict]:
    out = []
    for f in sorted(config.state_dir("kokpit-sync").glob("*.json")):
        try:
            out.append(_load(f.stem))
        except (SyncError, OSError, ValueError, KeyError):
            continue
    return out


def pairs(device: str) -> list[dict]:
    return [_public(p) for p in _all() if p.get("device") == device]


def _under(folder: str, path: str) -> str | None:
    """`path` seen from `folder` ("" = the same one), None when it is not in it. Windows does not mind the case."""
    a, b = (re.sub(r"[\\/]+", "/", p).rstrip("/") for p in (folder, path))
    x, y = (a.casefold(), b.casefold()) if re.match(r"[A-Za-z]:", a) else (a, b)
    return b[len(a):].strip("/") if y == x or y.startswith(x + "/") else None


def computers(folder: Path) -> list[dict]:
    """The computers that keep `folder` too, by a pair of its own or one that holds it: [{device, dir, at}]."""
    out: dict[str, dict] = {}
    for p in _all():
        rel = _under(p["folder"], str(folder))
        if rel is not None:
            sep = "\\" if "\\" in p["dir"] else "/"
            there = sep.join([p["dir"].rstrip("\\/"), *(x for x in rel.split("/") if x)])
            if p["device"] not in out or p["at"] > out[p["device"]]["at"]:
                out[p["device"]] = {"device": p["device"], "dir": there, "at": p["at"]}
    return list(out.values())


def _overlap(device: str, folder_there: str) -> dict | None:
    """A folder already kept, or inside one that is: its place on the server, no second pair. Around one: refused, the
    same files would be carried twice."""
    for old in pairs(device):
        rel = _under(old["dir"], folder_there)
        if rel is not None and not (rel and _skipped(f"{rel}/x")):
            here = Path(old["folder"]) / (_rel(rel) if rel else "")
            here.mkdir(parents=True, exist_ok=True)
            return {**old, "dir": folder_there, "folder": str(here)}
        if _under(folder_there, old["dir"]):
            raise SyncError(409, "nested", f"This folder holds {old['dir']}, which is already synced: pick a folder inside it")
    return None


def add(device: str, folder_there: str, shared: bool = False, folder: str = "") -> dict:
    """Start keeping `folder_there` (a folder of the computer `device`) the same as a new folder of this server, as
    `folder` (the one of a project, api/kokpit_sync.py) or as the shared folder (`shared`: the same one for every
    computer)."""
    device, folder_there = (device or "").strip(), (folder_there or "").strip()
    if not device or len(device) > 64 or not folder_there or len(folder_there) > 400:
        raise SyncError(422, "invalid", "A computer and a folder are needed")
    pid = hashlib.sha256(f"{device}\n{folder_there}{chr(10) + 'shared' if shared else ''}".encode()).hexdigest()[:16]
    with _locked():
        if _state(pid).exists():
            known = _public(_load(pid))
            if folder and known["folder"] != folder:
                raise SyncError(409, "taken", f"This folder is already synced with {known['folder']}")
            return known
        if folder and any(c["device"] == device for c in computers(Path(folder))):
            raise SyncError(409, "taken", "This computer already keeps this project")
        kept = None if shared else _overlap(device, folder_there)
        if kept and folder:
            raise SyncError(409, "nested", f"This folder is already synced with {kept['folder']}")
        if kept:
            return kept
        if shared:       # one shared folder per computer: choosing another one replaces it (both folders stay as they are)
            for old in pairs(device):
                if old["shared"]:
                    _forget(old["id"])
        base = root() / _label(device) / _label(re.split(r"[\\/]", folder_there.rstrip("\\/"))[-1])
        taken = {p["folder"] for p in pairs(device)}
        here, n = (shared_root(), 0) if shared else (Path(folder), 0) if folder else (base, 2)
        while n and str(here) in taken:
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
    with _locked():
        _load(pid)
        _forget(pid)


def _size_time(st: os.stat_result) -> list[int]:
    return [st.st_size, max(0, st.st_mtime_ns // 1_000_000)]       # a file dated before 1970 counts as of then


# ---- what to carry -----------------------------------------------------------------------------------------------
def scan(folder: Path, environments: set[str] | None = None, unread: set[str] | None = None) -> dict[str, list[int]]:
    """path -> [size, time in ms] of every file of `folder` (links, skipped folders and Python environments left out;
    these are added to `environments`, what this account could not read to `unread`)."""
    out: dict[str, list[int]] = {}

    def missed(e: OSError) -> None:
        if unread is not None and not isinstance(e, FileNotFoundError):
            unread.add(Path(e.filename).relative_to(folder).as_posix() + "/")
    for top, dirs, names in os.walk(folder, onerror=missed):
        if VENV in names and Path(top) != folder:
            dirs[:] = []
            if environments is not None:
                environments.add(Path(top).relative_to(folder).as_posix() + "/")
            continue
        dirs[:] = [d for d in dirs if d not in SKIP]
        for name in names:
            p = Path(top, name)
            rel = p.relative_to(folder).as_posix()
            try:
                st = p.lstat()
            except FileNotFoundError:
                continue
            except OSError:
                if unread is not None:
                    unread.add(rel)
                continue
            if stat.S_ISREG(st.st_mode) and not name.endswith(TMP) and _ok(rel):
                out[rel] = _size_time(st)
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


def _within(rel: str, out: set[str]) -> bool:
    """`rel` is one of `out`, or in a folder ("a/b/") of it."""
    return bool(out) and (rel in out or any(rel[:i + 1] in out for i, c in enumerate(rel) if c == "/"))


def check(pid: str, files: object, unread: Iterable[str] = ()) -> dict:
    """An exchange begins: the computer's files in, what to carry out. `unread`: what the computer could not read."""
    if not isinstance(files, dict) or len(files) > FILES_MAX:
        raise SyncError(422, "invalid", f"At most {FILES_MAX} files")
    pc = {rel: _stat_in(v) for rel, v in files.items() if _ok(rel) and not _skipped(rel)}
    alone = _environments(pc)
    with _locked():
        pair = _load(pid)
        folder = Path(pair["folder"])
        if not folder.is_dir():
            if pair["files"]:                        # a disk not mounted, a folder renamed: never "everything was removed"
                raise SyncError(409, "folder_missing", f"{folder} is not there any more: nothing was changed")
            folder.mkdir(parents=True, exist_ok=True)
        away = {u for u in unread if isinstance(u, str) and u}
        srv = scan(folder, alone, away)
        if "./" in away:
            raise SyncError(409, "io", f"{folder} cannot be read")
        # an environment is left out on both sides, wherever it was found: not listed must never read as removed
        out = alone | _environments(pair["files"])
        pc, srv, last = ({r: v for r, v in x.items() if not _within(r, out)} for x in (pc, srv, pair["files"]))
        aside = {r: v for r, v in last.items() if _within(r, away)}
        pc, srv, last = ({r: v for r, v in x.items() if not _within(r, away)} for x in (pc, srv, last))
        acts, settled = plan(pc, srv, last, time.strftime("%Y%m%d-%H%M%S"))
        settled |= aside
        new = settled != pair["files"] or not pair["at"] or _log(pair).exists()
        pair["files"], pair["at"] = settled, time.time()
        if new:
            _save(pair)
        else:
            os.utime(_state(pid))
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
    return _size_time(st)


def _record(pair: dict, rel: str, pc: list[int] | None, srv: list[int] | None) -> None:
    with open(_log(pair), "a") as f:
        f.write(json.dumps([rel, {"pc": pc, "srv": srv} if pc and srv else None]) + "\n")


def read(pid: str, rel: str) -> dict:
    p = _path(_load(pid), rel)
    s = _stat(p)
    if s is None:
        raise SyncError(404, "not_found", "No such file on the server")
    if s[0] > FILE_MAX:
        raise SyncError(413, "too_large", "File too large to sync")
    raw = p.read_bytes()
    if _stat(p) != s or len(raw) != s[0]:            # written meanwhile: never half a file
        raise SyncError(409, "changed", "The file changed on the server meanwhile")
    return {"data": base64.b64encode(raw).decode(), "srv": s}


def write(pid: str, rel: str, data: str, pc: object, expect: object) -> dict:
    """The computer's file `rel` (`pc`: its size and time there) onto the server, if the server's is still `expect`."""
    pc, expect = _stat_in(pc), None if expect is None else _stat_in(expect)
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise SyncError(422, "invalid", "The file must be base64") from None
    if len(raw) > FILE_MAX:
        raise SyncError(413, "too_large", "File too large to sync")
    with _locked():
        pair = _load(pid)
        if not Path(pair["folder"]).is_dir():        # made again here, it would read as "all the rest was removed"
            raise SyncError(409, "folder_missing", f"{pair['folder']} is not there any more: nothing was changed")
        p = _path(pair, rel)
        if _stat(p) != expect:
            raise SyncError(409, "changed", "The file changed on the server meanwhile")
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(f".{os.getpid()}{TMP}")
            tmp.unlink(missing_ok=True)
            with open(tmp, "xb") as f:               # never through a link left there under this name
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())                 # whole on the disk before it has the name
            if expect:
                os.chmod(tmp, stat.S_IMODE(p.stat().st_mode))      # a script stays one
            s = _stat(tmp)
            os.replace(tmp, p)
        except OSError as e:
            raise SyncError(409, "io", f"{rel}: {e.strerror}") from None
        _record(pair, rel, pc, s)
    return {"srv": s}


def settle(pid: str, rel: str, pc: object, srv: object) -> None:
    """The computer took the server's file (`pc`: how it is there now, `srv`: the server's it took), or both sides
    dropped it (both None)."""
    _rel(rel)
    with _locked():
        pair = _load(pid)
        _record(pair, rel, None if pc is None else _stat_in(pc), None if srv is None else _stat_in(srv))


def trash(pid: str, rel: str, to: str, expect: object) -> None:
    """The computer dropped `rel`: the server's copy, if still `expect`, goes to `to` in the pair's trash folder."""
    if not isinstance(to, str) or not to.startswith(TRASH + "/"):
        raise SyncError(422, "bad_path", "Only to the trash folder")
    expect = _stat_in(expect)
    with _locked():
        pair = _load(pid)
        p, dest = _path(pair, rel), _path(pair, to)
        if _stat(p) != expect or os.path.lexists(dest):      # or a trash of the same second
            raise SyncError(409, "changed", "The file changed on the server meanwhile")
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, dest)
        except OSError as e:
            raise SyncError(409, "io", f"{rel}: {e.strerror}") from None
        _record(pair, rel, None, None)
