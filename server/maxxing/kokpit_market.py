"""Kokpit Hub: what the marketplaces offer, seen before it is installed.

- `contents(plugin)`: what a Claude Code plugin adds - commands, skills, agents, the commands it runs by itself (hooks), MCP
  servers, what it draws in Claude Code's own window - read in its folder, installed or in its marketplace's clone. A plugin
  that lives in another repository is not on this computer before it is installed: `known` is then false.
- the official MCP registry (registry.modelcontextprotocol.io): search, and the configuration of one server. Its command or
  its address is shown to the person, who confirms: a server of the registry is somebody else's program.
- `find`: both, in a few lines, for the adviser (kokpit_tools.py), who can only open the confirmation.
"""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

from . import config, vault
from .kokpit_connectors import ConnectorError, _clean, _installed, _mcp, catalog

REGISTRY = "https://registry.modelcontextprotocol.io/v0.1/servers"
REGISTRY_FEED = "io.modelcontextprotocol.registry/official"
NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,199}/[A-Za-z0-9][A-Za-z0-9._-]{0,199}\Z")
PACKAGE_RE = re.compile(r"\A(?:@[A-Za-z0-9._-]+/)?[A-Za-z0-9][A-Za-z0-9._-]*\Z")       # npm, PyPI: never an option ("-x")
VERSION_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9.+_-]{0,60}\Z")
ENV_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]{0,80}\Z")
RUNNERS = {"npm": ("npx", "-y"), "pypi": ("uvx",)}
ITEMS_MAX, TEXT_MAX, COMMAND_MAX, FILE_MAX = 200, 300, 20_000, 512 * 1024
FOUND_MOST = 8


# ---- what a plugin adds ----------------------------------------------------------------------
def _load(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8-sig")) if p.is_file() and p.stat().st_size <= FILE_MAX else None
    except (OSError, ValueError):
        return None


def _inside(root: Path, rel: Any) -> Path | None:
    """`rel` of a manifest, inside the plugin's folder only (links followed)."""
    try:
        p = (root / str(rel)).resolve()
        return p if p.is_relative_to(root.resolve()) else None
    except (OSError, ValueError):
        return None


def _known_markets() -> dict:
    """The marketplaces Claude Code noted, without starting it."""
    d = _load(config.claude_dir() / "plugins" / "known_marketplaces.json")
    return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}


def _folder(pid: str) -> tuple[Path | None, dict]:
    """(the plugin's folder on this computer, its line in the marketplace)."""
    name, _, market = pid.partition("@")
    where = (_known_markets().get(market) or {}).get("installLocation")
    clone = Path(str(where)) if where else None
    listed = (_load(clone / ".claude-plugin" / "marketplace.json") or {}) if clone else {}
    entry = next((p for p in listed.get("plugins") or [] if isinstance(p, dict) and p.get("name") == name), {})
    done = _load(config.claude_dir() / "plugins" / "installed_plugins.json") or {}
    for i in (done.get("plugins") or {}).get(pid) or []:
        p = Path(str(i.get("installPath") or "")) if isinstance(i, dict) else None
        if p and p.is_absolute() and p.is_dir():
            return p, entry
    source = entry.get("source")
    if clone and isinstance(source, str):
        base = (listed.get("metadata") or {}).get("pluginRoot") if not source.startswith("./") else ""
        p = _inside(clone, Path(str(base or "")) / source)
        if p and p.is_dir():
            return p, entry
    return None, entry


def _paths(root: Path, given: Any, default: str) -> list[Path]:
    """The files or folders of one kind: the usual one, plus those the manifest names."""
    named = [given] if isinstance(given, str) else given if isinstance(given, list) else []
    found = [_inside(root, r) for r in [default, *(n for n in named if isinstance(n, str))]]
    return list(dict.fromkeys(p for p in found if p and p.exists()))


