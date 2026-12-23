"""Kokpit Hub plugins, skills and the import from Claude Code.

Plugins are Claude Code's own (`claude plugin ...`, run with Harness's Claude Code folder): the same marketplaces,
the same format (skills, commands, agents, hooks, MCP servers), installed for every Work session. The skills of the
installed plugins are also given to the other harnesses (engines/skills.folders -> plugin_skill_dirs).

The import reads what Claude Code (CLI or desktop) keeps on a computer and adds the parts picked:
  mcp            `~/.claude.json` "mcpServers" and the desktop app's `claude_desktop_config.json`
  skills         `~/.claude/skills/<name>/...`
  marketplaces   `~/.claude/plugins/known_marketplaces.json` (GitHub or git sources; a folder of that computer cannot be)
  plugins        `~/.claude/plugins/installed_plugins.json`
Source "server": this server's own user (the Ubuntu machine); source "bundle": the files the Windows app read on the
PC (apps/windows: op `claude`), sent by the page. Nothing is overwritten: a skill of the same name is kept, the
imported one is written as `<name>-imported`; a literal secret in an MCP server goes to the vault.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import threading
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
SKILL_FILES_MAX, SKILL_BYTES_MAX = 4000, 20 * 1024 * 1024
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
def _home_bundle() -> dict:
    """What Claude Code keeps for this server's user, in the shape the Windows app sends."""
    home = Path.home()
    files: dict[str, str] = {}

    def add(rel: str, p: Path) -> None:
        try:
            if p.is_file() and not p.is_symlink() and p.stat().st_size <= 2 * 1024 * 1024:
                files[rel] = base64.b64encode(p.read_bytes()).decode()
        except OSError:
            pass
    try:
        cj = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
        files["claude.json"] = base64.b64encode(json.dumps({"mcpServers": cj.get("mcpServers") or {}}).encode()).decode()
    except (OSError, ValueError):
        pass
    add("desktop.json", home / ".config" / "Claude" / "claude_desktop_config.json")
    add("plugins/installed_plugins.json", home / ".claude" / "plugins" / "installed_plugins.json")
    add("plugins/known_marketplaces.json", home / ".claude" / "plugins" / "known_marketplaces.json")
    skills = home / ".claude" / "skills"
    n = 0
    for p in sorted(skills.rglob("*")) if skills.is_dir() else []:
        if n >= SKILL_FILES_MAX:
            break
        if p.is_file() and not any(x.startswith(".") or x in ("node_modules", "__pycache__") for x in p.relative_to(skills).parts):
            add(f"skills/{p.relative_to(skills).as_posix()}", p)
            n += 1
    return {"from": "server", "files": files}


def _read(bundle: dict, rel: str) -> Any:
    raw = (bundle.get("files") or {}).get(rel)
    if not raw:
        return None
    try:
        return json.loads(base64.b64decode(raw))
    except ValueError:
        return None


WINDOWS_PATH = re.compile(r"^[A-Za-z]:[\\/]|\\")


