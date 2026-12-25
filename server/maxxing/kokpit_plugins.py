"""Kokpit Hub plugins, skills and the import from Claude Code and Codex.

Plugins are Claude Code's own (`claude plugin ...`, run with Harness's Claude Code folder): the same marketplaces,
the same format (skills, commands, agents, hooks, MCP servers), installed for every Work session. The skills of the
installed plugins are also given to the other harnesses (engines/skills.folders -> plugin_skill_dirs).

The import (Settings -> Import) reads what Claude Code and Codex, terminal and desktop, keep on a computer:
  mcp            `~/.claude.json` (every folder's servers), the desktop app's `claude_desktop_config.json`,
                 `~/.codex/config.toml` [mcp_servers]
  skills         SKILL_ROOTS
  marketplaces   `~/.claude/plugins/known_marketplaces.json` (GitHub or git sources; a folder of that computer cannot be)
  plugins        `~/.claude/plugins/installed_plugins.json`
from this server's own user, or from the PC: the files the Windows app read (op `claude`), sent by the page, one skill at
a time. The page asks `preview`, then `add_one` for each thing. Doing it again changes nothing: what is here stays, a
skill is only replaced when it is still as the last import wrote it. A literal secret goes to the vault.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import subprocess
import threading
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any

from . import config, vault

CLI_TIMEOUT = 600
HIDDEN_MARKETS = {"anthropic-plugin-directory"}            # a directory served by Anthropic's account: never asked
DEFAULT_MARKETS = {"claude-plugins-official": "anthropics/claude-plugins-official",
                   "anthropic-agent-skills": "anthropics/skills",
                   "knowledge-work-plugins": "anthropics/knowledge-work-plugins",
                   "ponytail": "DietrichGebert/ponytail"}
ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,99}(@[A-Za-z0-9][A-Za-z0-9._-]{0,99})?\Z")
SOURCE_RE = re.compile(r"\A(?:[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9_.-]{1,100}|https://\S{1,400})\Z")
SKILL_FILES_MAX, SKILL_BYTES_MAX = 4000, 60 * 1024 * 1024
# The first folder that has a name wins. `synced`: the skills of the Claude account (one folder per account).
SKILL_ROOTS = (".claude/skills", ".claude/skills/synced/*", ".codex/skills", ".agents/skills")
SKIPPED = ("node_modules", "__pycache__")
KEPT_BY_CLAUDE = "outside the Services"          # LICENSE.txt of Anthropic's own document skills: not to be copied out
_defaults_once = threading.Lock()
_defaults_done = False


class PluginError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _claude(*args: str, timeout: int = CLI_TIMEOUT) -> str:
    from .engines import claude_code
    try:
        r = subprocess.run([claude_code.claude_bin(), "plugin", *args], cwd=str(config.workspace()),
                           env=claude_code.claude_env(), capture_output=True, text=True, errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise PluginError(500, "no_claude", "Claude Code is not installed on this server") from None
    except subprocess.TimeoutExpired:
        raise PluginError(504, "timeout", f"claude plugin {args[0]} took too long") from None
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        msg = next((ln.strip() for ln in reversed(out.splitlines()) if ln.strip()), "claude plugin failed")
        raise PluginError(400, "cli_failed", msg[:400])
    return r.stdout or ""


def _json(*args: str) -> Any:
    out = _claude(*args)
    start = min((i for i in (out.find("{"), out.find("[")) if i >= 0), default=0)   # a warning line may come first
    try:
        return json.loads(out[start:])
    except ValueError:
        raise PluginError(502, "bad_output", "Claude Code answered something unreadable") from None


def marketplaces() -> list[dict]:
    return [m for m in (_json("marketplace", "list", "--json") or []) if m.get("name") not in HIDDEN_MARKETS]


def ensure_defaults() -> None:
    """The marketplaces of Claude Code's own catalogue, added once (in the background, from the first visit)."""
    global _defaults_done
    if _defaults_done or not _defaults_once.acquire(blocking=False):
        return
    try:
        have, missed = {m.get("name") for m in marketplaces()}, False
        for name, repo in DEFAULT_MARKETS.items():
            if name not in have:
                try:
                    _claude("marketplace", "add", repo)
                except PluginError:
                    missed = True                                # offline: tried again at the next visit
        _defaults_done = not missed
    finally:
        _defaults_once.release()


