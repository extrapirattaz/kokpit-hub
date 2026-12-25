"""`maxxing plugins` and `maxxing skills` - what Claude Code calls plugins and skills, installed from a conversation or a
script (Connectors -> Plugins, Skills). Every harness gets them, from the next message on.

    maxxing plugins find WORDS            the marketplaces, then GitHub
    maxxing plugins show ID               what it adds and what it runs by itself, before or after it is installed
    maxxing plugins install ID            a name, name@marketplace, or a GitHub repository (owner/name, its address)
    maxxing plugins list | remove ID
    maxxing skills find WORDS             skills.sh, the directory of the skills on GitHub
    maxxing skills install ID             owner/repository/skill, or a GitHub address
    maxxing skills list | remove NAME     those installed that way
"""
from __future__ import annotations

import sys

from . import cli

PARTS = (("commands", "/"), ("skills", "/"), ("agents", ""), ("mcp", ""))


def _actions(p, *names: str) -> None:
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="what is installed")
    sub.add_parser("find", help="search").add_argument("words", nargs="+")
    for n in names:
        sub.add_parser(n).add_argument("id")


def _line(text: str, n: int = 200) -> str:
    return " ".join(str(text).split())[:n]


def _shown(c: dict) -> str:
    out = [f"{c['id']}: {_line(c['description'], 400)}"]
    if not c["known"]:
        out.append("What it adds is only known once it is installed (it lives in another repository).")
    for kind, mark in PARTS:
        if c[kind]:
            out.append(f"  {kind}: " + ", ".join(mark + x["name"] for x in c[kind][:30]) + (f" and {len(c[kind]) - 30} more" if len(c[kind]) > 30 else ""))
    out += [f"  runs by itself on {h['event']}: {_line(h['command'])}" for h in c["hooks"][:20]]
    out += [f"  runs as an MCP server: {_line(s['target'])}" for s in c["mcp"][:20]]
    return "\n".join(out)


def _plugins(a) -> int:
    from . import kokpit_extensions as ext, kokpit_market, kokpit_plugins as plugins
    try:
        if a.action == "list":
            on = plugins.installed(on=True)
            print("\n".join(f"{pid}{'' if pid in on else '  (off)'}" for pid in sorted(plugins.installed())) or "no plugin installed")
        elif a.action == "find":
            rows = ext.find_plugins(" ".join(a.words))
            print("\n".join(f"{r['id']}{'  (installed)' if r['installed'] else ''}{'  ' + str(r['stars']) + ' stars' if r.get('stars') else ''}  {_line(r['about'], 260)}"
                            for r in rows) or "nothing found: try other words")
        elif a.action == "show":
            print(_shown(kokpit_market.contents(a.id)))
        elif a.action == "install":
            print("installed, there from the next message in every session\n" + _shown(ext.install_plugin(a.id)))
        else:
            plugins.uninstall(a.id)
            print(f"{a.id} removed")
        return 0
    except plugins.PluginError as e:
        print(f"plugins {a.action}: {e.message}", file=sys.stderr)
        return 1


def _skills(a) -> int:
    from . import kokpit_extensions as ext
    try:
        if a.action == "list":
            print("\n".join(ext.installed_skills()) or "no skill installed from elsewhere")
        elif a.action == "find":
            print("\n".join(f"{r['id']}  {r['installs']} installs{'  (installed)' if r['installed'] else ''}" for r in ext.find_skills(" ".join(a.words)))
                  or "nothing found: try other words")
        elif a.action == "install":
            s = ext.install_skill(a.id)
            print(f"{s['name']}: {s['state']}, there from the next message in every session. {_line(s['about'], 400)}\n  from {s['from']}, in {s['path']}"
                  + (f"\n  programs in it: {', '.join(s['scripts'])}" if s["scripts"] else ""))
        else:
            ext.remove_skill(a.id)
            print(f"{a.id} removed")
        return 0
    except ext.PluginError as e:
        print(f"skills {a.action}: {e.message}", file=sys.stderr)
        return 1


cli.register("plugins", "plugins of Claude Code, for every harness: find, install, list, remove", lambda p: _actions(p, "show", "install", "remove"), _plugins)
cli.register("skills", "skills for every harness: find, install, list, remove", lambda p: _actions(p, "install", "remove"), _skills)
