"""The skills of Harness for an engine that does not read Claude Code's folders: the same SKILL.md files (Claude
Code's skills folder, then `.claude/skills` of the session's folder and of every folder above it in the workspace -
the nearer one wins on a name), given as a short catalogue in the engine's instructions. The engine reads a SKILL.md
when a task matches, as Claude Code does (only the names and descriptions are sent up front). Stdlib only."""
from __future__ import annotations

import os
import stat
from pathlib import Path

MAX_SKILLS = 120
MAX_DESC = 300
INTRO = ("## Skills\nSkills are written procedures for specific tasks. When a task matches one, first read its "
         "SKILL.md (the path below) and follow it; it may point to other files of its folder.")


def _front(text: str) -> dict:
    """The front matter as Settings -> Skills reads it (folded values, top-level keys only)."""
    from maxxing.skills import _front as front
    return front(text)


def _head(f: Path, n: int = 4000) -> str:
    """The first n bytes of a regular file (never a pipe or a device that would block or never end)."""
    fd = os.open(f, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as fh:
        if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
            raise OSError(f"{f}: not a regular file")
        return fh.read(n).decode("utf-8", errors="replace")


def folders(cwd: str) -> list[Path]:
    """Where the skills are, farthest first: Claude Code's own folder, then the workspace down to `cwd`."""
    from maxxing import config
    from maxxing.kokpit_plugins import plugin_skill_dirs
    out = [config.claude_dir() / "skills", *plugin_skill_dirs()]   # Kokpit: the skills of the installed plugins too
    here = Path(cwd).resolve()
    try:
        ws = config.workspace().resolve()
        chain = [p for p in [here, *here.parents] if p == ws or ws in p.parents]
    except Exception:  # noqa: BLE001 - no workspace: the folder itself
        chain = [here]
    out += [p / ".claude" / "skills" for p in reversed(chain)]
    return out


def found(cwd: str) -> dict[str, dict]:
    """{name: {description, path}} of every skill the session's folder sees."""
    return scan(folders(cwd))


def scan(dirs: list[Path]) -> dict[str, dict]:
    """{name: {description, path}} of the `<dir>/<skill>/SKILL.md` files, the later folder winning on a name."""
    out: dict[str, dict] = {}
    for d in dirs:
        try:
            entries = sorted(d.iterdir())
        except OSError:
            continue
        for s in entries:
            f = s / "SKILL.md"
            try:
                fm = _front(_head(f))
            except OSError:
                continue
            if fm.get("disable-model-invocation", "").lower() == "true":
                out.pop(fm.get("name") or s.name, None)    # only started by /name: never offered to an engine
                continue
            name = fm.get("name") or s.name
            out[name] = {"description": (fm.get("description") or "")[:MAX_DESC], "path": str(f)}
    return out


def catalogue(cwd: str, dirs: list[Path] | None = None) -> str:
    """The text added to the engine's instructions ("" = no skill). `dirs`: only these folders, for an engine that
    reads the other ones itself. Every skill is there: the first MAX_SKILLS with what they are for (the ones installed
    by themselves before the plugins'), the others by name - none is left out without a word."""
    from maxxing.kokpit_plugins import plugin_skill_dirs
    sk = scan(folders(cwd) if dirs is None else dirs)
    if not sk:
        return ""
    plugins = set(plugin_skill_dirs())
    ordered = sorted(sk.items(), key=lambda x: (Path(x[1]["path"]).parent.parent in plugins, x[0]))
    lines = [f"- {n}: {v['description']} ({v['path']})" for n, v in ordered[:MAX_SKILLS]]
    more: dict[Path, list[str]] = {}
    for _, v in ordered[MAX_SKILLS:]:
        folder = Path(v["path"]).parent
        more.setdefault(folder.parent, []).append(folder.name)
    if more:
        lines.append("More skills, by name only:")
        lines += [f"- {d}/<name>/SKILL.md: {', '.join(sorted(names))}" for d, names in sorted(more.items())]
    return INTRO + "\n" + "\n".join(lines)