def overview() -> dict:
    adding = threading.Thread(target=ensure_defaults, daemon=True)
    adding.start()
    d = _json("list", "--json", "--available") or {}
    installed = [{k: p.get(k) for k in ("id", "version", "enabled", "displayName", "summary", "category", "mcpServers")}
                 for p in d.get("installed", []) if not str(p.get("id")).endswith("@builtin")]     # Claude Code's own parts
    have = {p["id"] for p in installed}
    available = [{k: p.get(k) for k in ("pluginId", "name", "description", "marketplaceName", "installCount", "version")}
                 | {"installed": p.get("pluginId") in have}
                 for p in d.get("available", []) if p.get("marketplaceName") not in HIDDEN_MARKETS]
    available.sort(key=lambda p: -(p.get("installCount") or 0))
    return {"installed": installed, "available": available, "marketplaces": marketplaces(),
            "loading": adding.is_alive() or _defaults_once.locked()}      # the first visit: they are being downloaded


def _check_id(pid: str) -> str:
    if not ID_RE.match(pid or ""):
        raise PluginError(400, "bad_id", "a plugin is named name@marketplace")
    return pid


def install(pid: str) -> dict:
    _claude("install", _check_id(pid), "--scope", "user")
    return {"ok": True}


def uninstall(pid: str) -> dict:
    _claude("uninstall", _check_id(pid))
    return {"ok": True}


def enable(pid: str, on: bool) -> dict:
    _claude("enable" if on else "disable", _check_id(pid))
    return {"ok": True}


def add_marketplace(source: str) -> dict:
    source = (source or "").strip().removeprefix("https://github.com/").removesuffix(".git").strip("/") \
        if "github.com/" in (source or "") else (source or "").strip()
    if not SOURCE_RE.match(source):
        raise PluginError(400, "bad_source", "give a GitHub repository (owner/name) or an https:// address")
    _claude("marketplace", "add", source)
    return {"ok": True}


def remove_marketplace(name: str) -> dict:
    if not ID_RE.match(name or "") or "@" in name:
        raise PluginError(400, "bad_id", "unknown marketplace")
    _claude("marketplace", "remove", name)
    return {"ok": True}


def plugin_skill_dirs(kind: str = "skills") -> list[Path]:
    """The skills folders of the installed, enabled plugins (for the harnesses that do not read Claude Code's); `kind`
    "commands": those of their commands."""
    f = config.claude_dir() / "plugins" / "installed_plugins.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        s = json.loads((config.claude_dir() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    enabled = s.get("enabledPlugins") if isinstance(s.get("enabledPlugins"), dict) else {}
    out = []
    for pid, installs in (d.get("plugins") or {}).items():
        if enabled.get(pid) is False:
            continue
        for i in installs if isinstance(installs, list) else []:
            p = Path(str(i.get("installPath") or "")) / kind
            if p.is_dir():
                out.append(p)
    return out


# ---- the import ------------------------------------------------------------------------------
def _home_skills() -> dict[str, Path]:
    out: dict[str, Path] = {}
    for pattern in SKILL_ROOTS:
        for root in sorted(p for p in Path.home().glob(pattern) if p.is_dir()):
            for p in sorted(root.iterdir()):
                if not p.name.startswith(".") and (p / "SKILL.md").is_file():
                    out.setdefault(p.name, p)
    return out


def _skill_files(folder: Path) -> list[tuple[str, Path]]:
    out = []
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder)
        if p.is_file() and not p.is_symlink() and not any(x.startswith(".") or x in SKIPPED for x in rel.parts):
            out.append((rel.as_posix(), p))
    return out


