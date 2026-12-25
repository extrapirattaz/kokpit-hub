"""Kokpit: a project is a folder of this server, optionally a project of the KNO vault. Its conversations work in that
folder (sessions/runner.py `_cwd`); a KNO project gives its agents its id and name, and the `kno` MCP server of the
vault (kokpit_memory.connect_kno) keeps its memory.

Stored in the project's `.maxxing.json` (workspace.py): `folder` (an absolute path) and `kno` ({id, name}). Each
project holds one conversation folder, `main`: the topics of the product are not shown any more.
"""
from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

from . import config, workspace

MAIN = "main"                       # the one topic of a project: its conversations
KNO_TIMEOUT_S = 15


class ProjectError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ---- KNO ---------------------------------------------------------------------------------------
def kno_bin() -> str:
    found = shutil.which("kno") or str(Path.home() / ".local" / "bin" / "kno")
    return found if os.access(found, os.X_OK) else ""


def kno_vault(cfg: dict | None = None) -> str:
    """The vault: the one chosen (config `kno_vault`), else $KNO_VAULT, else ~/KNO; "" when none holds kno.toml."""
    cfg = cfg if cfg is not None else config.load_config()
    for cand in (cfg.get("kno_vault"), os.environ.get("KNO_VAULT"), str(Path.home() / "KNO")):
        if cand and (Path(cand).expanduser() / "kno.toml").is_file():
            return str(Path(cand).expanduser().resolve())
    return ""


_ROW = re.compile(r"^(prj_[0-9a-f]+) \| (.+?) \| ([a-z]+) \| (.+)$")