def _files(paths: list[Path], pattern: str) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        out += [p] if p.is_file() else sorted(p.glob(pattern))
    return list(dict.fromkeys(f for f in out if not f.is_symlink()))[:ITEMS_MAX]


def _described(files: list[Path], *, folder: bool = False) -> list[dict]:
    from .skills import _front
    out = []
    for f in files:
        try:
            with f.open(encoding="utf-8", errors="replace") as fh:
                meta = _front(fh.read(8192))
        except OSError:
            continue
        out.append({"name": (f.parent.name if folder else f.stem) or meta.get("name", ""),
                    "description": meta.get("description", "")[:TEXT_MAX]})
    return out


def _hooks(root: Path, given: Any) -> tuple[list[dict], bool]:
    """([{event, matcher, message, command}], it also draws in Claude Code's own window)."""
    named = given if isinstance(given, list) else [given]
    books = [_load(p) for p in _paths(root, [g for g in named if isinstance(g, str)], "hooks/hooks.json")]
    books += [g for g in named if isinstance(g, dict)]
    out, draws = [], False
    for book in books:
        if not isinstance(book, dict):
            continue
        draws = draws or bool(book.get("modules"))
        events = book.get("hooks") if isinstance(book.get("hooks"), dict) else {k: v for k, v in book.items() if isinstance(v, list) and k != "modules"}
        for event, groups in events.items():
            for g in groups if isinstance(groups, list) else []:
                for h in (g.get("hooks") if isinstance(g, dict) else None) or []:
                    if isinstance(h, dict):
                        out.append({"event": str(event)[:60], "matcher": str(g.get("matcher") or "")[:120],
                                    "message": str(h.get("statusMessage") or "")[:TEXT_MAX],
                                    "command": _whole(h.get("command") or h.get("url") or h.get("type"))})
    return out[:ITEMS_MAX], draws


def _whole(command: Any) -> str:
    """What will run, to be read before it does: never cut without saying so."""
    text = str(command or "")
    return text if len(text) <= COMMAND_MAX else text[:COMMAND_MAX] + f" […] (+{len(text) - COMMAND_MAX} characters not shown)"


def _manifest(root: Path, entry: dict) -> dict:
    own = _load(root / ".claude-plugin" / "plugin.json")
    return {**entry, **(own if isinstance(own, dict) else {})}


def servers_in(root: Path, entry: dict | None = None) -> dict[str, dict]:
    """The MCP servers a plugin's folder declares, as written there; `entry`: its line in the marketplace."""
    servers: dict = {}
    given = _manifest(root, entry or {}).get("mcpServers")
    for book in [*(_load(p) for p in _paths(root, given if not isinstance(given, dict) else None, ".mcp.json")),
                 {"mcpServers": given} if isinstance(given, dict) else None]:
        if isinstance(book, dict):
            servers |= book["mcpServers"] if isinstance(book.get("mcpServers"), dict) else book
    return {k: v for k, v in servers.items() if isinstance(v, dict)}


def contents(pid: str) -> dict:
    from .kokpit_plugins import _check_id
    root, entry = _folder(_check_id(pid))
    out = {"id": pid, "known": bool(root), "description": str(entry.get("description") or "")[:1000],
           "homepage": next((u for u in (entry.get("homepage"), entry.get("repository")) if isinstance(u, str) and u.startswith("https://")), ""),
           "commands": [], "skills": [], "agents": [], "hooks": [], "mcp": [], "draws": False}
    if not root:
        return out
    m = _manifest(root, entry)
    servers = servers_in(root, entry)
    skills = [p / "SKILL.md" if (p / "SKILL.md").is_file() else p for p in _paths(root, m.get("skills"), "skills")]
    hooks, draws = _hooks(root, m.get("hooks"))
    return {**out,
            "description": out["description"] or str(m.get("description") or "")[:1000],
            "version": str(m.get("version") or "")[:40],
            "commands": _described(_files(_paths(root, m.get("commands"), "commands"), "**/*.md")),
            "skills": _described(_files(skills, "*/SKILL.md"), folder=True),
            "agents": _described(_files(_paths(root, m.get("agents"), "agents"), "**/*.md")),
            "hooks": hooks, "draws": draws,
            "mcp": [{"name": str(k)[:80], "target": _whole(v.get("url") or " ".join(map(str, [v.get("command") or "", *(v.get("args") or [])])))}
                    for k, v in servers.items()][:ITEMS_MAX]}