def _mcp_items(bundle: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for rel, origin in (("claude.json", "Claude Code"), ("desktop.json", "Claude desktop")):
        servers = (_read(bundle, rel) or {}).get("mcpServers") or {}
        for name, cfg in servers.items() if isinstance(servers, dict) else []:
            if not isinstance(cfg, dict) or name in out:
                continue
            cfg = dict(cfg)
            # `cmd /c npx ...` (Windows): the command itself
            if str(cfg.get("command", "")).lower() in ("cmd", "cmd.exe") and len(cfg.get("args") or []) >= 2 \
                    and str(cfg["args"][0]).lower() == "/c":
                cfg["command"], cfg["args"] = cfg["args"][1], cfg["args"][2:]
            target = cfg.get("url") or " ".join([str(cfg.get("command") or ""), *map(str, cfg.get("args") or [])])
            local_only = bool(cfg.get("command")) and bool(WINDOWS_PATH.search(" ".join([str(cfg.get("command")), *map(str, cfg.get("args") or [])])))
            out[name] = {"name": name, "origin": origin, "target": target[:200], "config": cfg,
                         "works_here": not local_only}
    return out


def _skill_items(bundle: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for rel in (bundle.get("files") or {}):
        parts = PurePosixPath(rel).parts
        if len(parts) >= 3 and parts[0] == "skills" and ".." not in parts:
            out.setdefault(parts[1], {"name": parts[1], "files": 0, "description": ""})["files"] += 1
            if parts[2] == "SKILL.md" and len(parts) == 3:
                from .skills import _front
                try:
                    out[parts[1]]["description"] = (_front(base64.b64decode(bundle["files"][rel]).decode("utf-8", "replace"))
                                                    .get("description") or "")[:300]
                except ValueError:
                    pass
    return {k: v for k, v in out.items() if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", k)}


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
    """What can be imported, and what is already here."""
    bundle = bundle or _home_bundle()
    from . import mcp
    try:
        have_mcp = {s["name"] for s in mcp.servers()}
    except Exception:  # noqa: BLE001
        have_mcp = set()
    have_skills = {p.name for p in (config.claude_dir() / "skills").iterdir()} if (config.claude_dir() / "skills").is_dir() else set()
    try:
        have_markets = {m.get("name") for m in marketplaces()}
        listed = _json("list", "--json")
        have_plugins = {p.get("id") for p in (listed.get("installed", []) if isinstance(listed, dict) else [])}
    except PluginError:
        have_markets, have_plugins = set(), set()
    markets = _market_items(bundle)
    return {
        "from": bundle.get("from", "pc"),
        "mcp": [{**{k: v for k, v in i.items() if k != "config"}, "exists": n in have_mcp} for n, i in _mcp_items(bundle).items()],
        "skills": [{**i, "exists": n in have_skills} for n, i in _skill_items(bundle).items()],
        "marketplaces": [{**i, "exists": n in have_markets} for n, i in markets.items()],
        "plugins": [{**i, "exists": pid in have_plugins,
                     "works_here": markets.get(pid.split("@")[1], {}).get("works_here", pid.split("@")[1] in have_markets)}
                    for pid, i in _plugin_items(bundle).items()],
    }


def _secret_to_vault(server: str, key: str, value: str) -> str:
    """A literal value of an MCP env / header: into the vault, the configuration keeps ${NAME}."""
    from .engines import claude_mcp
    if claude_mcp._only_refs(value) or not (claude_mcp._has_literal(value) or claude_mcp.SECRET_NAME_RE.search(key)):
        return value
    name = re.sub(r"[^A-Z0-9_]", "_", f"MCP_{server}_{key}".upper())[:60]
    vault.put(name, value, expose=True, note=f"imported with the MCP server {server}")
    return "${" + name + "}"


def _write_skill(bundle: dict, name: str) -> str:
    root = config.claude_dir() / "skills"
    dest = root / name
    if dest.exists():
        dest = root / f"{name}-imported"
        if dest.exists():
            return "exists"
    total = 0
    for rel, raw in (bundle.get("files") or {}).items():
        parts = PurePosixPath(rel).parts
        if len(parts) < 3 or parts[0] != "skills" or parts[1] != name or ".." in parts \
                or any(p.startswith("/") or "\\" in p or ":" in p for p in parts):
            continue
        try:
            data = base64.b64decode(raw, validate=True)
        except ValueError:
            continue
        total += len(data)
        if total > SKILL_BYTES_MAX:
            break
        f = dest.joinpath(*parts[2:])
        if not f.resolve().is_relative_to(dest.resolve()):
            continue
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    return dest.name


def apply(bundle: dict | None, pick: dict) -> dict:
    """Imports the items picked: {mcp: [names], skills: [names], marketplaces: [names], plugins: [ids]}."""
    bundle = bundle or _home_bundle()
    from . import mcp
    done: dict[str, list] = {"mcp": [], "skills": [], "marketplaces": [], "plugins": [], "errors": []}
    servers = _mcp_items(bundle)
    for name in pick.get("mcp") or []:
        item = servers.get(name)
        if not item:
            continue
        cfg = item["config"]
        try:
            spec = {"type": cfg.get("type") or ("stdio" if cfg.get("command") else "http"), "url": cfg.get("url"),
                    "command": cfg.get("command"), "args": [str(a) for a in cfg.get("args") or []],
                    "headers": {k: _secret_to_vault(name, k, str(v)) for k, v in (cfg.get("headers") or {}).items()},
                    "env": {k: _secret_to_vault(name, k, str(v)) for k, v in (cfg.get("env") or {}).items()}}
            mcp.add(name, spec, None)
            done["mcp"].append(name)
        except Exception as e:  # noqa: BLE001 - one server that fails does not stop the others
            done["errors"].append(f"{name}: {getattr(e, 'message', None) or e}")
    skills = _skill_items(bundle)
    for name in pick.get("skills") or []:
        if name in skills:
            done["skills"].append(_write_skill(bundle, name))
    markets = _market_items(bundle)
    for name in pick.get("marketplaces") or []:
        m = markets.get(name)
        if m and m["works_here"]:
            try:
                add_marketplace(m["source"])
                done["marketplaces"].append(name)
            except PluginError as e:
                done["errors"].append(f"{name}: {e.message}")
    for pid in pick.get("plugins") or []:
        try:
            install(pid)
            done["plugins"].append(pid)
        except PluginError as e:
            done["errors"].append(f"{pid}: {e.message}")
    return done


def check_bundle(bundle: Any) -> dict:
    """A bundle sent by the page: only the expected names, sizes bounded."""
    if not isinstance(bundle, dict) or not isinstance(bundle.get("files"), dict):
        raise PluginError(400, "bad_bundle", "nothing to import")
    files = {}
    total = 0
    for rel, raw in bundle["files"].items():
        if not isinstance(rel, str) or not isinstance(raw, str):
            continue
        ok = rel in ("claude.json", "desktop.json", "plugins/installed_plugins.json", "plugins/known_marketplaces.json") \
            or (rel.startswith("skills/") and ".." not in PurePosixPath(rel).parts and not rel.startswith("skills//"))
        total += len(raw)
        if ok and total <= 4 * SKILL_BYTES_MAX and len(files) < SKILL_FILES_MAX + 4:
            files[rel] = raw
    return {"from": "pc", "files": files}