def kno_projects(vault: str) -> list[dict]:
    """`kno project list`: [{id, name, status, folder}] (folder: absolute, under the vault)."""
    exe = kno_bin()
    if not exe or not vault:
        return []
    try:
        out = subprocess.run([exe, "-C", vault, "project", "list"], capture_output=True, text=True,
                             timeout=KNO_TIMEOUT_S, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in out.splitlines():
        m = _ROW.match(line.strip())
        if m:
            folder = (Path(vault) / m.group(4)).resolve()
            if Path(vault) in folder.parents:
                rows.append({"id": m.group(1), "name": m.group(2), "status": m.group(3), "folder": str(folder)})
    return rows


def kno_status() -> dict:
    from . import kokpit_memory, mcp
    cfg = config.load_config()
    vault = kno_vault(cfg)
    try:
        registered = any(s["name"] == "kno" and not s["where"]["path"] for s in mcp.servers())
    except Exception:                                   # no engine that keeps MCP servers: not connected, not an error
        registered = False
    return {"installed": bool(kno_bin()), "available": bool(kno_bin() and vault), "vault": vault,
            "connected": registered and kokpit_memory.provider(cfg) == "kno",
            "projects": kno_projects(vault) if vault else []}


def kno_connect() -> dict:
    """One click: the vault's MCP server for every conversation, and KNO as their memory. No vault yet: ~/KNO is made,
    unless a folder of that name already holds something."""
    from . import kokpit_memory
    vault, exe = kno_vault(), kno_bin()
    if not exe:
        raise ProjectError(404, "no_kno", "The kno program is not installed on this server")
    if not vault:
        home = Path.home() / "KNO"
        if home.is_dir() and any(home.iterdir()):
            raise ProjectError(409, "no_vault", "~/KNO holds other files and is not a KNO vault: run `kno init --adopt ~/KNO` to use it")
        try:
            made = subprocess.run([exe, "init", str(home)], capture_output=True, text=True, timeout=KNO_TIMEOUT_S, check=False)
        except (OSError, subprocess.SubprocessError) as e:
            raise ProjectError(502, "no_vault", f"The KNO vault could not be made: {e}") from None
        vault = kno_vault()
        if not vault:
            raise ProjectError(502, "no_vault", f"The KNO vault could not be made: {(made.stderr or made.stdout).strip()[:300]}")
    try:
        kokpit_memory.connect_kno(vault, exe)
    except Exception as e:                              # the engine's MCP store refused it (none installed...)
        raise ProjectError(502, "mcp_unavailable", f"KNO could not be connected: {e}") from None
    return kno_status()


def kno_disconnect() -> dict:
    from . import kokpit_memory
    try:
        kokpit_memory.disconnect_kno()
    except Exception as e:
        raise ProjectError(502, "mcp_unavailable", f"KNO could not be disconnected: {e}") from None
    return kno_status()


def kno_link(name: str, folder: str) -> dict | None:
    """The vault's project of this folder, else of this name, else one made for it (`kno project mark` inside the
    vault, `new` otherwise); None without KNO, or when KNO refuses: the project is made all the same."""
    vault, exe = kno_vault(), kno_bin()
    if not exe or not vault:
        return None

    def found() -> dict | None:
        rows = kno_projects(vault)
        return (next((p for p in rows if folder and p["folder"] == folder), None)
                or next((p for p in rows if p["name"].casefold() == name.casefold()), None))

    if hit := found():
        return hit
    inside = bool(folder) and Path(vault) in Path(folder).parents
    args = ["mark", f"--name={name}", "--", folder] if inside else ["new", "--", name]
    try:
        subprocess.run([exe, "-C", vault, "project", "--agent", "kokpit-hub", *args], capture_output=True,
                       timeout=KNO_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return found()


# ---- projects ----------------------------------------------------------------------------------
def _slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()      # "Démo" -> "Demo"
    s = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:48].strip("-")
    return s or "projet"


def _folder(path: str) -> str:
    # any folder of the server, by choice: projects live where their files are (owner only)
    try:
        p = Path(path).expanduser()
        if not p.is_absolute():
            raise ProjectError(422, "invalid", "The folder must be an absolute path")
        p = p.resolve()
    except (ValueError, RuntimeError, OSError):         # a NUL byte, an unknown ~user, a loop
        raise ProjectError(422, "invalid", "This is not a folder path") from None
    if not p.is_dir():
        raise ProjectError(404, "not_found", f"No such folder: {p}")
    return str(p)


def info(project: str) -> dict:
    meta = workspace._meta(project)
    return {"folder": str(meta.get("folder") or ""), "kno": meta.get("kno") or None, "pc": meta.get("pc") or None}


NO_KNO = "none"


def create(name: str, folder: str = "", kno_id: str = "") -> dict:
    """A project named `name` (its folder: `folder`, or the KNO project's): its conversation folder made too.
    `kno_id`: a project of the vault; "" finds or makes its own (kno_link); NO_KNO: none."""
    if not isinstance(name, str) or not name.strip():
        raise ProjectError(422, "invalid", "A name is needed")
    link = None
    if kno_id and kno_id != NO_KNO:
        link = next((p for p in kno_projects(kno_vault()) if p["id"] == kno_id), None)
        if link is None:
            raise ProjectError(404, "not_found", "Unknown KNO project")
        folder = folder or link["folder"]
    folder = _folder(folder) if folder else ""
    slug, n = _slug(name), 2
    base = slug
    while workspace.project_dir(slug).exists():
        slug, n = f"{base[:44]}-{n}", n + 1
    try:
        workspace.create_project(slug, name.strip()[:200])
        workspace.create_topic(slug, MAIN, "")
    except workspace.WorkspaceError as e:
        raise ProjectError(e.status, e.code, e.message) from None
    if not kno_id:
        link = kno_link(name.strip()[:120], folder)
        if link and not folder and Path(link["folder"]).is_dir():
            folder = link["folder"]
    return update(slug, folder=folder, kno={"id": link["id"], "name": link["name"]} if link else None)


_THERE = re.compile(r"""[A-Za-z]:[\\/][^\x00-\x1f<>:"|?*]{0,390}""")      # a folder of a Windows computer


def _pc(pc: dict) -> dict:
    """The project's folder on a computer (pc_run.py runs its harnesses there): {device, dir}."""
    from .devices import store
    device, folder = str(pc.get("device") or ""), str(pc.get("dir") or "").strip()
    if not store.get(device):
        raise ProjectError(404, "not_found", "No such computer")
    if not _THERE.fullmatch(folder):
        raise ProjectError(422, "invalid", "The folder on the computer is a full path, such as D:\\Projects\\Site")
    return {"device": device, "dir": folder.replace("\\", "/").rstrip("/") + ("/" if len(folder) == 3 else "")}


def update(project: str, folder: str | None = None, kno: dict | None | bool = False,
           pc: dict | None | bool = False) -> dict:
    """`folder`: "" unlinks it; `kno`: {id, name} links, None unlinks, False leaves it; `pc`: {device, dir}, the same."""
    d = workspace.project_dir(workspace.check_slug(project))
    if not d.is_dir():
        raise ProjectError(404, "not_found", "No such project")
    if folder is not None:
        workspace._set_folder_meta(d, "folder", _folder(folder) if folder else "")
    if kno is not False:
        workspace._set_folder_meta(d, "kno", {"id": str(kno["id"]), "name": str(kno["name"])[:120]} if kno else {})
    if pc is not False:
        workspace._set_folder_meta(d, "pc", _pc(pc) if pc else {})
    if not (d / "topics" / MAIN).is_dir():
        workspace.create_topic(project, MAIN, "")
    return {"name": project, **info(project)}


def folder_of(path: str) -> str:
    """The working folder of a conversation at `path` (projects/<p>/topics/<t>...): its project's folder, if any."""
    parts = (path or "").split("/")
    if len(parts) < 2 or parts[0] != "projects":
        return ""
    try:
        folder = str(workspace._meta(parts[1]).get("folder") or "")
    except (OSError, ValueError):
        return ""
    return folder if folder and Path(folder).is_dir() else ""


def place(project: str) -> Path:
    """The folder of a project: its own, else the one it has in the workspace (hub, notes and every topic)."""
    d = workspace.project_dir(workspace.check_slug(project))
    if not d.is_dir():
        raise ProjectError(404, "not_found", "No such project")
    return Path(folder_of(f"projects/{project}/topics/{MAIN}") or d).resolve()


def folders() -> set[str]:
    """The folder of every project."""
    out = set()
    for name in workspace.project_names():
        with contextlib.suppress(ProjectError, OSError, ValueError):
            out.add(str(place(name)))
    return out


def overview(project: str) -> dict:
    """What the project's page shows: its folder, the computers that keep it too, the ideas written in it."""
    from . import kokpit_project_tools, kokpit_sync
    folder = place(project)
    own = info(project)
    return {"name": project, "kno": own["kno"], "pc": own["pc"], "folder": str(folder),
            "computers": kokpit_sync.computers(folder), "ideas": kokpit_project_tools.ideas(project)}


def note_of(path: str) -> str:
    """What the agents of a project are told: to stay in its folder and, for a KNO project, to read its hub first."""
    parts = (path or "").split("/")
    if len(parts) < 2 or parts[0] != "projects":
        return ""
    own = folder_of(path)
    told = [f"This conversation belongs to one project. Work only in its folder {own}: read, create and change files "
            "there and nowhere else, unless the person names another place."] if own else []
    try:
        link = workspace._meta(parts[1]).get("kno") or {}
    except (OSError, ValueError):
        link = {}
    if isinstance(link, dict) and link.get("id"):
        told.append(f"It is the KNO project {link.get('name')!r} ({link['id']}). Before acting, call kno_context with "
                    "that project and read its hub.")
    return " ".join(told)