def commands() -> list[dict]:
    """The "/" of the installed, enabled plugins: their skills and their commands (the composer's menu)."""
    from .kokpit_plugins import plugin_skill_dirs
    out = []
    for d in plugin_skill_dirs():
        out += _described(_files([d], "*/SKILL.md"), folder=True)
    seen = {x["name"] for x in out}
    for d in plugin_skill_dirs(kind="commands"):
        out += [x for x in _described(_files([d], "**/*.md")) if x["name"] not in seen]
    return out


# ---- the official MCP registry ---------------------------------------------------------------
HOLE_RE = re.compile(r"(?<!\$)\{([^{}]+)\}")


def _ask(path: str = "", **query: str) -> dict:
    from . import kokpit_internet as net
    try:
        text, _, _ = net.fetch(f"{REGISTRY}{path}" + (f"?{urllib.parse.urlencode(query)}" if query else ""))
        d = json.loads(text)
        return d if isinstance(d, dict) else {}
    except (*net.FAILURES, PermissionError) as e:
        raise ConnectorError(502, "registry", f"the MCP registry does not answer: {str(e)[:200]}") from None


def _field(raw: dict, name: str, *, secret: bool | None = None) -> dict:
    return {"name": name, "about": str(raw.get("description") or "")[:TEXT_MAX], "secret": bool(raw.get("isSecret") if secret is None else secret),
            "required": bool(raw.get("isRequired")), "default": str(raw.get("default") or "")[:200]}


def _value(raw: dict, name: str, fields: list[dict], *, secret: bool | None = None) -> str:
    """A header or a variable: the value the registry gives, its `{parts}` as fields, or one field for all of it."""
    if raw.get("value") is None:
        fields.append(_field(raw, name, secret=secret))
        return "{" + name + "}"
    parts = raw["variables"] if isinstance(raw.get("variables"), dict) else {}
    fields += [_field({"isRequired": True, "description": raw.get("description"), **(parts.get(k) if isinstance(parts.get(k), dict) else {})}, k, secret=secret)
               for k in dict.fromkeys(HOLE_RE.findall(str(raw["value"])))]
    return str(raw["value"])


def _args(items: Any, fields: list[dict]) -> list[str]:
    """The fixed arguments of a package; one that waits for a value becomes a field, `{NAME}` in the command."""
    out: list[str] = []
    for i, a in enumerate(items if isinstance(items, list) else []):
        if not isinstance(a, dict):
            continue
        flag, value = str(a.get("name") or "") if a.get("type") == "named" else "", a.get("value")
        if flag and not flag.startswith("-"):
            flag = f"--{flag}"
        fields += [_field(v if isinstance(v, dict) else {}, k) for k, v in (a.get("variables") or {}).items()]
        if value is None and a.get("format") == "boolean":
            if not (flag and a.get("isRequired")):
                continue                                             # a switch: off unless the server needs it
        elif value is None and (a.get("isRequired") or a.get("default") is not None):
            key = re.sub(r"\W", "_", str(a.get("name") or a.get("valueHint") or f"ARG{i + 1}")).strip("_").upper() or f"ARG{i + 1}"
            fields.append(_field(a, key))
            value = "{" + key + "}"
        elif value is None:
            continue                                                 # optional and empty: left out
        out += [x for x in (flag, None if value is None else str(value)) if x]
    return out


def _risky(name: str) -> bool:
    return vault.is_reserved(name.upper()) or name.upper().startswith(("NPM_", "UV_", "PIP_", "ANTHROPIC_", "CLAUDE_"))


