"""Kokpit: where a session's memory lives. config.json `memory_provider`:

  files  (default) the product's memory.md files, unchanged
  kno    an external KNO vault (MCP server `kno`): memory.md is neither read nor written
  off    no memory at all

Switching away from `files` turns the `@memory.md` import of the workspace's CLAUDE.md files into a comment, and
switching back restores it. The memory.md files themselves are never touched.
"""
from __future__ import annotations

import os
from pathlib import Path

from . import config

PROVIDERS = ("files", "kno", "off")
IMPORT = b"@memory.md"
DETACHED = b"<!-- kokpit: memory.md off -->"

_NO_FILES = ("Do not read or write any memory.md file, and do not use the `memory` or `memory-compaction` skills: "
             "this installation turned them off.")
NOTES = {
    "kno": ("Your long-term memory is the KNO vault, through the `kno` MCP server. At the start of a task call "
            "kno_context then kno_search; record durable facts with kno_write_note and log finished work with "
            "kno_log. " + _NO_FILES),
    "off": "This installation keeps no memory between sessions. " + _NO_FILES,
}
# a harness without MCP servers reaches the same vault with the program itself
KNO_CLI = ("Your long-term memory is the KNO vault, through the `kno` command ({kno}; `--help` after a command lists its "
           "options). At the start of a task run `{kno} context \"YOUR QUESTION\"` then `{kno} search \"WORDS\"`; record durable "
           "facts with `{kno} write` (kno_write_note) and log finished work with `{kno} log` (kno_log). " + _NO_FILES)


def provider(cfg: dict | None = None) -> str:
    value = (cfg if cfg is not None else config.load_config()).get("memory_provider")
    return value if value in PROVIDERS else "files"


def note(cfg: dict | None = None, mcp: bool = True) -> str:
    """Added to every turn's instructions; "" with the product's own files. `mcp`: the harness has MCP servers."""
    name = provider(cfg)
    if name == "kno" and not mcp:
        import shlex

        from . import kokpit_projects
        exe, vault = kokpit_projects.kno_bin(), kokpit_projects.kno_vault(cfg)
        return KNO_CLI.format(kno=shlex.join([exe, "-C", vault, "--agent", "kokpit-hub"])) if exe and vault else NOTES["off"]
    return NOTES.get(name, "")


AUTO_AGENT = ("You are an automatic agent: when a request will need looking at again later (new releases of the "
              "programs you updated, a price, a long job, a date), plan your own follow-up in this conversation with "
              "`kokpit cron add --name NAME --schedule 'MIN HOUR * * *' --prompt 'WHAT TO CHECK'` (`--once-at "
              "2026-12-24T09:00` for one run). In a follow-up run, answer exactly [SILENT] when nothing changed; "
              "otherwise write the person a short message saying what is new and what you propose (the app rings "
              "them). Plan one only when it helps, never twice for the same thing, and remove it once done "
              "(`kokpit cron delete ID`). Say in your answer when you planned one.")


def auto_note(cfg: dict) -> str:
    """Settings -> General -> Automatic agent (config `auto_agent`): conversations plan their own follow-ups."""
    return AUTO_AGENT if cfg.get("auto_agent") else ""


def who_note(cfg: dict, model: str, sid: str, title: str, mode: str) -> str:
    """With KNO as memory: how this turn signs what it writes there, so the vault shows which model wrote it, from
    which conversation, in which mode and for what."""
    if provider(cfg) != "kno":
        return ""
    goal = " ".join(str(title or "").split())[:120] or "not named yet"
    return (f"When you write to KNO (kno_write_note, kno_log, kno_handoff), sign as agent `kokpit-hub` with model "
            f"`{model}`, and say where it comes from: conversation {goal!r} ({sid[:8]}), mode {mode}. Put the goal "
            f"of the conversation in the `why` of kno_log.")


