"""Kokpit Hub: plugins, skills and MCP servers installed because the person asked for it in a conversation ("download
Ponytail", "find a skill for PDFs", "use Serena"). `kokpit plugins|skills|mcp` (cmd_kokpit_extensions.py, cmd_mcp.py) and, for
a harness on a computer, extensions_mcp.py. Every harness gets what is installed: kokpit_plugins.py.

- a plugin: `name@marketplace`, a name of the marketplaces, or a GitHub repository that is a marketplace
- a skill: `owner/repository/skill` as skills.sh names it, a GitHub address, or `owner/repository` when it holds only one
- MCP: the catalogue of the Connectors page, then the official registry (kokpit_market.py)

A name that fits several things, or only looks like one, installs nothing: the choices are given, the model asks. What a
repository holds is somebody else's program: it is copied, never run, by the installation of a skill."""
from __future__ import annotations

import base64
import difflib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config, kokpit_market as market, kokpit_plugins as plugins
from .kokpit_plugins import PluginError

SKILLS_API = "https://skills.sh/api/search"
GITHUB_API = "https://api.github.com/search/repositories"
MARKET_FILE = "https://raw.githubusercontent.com/{}/HEAD/.claude-plugin/marketplace.json"
REPO_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}\Z")
CLONE_S, FOUND_MOST, CLOSE = 180, 10, 0.6
KNOWN_OWNERS = {r.partition("/")[0].lower() for r in (*plugins.DEFAULT_MARKETS.values(), *plugins.ON_DEMAND.values())} | {"vercel-labs"}


def _ask(url: str, **query: str) -> dict:
    from . import kokpit_internet as net
    try:
        d = json.loads(net.fetch(url + (f"?{urllib.parse.urlencode(query)}" if query else ""))[0])
        return d if isinstance(d, dict) else {}
    except (*net.FAILURES, PermissionError) as e:
        raise PluginError(502, "offline", f"{urllib.parse.urlsplit(url).hostname} does not answer: {str(e)[:200]}") from None


def _repo(ref: str) -> tuple[str, str, str]:
    """(owner/name, branch, folder) of a GitHub address or of `owner/name[/more]`; ("", "", "") when it is neither."""
    ref = ref.strip().removesuffix("/")
    if m := re.match(r"\A(?:https?://)?(?:www\.)?github\.com/([^/\s]+)/([^/\s#?]+)(?:/(?:tree|blob)/([^/\s]+)(?:/([^\s?#]+))?)?\Z", ref):
        name, branch, folder = f"{m[1]}/{m[2].removesuffix('.git')}", m[3] or "", re.sub(r"(\A|/)SKILL\.md\Z", "", m[4] or "")
    else:
        head = ref.split("/")
        name, branch, folder = "/".join(head[:2]), "", "/".join(head[2:])
    return (name, branch, folder) if REPO_RE.match(name) and ".." not in folder.split("/") else ("", "", "")


def _wanted(what: str) -> bool:
    """In a conversation: the person wrote this full name, or answered after the model had. What the model read (a page, a
    file, the description of a repository) is not enough to install a stranger's program."""
    from .sessions import journal
    sid = os.environ.get("MAXXING_SESSION") or ""
    if not sid:
        return True                                                          # the owner's terminal, or the page
    said = [(e["type"] != "assistant", str(e.get("text") or "").lower()) for e in journal.read(sid, ("mx_user", "mx_voice", "assistant"))
            if not e.get("from") and e.get("kind") in (None, "user")]        # (an agent's or another session's message is not theirs)
    last = max((i for i, (theirs, _) in enumerate(said) if theirs), default=-1)
    return any(what.lower() in text for _, text in said[:last + 1])


ASK = ("{} comes from someone Kokpit does not know. Tell the person its full name, who makes it and what it does, and ask. Install it "
       "once they said yes in their next message.")


# ---- plugins -----------------------------------------------------------------------------------
def _listed() -> list[dict]:
    plugins.ensure_defaults()
    d = plugins._json("list", "--json", "--available")                     # noqa: SLF001
    d = d if isinstance(d, dict) else {}
    have = {str(p.get("id")) for p in d.get("installed") or []}
    return [{"id": str(p.get("pluginId")), "name": str(p.get("name")), "market": str(p.get("marketplaceName")), "about": str(p.get("description") or ""),
             "installs": p.get("installCount") or 0, "installed": p.get("pluginId") in have}
            for p in d.get("available") or [] if p.get("marketplaceName") not in plugins.HIDDEN_MARKETS] \
        + [{"id": pid, "name": pid.partition("@")[0], "market": pid.partition("@")[2], "about": "", "installs": 0, "installed": True}
           for pid in sorted(have) if not pid.endswith("@builtin") and pid not in {p.get("pluginId") for p in d.get("available") or []}]