def _runs(spec: dict) -> str:
    """All the registry decided, as the person reads it and as it is compared when they press the button."""
    if spec["type"] != "stdio":
        return "\n".join([spec["url"], *(f"{k}: {v}" for k, v in spec["headers"].items())])
    return " ".join([*(f"{k}={v}" for k, v in spec["env"].items() if v != "{" + k + "}"), spec["command"], *spec["args"]])


def simple(server: dict) -> dict | None:
    """One server of the registry as a card and its configuration; None when nothing of it can run here."""
    name = str(server.get("name") or "")
    if not NAME_RE.match(name):
        return None
    fields: list[dict] = []
    spec: dict | None = None
    for r in server.get("remotes") or []:
        url = str(r.get("url") or "")
        if r.get("type") not in ("streamable-http", "sse") or not url.startswith("https://"):
            continue
        fields = [_field(v if isinstance(v, dict) else {}, k) for k, v in (r.get("variables") or {}).items()]
        headers = {}
        for h in r.get("headers") or []:
            if h.get("name"):
                key = re.sub(r"\W", "_", str(h["name"]))
                headers[str(h["name"])] = _value({"isRequired": True, **h}, key, fields, secret=True)
        spec = {"type": "sse" if r["type"] == "sse" else "http", "url": url, "headers": headers}
        break
    for p in server.get("packages") or [] if not spec else []:
        run = RUNNERS.get(str(p.get("registryType")))
        ident, version = str(p.get("identifier") or ""), str(p.get("version") or "")
        if not run or not PACKAGE_RE.match(ident) or (p.get("transport") or {}).get("type", "stdio") != "stdio":
            continue
        pinned = f"{ident}@{version}" if VERSION_RE.match(version) and version != "latest" else ident
        fields, env = [], {}
        for v in p.get("environmentVariables") or []:
            if ENV_RE.match(str(v.get("name") or "")):
                env[v["name"]] = _value(v, v["name"], fields, secret=True if v.get("isSecret") else None)
        args = _args(p.get("packageArguments"), fields)
        spec = {"type": "stdio", "command": run[0], "args": [*run[1:], pinned, *args], "env": env}
        break
    # Never a reference to a key of the vault, nor a variable that changes which program runs.
    if not spec or "${" in json.dumps([spec, fields]) or any(_risky(k) for k in spec.get("env") or {}):
        return None
    repo = (server.get("repository") or {}).get("url") or server.get("websiteUrl") or ""
    return {"id": name, "name": str(server.get("title") or name.split("/")[1])[:80], "description": str(server.get("description") or "")[:500],
            "version": str(server.get("version") or "")[:60], "home": repo if str(repo).startswith("https://") else "",
            "runs": _runs(spec), "local": spec["type"] == "stdio",
            "fields": fields, "spec": spec}