def _home_bundle(skill: str = "") -> dict:
    """What this server's user has, in the shape the Windows app sends: the lists, or the files of one skill."""
    home = Path.home()
    files: dict[str, bytes] = {}
    if skill:
        folder = _home_skills().get(skill)
        files = {f"skills/{skill}/{rel}": p.read_bytes() for rel, p in _skill_files(folder)} if folder else {}
    else:
        for rel, p in (("desktop.json", home / ".config" / "Claude" / "claude_desktop_config.json"),
                       ("codex.toml", home / ".codex" / "config.toml"),
                       ("plugins/installed_plugins.json", home / ".claude" / "plugins" / "installed_plugins.json"),
                       ("plugins/known_marketplaces.json", home / ".claude" / "plugins" / "known_marketplaces.json")):
            if p.is_file():
                files[rel] = p.read_bytes()
        cj = config.read_json(home / ".claude.json", {})
        if isinstance(cj, dict):
            projects = cj.get("projects") if isinstance(cj.get("projects"), dict) else {}
            every = [cj, *(p for p in projects.values() if isinstance(p, dict))]
            servers = {k: v for d in reversed(every) for k, v in (d.get("mcpServers") or {}).items()}
            files["claude.json"] = json.dumps({"mcpServers": servers}).encode()
    return {"from": "server", "files": {k: base64.b64encode(v).decode() for k, v in files.items()}}


def _read(bundle: dict, rel: str) -> Any:
    raw = (bundle.get("files") or {}).get(rel)
    if not raw:
        return None
    try:
        return json.loads(base64.b64decode(raw))
    except ValueError:
        return None


# A path of a Windows PC (C:\\x, D:/x, %APPDATA%), or a server that listens on the computer it was read from
WINDOWS_PATH = re.compile(r"(?:^|[\s\"'=])[A-Za-z]:[\\/]|\\|%\w+%")
LOOPBACK = re.compile(r"\Ahttps?://(?:localhost|127\.\d+\.\d+\.\d+|\[::1\])(?:[:/]|\Z)", re.I)


def _codex_servers(bundle: dict) -> dict[str, dict]:
    """Codex's [mcp_servers] in Claude Code's words; the ones turned off there are left out."""
    raw = (bundle.get("files") or {}).get("codex.toml")
    try:
        servers = tomllib.loads(base64.b64decode(raw).decode("utf-8")).get("mcp_servers") if raw else {}
    except ValueError:                                                   # not TOML, not UTF-8, not base64
        return {}
    out = {}
    for name, s in servers.items() if isinstance(servers, dict) else []:
        if not isinstance(s, dict) or s.get("enabled") is False:
            continue
        headers = {**(s.get("http_headers") or {}), **{k: f"${{{v}}}" for k, v in (s.get("env_http_headers") or {}).items()}}
        if s.get("bearer_token_env_var"):
            headers["Authorization"] = f"Bearer ${{{s['bearer_token_env_var']}}}"
        out[name] = {"url": s["url"], "headers": headers} if s.get("url") else \
            {"command": s.get("command"), "args": s.get("args") or [], "env": s.get("env") or {}}
    return out