def _close(word: str, names: list[str]) -> list[str]:
    """Names that sound like it: the word may have been dictated."""
    low = {n.lower(): n for n in names}
    return [low[n] for n in difflib.get_close_matches(word.lower(), low, n=5, cutoff=CLOSE)]


def find_plugins(words: str) -> list[dict]:
    """The marketplaces first (their own name counts), then GitHub's repositories, which have to be named in full to be installed."""
    listed, wanted = _listed(), [w for w in re.findall(r"\w+", words.lower()) if len(w) > 2]
    if not wanted:
        raise PluginError(400, "words", "give at least one word of three letters")
    listed += [{"id": repo, "name": n, "market": "GitHub", "about": "", "installs": 0, "installed": False}
               for n, repo in plugins.ON_DEMAND.items() if n not in {p["market"] for p in listed}]
    close = {n for w in wanted for n in _close(w, [p["name"] for p in listed] + [p["market"] for p in listed])}
    scored = [(market._score(wanted, p["name"], p["market"], p["about"]) + 2 * (p["name"] in close or p["market"] in close), p)   # noqa: SLF001
              for p in listed]
    out = [p for n, p in sorted(scored, key=lambda x: (-x[0], -x[1]["installs"])) if n][:FOUND_MOST]
    seen = {p["id"].lower() for p in out}
    return out + [r for r in _on_github(" ".join(wanted)) if r["id"].lower() not in seen]


def _on_github(words: str) -> list[dict]:
    """The best known repositories of these words that hold a marketplace of plugins."""
    def one(r: dict) -> dict | None:
        try:
            held = _ask(MARKET_FILE.format(r["full_name"])).get("plugins") or []
        except (PluginError, KeyError):
            return None
        names = ", ".join(str(p.get("name")) for p in held[:8] if isinstance(p, dict))
        return {"id": str(r["full_name"]), "name": str(r.get("name")), "market": "GitHub", "stars": int(r.get("stargazers_count") or 0),
                "about": f"{str(r.get('description') or '')[:200]} (plugins: {names})", "installs": 0, "installed": False} if names else None
    try:
        rows = _ask(GITHUB_API, q=f"{words} in:name,description", sort="stars", per_page="8").get("items") or []
    except PluginError:                                                      # its search is limited: the marketplaces still answer
        return []
    with ThreadPoolExecutor(8) as pool:
        return [r for r in pool.map(one, [x for x in rows if isinstance(x, dict)]) if r]


def _of_market(name: str, listed: list[dict]) -> str:
    """The plugin meant by the name of a marketplace: its only one, the one that bears its name, or its core."""
    of = [p for p in listed if p["market"].lower() == name.lower()]
    named = [p for p in of if p["name"].lower() in (name.lower(), f"{name.lower()}-core")]
    pick = named if len(named) == 1 else of if len(of) == 1 else []
    if of and not pick:
        raise PluginError(409, "choose", f"{name} holds several plugins, name one: " + ", ".join(p["id"] for p in of[:40]))
    return pick[0]["id"] if pick else ""


def install_plugin(ref: str) -> dict:
    """Installs it for every session, then says what it adds. Raises PluginError with the choices when it is not one plugin."""
    ref = ref.strip()
    if ref.lower() in plugins.ON_DEMAND and not any(ref.lower() == n.lower() for n in market._known_markets()):   # noqa: SLF001
        ref = plugins.ON_DEMAND[ref.lower()]
    repo = _repo(ref)[0] if "/" in ref else ""
    if repo:
        def known() -> str:
            return next((n for n, m in market._known_markets().items()       # noqa: SLF001
                         if str((m.get("source") or {}).get("repo") or "").lower() == repo.lower()), "")
        added = not known()
        if added:
            if repo.partition("/")[0].lower() not in KNOWN_OWNERS and not _wanted(repo):
                raise PluginError(403, "ask", ASK.format(repo))
            plugins.add_marketplace(repo)
        try:
            pid = _of_market(known(), _listed()) if known() else ""
            if not pid:
                raise PluginError(404, "empty", f"{repo} holds no plugin")
        except PluginError as e:
            if added and known() and e.code != "choose":
                plugins.remove_marketplace(known())
            raise
    elif "@" in ref:
        pid = ref
        _listed()                                                            # the usual marketplaces are there
    else:
        listed = _listed()
        same = [p for p in listed if p["name"].lower() == ref.lower()]
        if len(same) > 1:
            raise PluginError(409, "choose", f"several plugins are named {ref}: " + ", ".join(p["id"] for p in same))
        pid = same[0]["id"] if same else _of_market(ref, listed)
        if not pid:
            near = _close(ref, [*(p["name"] for p in listed), *(p["market"] for p in listed), *plugins.ON_DEMAND])
            raise PluginError(404, "unknown", f"no plugin is named {ref}." + (f" Did they mean {' or '.join(near)}?" if near else "")
                              + f" Search: kokpit plugins find {ref}")
    if pid not in plugins.installed():
        plugins.install(pid)
    elif pid not in plugins.installed(on=True):
        plugins.enable(pid, True)
    return market.contents(pid)