def _swap(claude_md: Path, top: Path, old: bytes, new: bytes) -> bool:
    """Replaces the lines that are exactly `old`, keeping line endings. Never follows a file out of `top`."""
    try:
        if claude_md.is_symlink() or top not in claude_md.resolve().parents or not claude_md.is_file():
            return False
        lines = claude_md.read_bytes().split(b"\n")
        out = [new + (b"\r" if ln.endswith(b"\r") else b"") if ln.strip() == old else ln for ln in lines]
        if out == lines:
            return False
        tmp = claude_md.with_name(claude_md.name + ".kokpit-tmp")
        tmp.write_bytes(b"\n".join(out))
        os.chmod(tmp, claude_md.stat().st_mode & 0o777)
        os.replace(tmp, claude_md)
        return True
    except (OSError, RuntimeError):      # RuntimeError: a link loop
        return False


def sync(root: Path, name: str) -> int:
    """Detaches or restores the import in every CLAUDE.md under the workspace. Returns the files changed."""
    old, new = (DETACHED, IMPORT) if name == "files" else (IMPORT, DETACHED)
    top = root.resolve()
    return sum(_swap(f, top, old, new) for f in top.rglob("CLAUDE.md"))


def before_turn(cwd: str, root: str, cfg: dict | None = None) -> None:
    """A topic created after the switch still imports its memory.md: detach it, from the session folder up."""
    if provider(cfg) == "files" or not root:
        return
    top, here = Path(root).resolve(), Path(cwd).resolve()
    for folder in (here, *here.parents):
        if folder != top and top not in folder.parents:
            break
        _swap(folder / "CLAUDE.md", top, IMPORT, DETACHED)


def connect_kno(vault: str, kno_bin: str = "kno") -> int:
    """The vault's MCP server `kno` for every conversation, then KNO as the memory. Returns the CLAUDE.md changed."""
    import shlex

    from . import mcp
    command = shlex.join([kno_bin, "mcp", "--vault", str(Path(vault).expanduser().resolve()), "--agent", "kokpit"])
    # registered first: if it fails, the memory.md files stay in use; the spec is checked before the old "kno" goes
    spec = {"type": "stdio", "command": command, "env": {}}
    mcp.build(spec)
    for old in [s for s in mcp.servers() if s["name"] == "kno" and not s["where"]["path"]]:
        mcp.remove(old["id"])
    mcp.add("kno", spec, None)
    config.update_config(memory_provider="kno", kno_vault=str(Path(vault).expanduser().resolve()))
    return sync(config.workspace(), "kno")


def disconnect_kno() -> int:
    """Back to the memory.md files. The vault itself is not touched."""
    from . import mcp
    for old in [s for s in mcp.servers() if s["name"] == "kno" and not s["where"]["path"]]:
        mcp.remove(old["id"])
    config.update_config(memory_provider="files")
    return sync(config.workspace(), "files")


ABOUT_FIELDS = {"full_name": 80, "email": 120, "phone": 40}


def about(cfg: dict | None = None) -> dict:
    """Who the owner is (config `about`): kept on this server, never shared, only told to the AIs."""
    cfg = cfg if cfg is not None else config.load_config()
    data = cfg.get("about") if isinstance(cfg.get("about"), dict) else {}
    return {k: str(data.get(k) or "")[:n] for k, n in ABOUT_FIELDS.items()}


def about_note(cfg: dict | None = None) -> str:
    """Added to every turn: the owner's names, e-mail and phone, when given."""
    cfg = cfg if cfg is not None else config.load_config()
    me = about(cfg)
    nick = str((cfg.get("profile") or {}).get("name") or "") if isinstance(cfg.get("profile"), dict) else ""
    parts = [f"name: {me['full_name']}" if me["full_name"] else "", f"nickname: {nick}" if nick else "",
             f"e-mail: {me['email']}" if me["email"] else "", f"phone: {me['phone']}" if me["phone"] else ""]
    parts = [p for p in parts if p]
    return ("The person you work for (private, from this server; never send it anywhere unless they ask): "
            + "; ".join(parts) + ".") if parts else ""