def _mcp_items(bundle: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    here = bundle.get("from") == "server"
    for origin, servers in (("Claude Code", (_read(bundle, "claude.json") or {}).get("mcpServers")),
                            ("Claude desktop", (_read(bundle, "desktop.json") or {}).get("mcpServers")),
                            ("Codex", _codex_servers(bundle))):
        for name, cfg in servers.items() if isinstance(servers, dict) else []:
            if not isinstance(cfg, dict) or name in out:
                continue
            cfg = dict(cfg)
            # `cmd /c npx ...` (Windows): the command itself
            if str(cfg.get("command", "")).lower() in ("cmd", "cmd.exe") and len(cfg.get("args") or []) >= 2 \
                    and str(cfg["args"][0]).lower() == "/c":
                cfg["command"], cfg["args"] = cfg["args"][1], cfg["args"][2:]
            target = str(cfg.get("url") or " ".join([str(cfg.get("command") or ""), *map(str, cfg.get("args") or [])]))
            local_only = not here and bool((LOOPBACK if cfg.get("url") else WINDOWS_PATH).search(target))
            out[name] = {"name": name, "origin": origin, "target": target[:200], "config": cfg,
                         "works_here": not local_only}
    return out


def _market_items(bundle: dict) -> dict[str, dict]:
    out = {}
    for name, m in (_read(bundle, "plugins/known_marketplaces.json") or {}).items():
        src = (m or {}).get("source") or {}
        src = src if isinstance(src, dict) else m
        source = src.get("repo") or src.get("url") or ""
        out[name] = {"name": name, "source": source, "works_here": bool(source) and src.get("source") != "directory"}
    return out


def _plugin_items(bundle: dict) -> dict[str, dict]:
    d = _read(bundle, "plugins/installed_plugins.json") or {}
    return {pid: {"id": pid} for pid in (d.get("plugins") or {}) if ID_RE.match(pid) and "@" in pid
            and pid.split("@")[1] not in HIDDEN_MARKETS}


def preview(bundle: dict | None) -> dict:
    """What can be imported, and what is already here. `skills`: this server's (the app lists the PC's itself)."""
    skills = [] if bundle else sorted(_home_skills())
    bundle = bundle or _home_bundle()
    from . import mcp
    try:
        have_mcp = {s["name"] for s in mcp.servers()}
    except Exception:  # noqa: BLE001
        have_mcp = set()
    markets, plugins = _market_items(bundle), _plugin_items(bundle)
    have_markets, have_plugins, why = set(), set(), ""
    if markets or plugins:
        try:
            have_markets = {m.get("name") for m in marketplaces()}
            listed = _json("list", "--json")
            have_plugins = {p.get("id") for p in (listed.get("installed", []) if isinstance(listed, dict) else listed or [])}   # a list without --available
        except PluginError as e:
            why = e.message                                  # no Claude Code here: its plugins cannot be installed
    return {
        "mcp": [{**{k: v for k, v in i.items() if k != "config"}, "exists": n in have_mcp} for n, i in _mcp_items(bundle).items()],
        "skills": [{"name": n} for n in skills],
        "marketplaces": [{**i, "exists": n in have_markets} for n, i in markets.items()],
        "plugins": [{**i, "exists": pid in have_plugins,
                     "works_here": markets.get(pid.split("@")[1], {}).get("works_here", pid.split("@")[1] in have_markets)}
                    for pid, i in plugins.items()],
        "no_plugins": why,
    }


def _secret_to_vault(server: str, key: str, value: str) -> str:
    """A literal value of an MCP env / header: into the vault, the configuration keeps ${NAME}."""
    from .engines import claude_mcp
    if claude_mcp._only_refs(value) or not (claude_mcp._has_literal(value) or claude_mcp.SECRET_NAME_RE.search(key)):
        return value
    name = re.sub(r"[^A-Z0-9_]", "_", f"MCP_{server}_{key}".upper())[:60]
    vault.put(name, value, expose=True, note=f"imported with the MCP server {server}")
    return "${" + name + "}"


def _marks(files: dict[str, bytes]) -> str:
    return hashlib.sha256(json.dumps({k: hashlib.sha256(v).hexdigest() for k, v in sorted(files.items())}).encode()).hexdigest()


def _write_skill(bundle: dict, name: str) -> str:
    """"added", "updated", "same", "kept" (another one of that name, or changed here since) or "reserved"."""
    files: dict[str, bytes] = {}
    for rel, raw in (bundle.get("files") or {}).items():
        parts = PurePosixPath(rel).parts
        if len(parts) < 3 or parts[0] != "skills" or parts[1] != name \
                or any(p in ("..", ".") or "\\" in p or ":" in p or "\0" in p for p in parts):
            continue
        files["/".join(parts[2:])] = base64.b64decode(raw)
    if not ID_RE.match(name) or "@" in name or "SKILL.md" not in files:
        raise PluginError(400, "bad_skill", "no SKILL.md in it")
    if sum(map(len, files.values())) > SKILL_BYTES_MAX:
        raise PluginError(413, "too_big", f"more than {SKILL_BYTES_MAX // 1024 // 1024} MB")
    if KEPT_BY_CLAUDE.encode() in files.get("LICENSE.txt", b""):
        return "reserved"
    dest, memo = config.claude_dir() / "skills" / name, config.STATE / "imported-skills.json"
    new = _marks(files)
    have = {rel: p.read_bytes() for rel, p in _skill_files(dest)} if dest.exists() else None
    if have is not None and _marks(have) == new:
        return "same"
    marks = config.read_json(memo, {})
    marks = marks if isinstance(marks, dict) else {}
    if have is not None and marks.get(name) not in (_marks(have), "writing"):
        return "kept"
    config.write_json(memo, {**marks, name: "writing"})            # cut short here: the next import finishes it
    for rel in set(have or {}) - set(files):
        (dest / rel).unlink()
    for rel, data in files.items():
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        (dest / rel).write_bytes(data)
    config.write_json(memo, {**marks, name: new})
    return "updated" if have is not None else "added"


_one_import = threading.Lock()                       # two pages importing at once: one thing at a time


def add_one(bundle: dict | None, kind: str, name: str) -> str:
    """Imports one thing: what _write_skill says, or "added" / "same" for the others."""
    with _one_import:
        bundle = bundle or _home_bundle(name if kind == "skills" else "")
        if kind == "skills":
            return _write_skill(bundle, name)
        item = {"mcp": _mcp_items, "marketplaces": _market_items, "plugins": _plugin_items}.get(kind, dict)(bundle).get(name)
        if not item or item.get("works_here") is False:
            raise PluginError(404, "not_found", f"{name}: nothing to import")
        if kind == "marketplaces":
            add_marketplace(item["source"])
        elif kind == "plugins":
            install(name)
        else:
            return _add_server(name, item["config"])
        return "added"


def _add_server(name: str, cfg: dict) -> str:
    from . import mcp
    if any(s["name"] == name and s["scope"] == "user" for s in mcp.servers()):
        return "same"                                # before the vault: a second import never rewrites its secret
    mcp.add(name, {"type": cfg.get("type") or ("stdio" if cfg.get("command") else "http"), "url": cfg.get("url"),
                   "command": cfg.get("command"), "args": [str(a) for a in cfg.get("args") or []],
                   "headers": {k: _secret_to_vault(name, k, str(v)) for k, v in (cfg.get("headers") or {}).items()},
                   "env": {k: _secret_to_vault(name, k, str(v)) for k, v in (cfg.get("env") or {}).items()}}, None)
    return "added"


def check_bundle(bundle: Any) -> dict:
    """A bundle sent by the page: only the expected names, sizes bounded."""
    if not isinstance(bundle, dict) or not isinstance(bundle.get("files"), dict):
        raise PluginError(400, "bad_bundle", "nothing to import")
    files = {}
    total = 0
    for rel, raw in bundle["files"].items():
        if not isinstance(rel, str) or not isinstance(raw, str):
            continue
        ok = rel in ("claude.json", "desktop.json", "codex.toml", "plugins/installed_plugins.json", "plugins/known_marketplaces.json") \
            or (rel.startswith("skills/") and ".." not in PurePosixPath(rel).parts and not rel.startswith("skills//"))
        total += len(raw)
        if total > 2 * SKILL_BYTES_MAX or len(files) >= SKILL_FILES_MAX:
            raise PluginError(413, "too_big", "too many files to import at once")
        if ok:
            files[rel] = raw
    return {"from": "pc", "files": files}