# ---- skills ------------------------------------------------------------------------------------
def find_skills(words: str) -> list[dict]:
    """skills.sh, the directory of skills on GitHub: the most installed first."""
    words = " ".join(words.split())[:80]
    if len(words) < 2:
        raise PluginError(400, "words", "what must the skill do?")
    rows = _ask(SKILLS_API, q=words, limit="20").get("skills") or []
    have = {p.name for p in (config.claude_dir() / "skills").glob("*/") if p.is_dir()}
    out = [{"id": str(r["id"]), "name": str(r.get("name") or ""), "source": str(r.get("source") or ""), "installs": int(r.get("installs") or 0),
            "installed": r.get("skillId") in have} for r in rows if isinstance(r, dict) and _repo(str(r.get("id") or ""))[2]]
    return sorted(out, key=lambda r: -r["installs"])


def _clone(repo: str, branch: str, to: Path) -> None:
    """The files of a public repository, as they are now. Nothing of it runs: no hook, no submodule, no filter of its own."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always", "clone", "--quiet", "--depth", "1",
           "--no-tags", *(["--branch", branch] if branch else []), "--", f"https://github.com/{repo}.git", str(to)]
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, errors="replace", timeout=CLONE_S, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise PluginError(500, "no_git", "git is not installed on this server") from None
    except subprocess.TimeoutExpired:
        raise PluginError(504, "timeout", f"{repo} took too long to download") from None
    if r.returncode:
        raise PluginError(404, "no_repository", f"github.com/{repo} cannot be read (private, or it does not exist)")


def _skills_of(root: Path) -> list[tuple[str, str, Path]]:
    """[(its folder's name, the name it says, folder)] of every skill of a repository."""
    from .skills import _front
    out = []
    for f in sorted(root.rglob("SKILL.md")):
        if not f.is_symlink() and ".git" not in f.relative_to(root).parts:
            said = _front(f.read_text(encoding="utf-8", errors="replace")[:8000]).get("name", "")
            out.append((f.parent.name if f.parent != root else "", said, f.parent))
    return out


def install_skill(ref: str) -> dict:
    """{name, state, about, scripts, path}: copied into this server's skills folder, for every harness."""
    repo, branch, want = _repo(ref)
    if not repo:
        raise PluginError(400, "bad_source", f"name it owner/repository/skill, or by its GitHub address. Search: kokpit skills find {ref}")
    if branch and not re.match(r"\A[A-Za-z0-9][\w.-]{0,100}\Z", branch):
        raise PluginError(400, "bad_source", "this branch has an odd name")
    if repo.partition("/")[0].lower() not in KNOWN_OWNERS and not _wanted(repo):
        raise PluginError(403, "ask", ASK.format(f"{repo}{'/' + want if want else ''}"))
    with tempfile.TemporaryDirectory(prefix="kokpit-skill-") as tmp:
        root = Path(tmp) / "r"
        _clone(repo, branch, root)
        every = _skills_of(root)
        last = want.rpartition("/")[2].lower()
        found = [s for s in every if s[2].relative_to(root).as_posix() == want] or [s for s in every if last in (s[0].lower(), s[1].lower())] if want else every
        found = list({(s[0] or s[1], plugins._marks({k: p.read_bytes() for k, p in plugins._skill_files(s[2])})): s for s in found}.values())   # noqa: SLF001
        if len(found) != 1:                                                  # (the same one, copied for several harnesses, counts once)
            names = ", ".join(f"{repo}/{s[0] or s[1]}" for s in (found or every)[:40])
            raise PluginError(409 if names else 404, "choose", f"{repo}: " + (f"which one? {names}" if names else "it holds no skill"))
        folder, said, path = found[0]
        name = re.sub(r"[^a-z0-9._-]+", "-", (folder or said or repo.partition("/")[2]).lower()).strip("-.")
        found_files = plugins._skill_files(path)                                                            # noqa: SLF001
        if len(found_files) > plugins.SKILL_FILES_MAX or sum(p.stat().st_size for _, p in found_files) > plugins.SKILL_BYTES_MAX:
            raise PluginError(413, "too_big", f"{name} is too large for a skill")
        files = {rel: p.read_bytes() for rel, p in found_files}
        about = market._described([path / "SKILL.md"])[0]["description"]                                    # noqa: SLF001
    state = plugins.add_one({"files": {f"skills/{name}/{k}": base64.b64encode(v).decode() for k, v in files.items()}}, "skills", name)
    if state == "kept":
        raise PluginError(409, "exists", f"another skill named {name} is already here, or it was changed on this server: it stays as it is")
    if state == "reserved":
        raise PluginError(403, "reserved", f"the licence of {name} keeps it inside Claude's own services")
    return {"name": name, "state": state, "about": about, "from": f"https://github.com/{repo}",
            "scripts": sorted(k for k, v in files.items() if v.startswith(b"#!") or k.endswith((".py", ".sh", ".js", ".mjs", ".ts", ".ps1")))[:40],
            "path": str(config.claude_dir() / "skills" / name)}


def installed_skills() -> list[str]:
    """Those an import or `install_skill` brought, the only ones `remove_skill` takes away."""
    marks = config.read_json(config.STATE / "imported-skills.json", {})
    return sorted(n for n in (marks if isinstance(marks, dict) else {}) if (config.claude_dir() / "skills" / n / "SKILL.md").is_file())


def remove_skill(name: str) -> None:
    if name not in installed_skills():
        raise PluginError(404, "unknown", f"no skill named {name} was installed from elsewhere. Those that were: {', '.join(installed_skills()) or 'none'}")
    shutil.rmtree(config.claude_dir() / "skills" / name)
    memo = config.STATE / "imported-skills.json"
    config.write_json(memo, {k: v for k, v in config.read_json(memo, {}).items() if k != name})


# ---- MCP servers -------------------------------------------------------------------------------
def install_mcp(sid: str, values: dict[str, str]) -> dict:
    """{id, name, runs}: a server of the catalogue (`serena`) or of the registry (`owner/server`). Its keys are never asked here."""
    from . import kokpit_connectors as conn
    if "/" in sid:
        s = market.registry_server(sid)
        missing = [f["name"] for f in s["fields"] if f["required"] and not (values.get(f["name"]) or ("" if f["secret"] else f["default"]))]
        if not missing:
            if not _wanted(sid):
                raise conn.ConnectorError(403, "ask", ASK.format(sid))
            return {**market.registry_install(sid, values, s["runs"]), "name": market.store_name(sid), "runs": s["runs"]}
    else:
        c = next((c for c in conn.catalog() if c["id"] == sid.lower()), None)
        if c is None:
            near = _close(sid, [c["id"] for c in conn.catalog()])
            raise conn.ConnectorError(404, "unknown", f"no server named {sid} in the catalogue." + (f" Did they mean {' or '.join(near)}?" if near else "")
                                      + f" Search: kokpit mcp find {sid}")
        missing = [x for x in [*(f["name"] for f in (c.get("fields") or [])), c.get("token")] if x and not values.get(x)]
        if not missing:
            out = conn.install(c["id"], values)
            return {**out, "name": c["id"], "runs": c.get("url") or " ".join([c.get("command") or "", *(c.get("args") or [])])}
    raise conn.ConnectorError(400, "missing", f"{sid} needs {', '.join(missing)}: the person adds it in Connectors -> MCP, where a key goes straight "
                              "to the vault. Never ask for a key in the conversation.")


def fingerprint(cwd: str) -> str:
    """What a harness reads when it starts: its process is started again when this moved, so that what was just installed is
    there for the next message."""
    from . import mcp_auto
    try:
        cfg = mcp_auto._read_cfg()                                           # noqa: SLF001
        users, folder = mcp_auto.candidates(cwd, cfg if isinstance(cfg, dict) else {})
        servers = sorted((s.name, json.dumps(s.cfg, sort_keys=True, default=str)) for s in users + folder)
    except (OSError, ValueError, RecursionError):
        servers = []
    skills = sorted(p.name for p in (config.claude_dir() / "skills").glob("*/") if (p / "SKILL.md").is_file())
    here = [servers, sorted((k, [str(p) for p in v]) for k, v in plugins.installed(on=True).items()), skills]
    return plugins._marks({"": json.dumps(here).encode()})                   # noqa: SLF001