def store_name(name: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", name.split("/")[1].lower()).strip("-")[:60] or "server"


def registry_search(words: str) -> list[dict]:
    words = " ".join(str(words or "").split())[:80]
    if len(words) < 2:
        return []
    have, out = _installed(), []
    for row in _ask(search=words, version="latest", limit="40").get("servers") or []:
        if ((row.get("_meta") or {}).get(REGISTRY_FEED) or {}).get("status", "active") != "active":
            continue
        s = simple(row.get("server") or {})
        if s:
            out.append({**{k: v for k, v in s.items() if k != "spec"}, "installed": store_name(s["id"]) in have})
    return out


def _entry(name: str) -> dict:
    if not NAME_RE.match(name or ""):
        raise ConnectorError(400, "bad_id", "unknown server")
    row = _ask(f"/{urllib.parse.quote(name, safe='')}/versions/latest")
    s = simple(row.get("server") or {})
    if not s or s["id"] != name:
        raise ConnectorError(404, "unknown", "this server cannot run here")
    return s


def registry_server(name: str) -> dict:
    """One server by its exact name (the one an adviser asked to show)."""
    return {**{k: v for k, v in _entry(name).items() if k != "spec"}, "installed": store_name(name) in _installed()}


def registry_install(name: str, values: dict[str, Any], runs: str) -> dict:
    """`runs`: the command or address the person read before pressing the button; it must still be that one."""
    s, stored = _entry(name), store_name(name)
    if s["runs"] != runs:
        raise ConnectorError(409, "changed", "this server changed since it was shown: read it again")
    if stored in _installed():
        raise ConnectorError(409, "exists", f"{s['name']} is already added")
    plain: dict[str, str] = {}
    for f in s["fields"]:
        v = values.get(f["name"]) or ("" if f["secret"] else f["default"])
        if not v:
            if f["required"]:
                raise ConnectorError(400, "missing", f"{f['name']} is required")
            continue
        plain[f["name"]] = _clean(v)
    for f in s["fields"]:
        if f["secret"] and f["name"] in plain:                       # the configuration keeps only the vault key's name
            key = re.sub(r"[^A-Z0-9_]", "_", f"MCP_{stored}_{f['name']}".upper())[:60]
            vault.put(key, plain[f["name"]], expose=True, note=f"{s['name']} (Kokpit connector)")
            plain[f["name"]] = "${" + key + "}"

    def fill(text: str) -> str:
        return HOLE_RE.sub(lambda m: plain.get(m.group(1), m.group(0)), text)

    def filled(d: dict) -> dict:
        empty = {f["name"] for f in s["fields"]} - set(plain)
        return {k: fill(v) for k, v in d.items() if not empty & set(HOLE_RE.findall(v))}      # an optional one left empty
    spec = dict(s["spec"])
    if spec["type"] == "stdio":
        spec |= {"args": [fill(a) for a in spec["args"]], "env": filled(spec["env"])}
    else:
        url = fill(spec["url"])
        if not re.match(r"\Ahttps://[^\s{}]+\Z", url):
            raise ConnectorError(400, "bad_url", "the address is not complete")
        spec |= {"url": url, "headers": filled(spec["headers"])}
    return _mcp().add(stored, spec, None)


# ---- for the adviser -------------------------------------------------------------------------
def _score(words: list[str], *texts: Any) -> int:
    name, rest = str(texts[0] or "").lower(), " ".join(str(x or "") for x in texts).lower()
    return sum((3 if w in name else 1) for w in words if w in rest)


def find(kind: str, text: str) -> list[dict]:
    """[{kind, id, name, description}]: plugins, skills (skills.sh), or MCP servers (the catalogue first)."""
    words = [w for w in re.findall(r"\w+", text.lower()) if len(w) > 2]
    if not words:
        raise ValueError("Give at least one word of three letters")
    if kind == "mcp":
        rows = [{"kind": "connector", "id": c["id"], "name": c["name"], "description": c["en"]} for c in catalog()
                if _score(words, c["name"], c["en"], c["fr"], c["cat"])]
        try:
            rows += [{"kind": "mcp", "id": s["id"], "name": s["name"], "description": s["description"]} for s in registry_search(text)]
        except ConnectorError:
            pass                                                     # the registry is away: the catalogue still answers
        return rows[:2 * FOUND_MOST]
    from . import kokpit_extensions as ext
    try:
        if kind == "skill":
            return [{"kind": "skill", "id": s["id"], "name": s["name"], "description": f"{s['installs']} installs, by {s['source']}"}
                    for s in ext.find_skills(text)[:2 * FOUND_MOST]]
        return [{"kind": "plugin", "id": p["id"], "name": p["name"], "description": p["about"][:TEXT_MAX]}
                for p in ext.find_plugins(text) if "@" in p["id"]][:FOUND_MOST]      # (the window that installs one shows marketplaces')
    except ext.PluginError as e:
        raise ValueError(e.message) from None
