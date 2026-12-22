"""Kokpit: what a model may do inside a project (kokpit_tools.run). Two groups:

- READ: list, search and read the files of the project's folder, and its conversations (Chat, helpers, Work). For every
  conversation of the project with the plain model, and its helpers;
- IDEAS: ask the person a question with choices (the page shows a card), and write an idea down as a note in the
  project's `Idées` folder, the only place a model of Chat may write. A note written again keeps its last version in the
  trash of the sync.

A conversation that has these never opens Internet pages: a page could ask for the project's files to be sent away
(kokpit_chat.answer). Files that hold secrets are neither listed nor read.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime
from pathlib import Path

from . import kokpit_access as access
from . import kokpit_projects as projects
from . import kokpit_sync as sync

IDEAS_DIR = "Idées"
LISTED = 300
FOUND_FILES = 20
LINES_PER_FILE = 3
READ_MOST = 12_000           # characters of one read: the next call goes on from there
SEARCHED_SIZE = 1_000_000    # shortcut: a larger text file is not searched (still readable)
SEARCH_S = 8.0
OPTIONS_MOST = 6
SECRET = re.compile(r"(^|/)(\.env(\..*)?|id_[a-z0-9]+|[^/]*\.(pem|key|pfx|p12|kdbx|jks|keystore)|\.?credentials(\.\w+)?|"
                    r"\.?secrets?(\.\w+)?|\.netrc|\.npmrc|\.pypirc|\.git-credentials)$", re.I)


def _tools() -> tuple[list[dict], list[dict]]:
    from .kokpit_tools import _tool
    number = {"type": "integer"}
    read = [
        _tool("list_files", "The files and folders of the project, in one of its folders.",
              folder="Folder inside the project; empty: its root"),
        _tool("search_files", "Finds the project's files holding these words, in their name or their text. Returns "
              "path:line and the line.", ("words",), words="Words or names likely to be in the file"),
        _tool("read_file", "Reads a text file of the project, with its line numbers.", ("path",),
              path="As list_files or search_files gives it", first={**number, "description": "First line (default 1)"}),
        _tool("search_project_conversations", "Finds, in the conversations of this project (Chat, helpers, Work), those "
              "holding these words. Returns their identifier and an extract.", ("words",), words="A few words"),
        _tool("read_project_conversation", "Reads one conversation of the project.", ("id",),
              id="Identifier given by search_project_conversations"),
    ]
    ideas = [
        _tool("ask_question", "Asks the person one question, shown as a card with buttons. Use it for every question. "
              "Your turn ends with it.", ("question", "explanation"),
              question="One short question, a decision only the person can take",
              options={"type": "array", "items": {"type": "string"}, "description": "2 to 5 possible answers, a few words "
                       "each, the one you recommend first; empty for a free answer"},
              explanation="For someone who knows nothing of it: what the question means, each technical word explained, "
                          "what each choice changes, with an example"),
        _tool("save_idea", "Writes the idea down in the project, as a note of its own. The same title replaces the note: "
              "give the whole text each time.", ("title", "text"), title="Short title, always the same for one idea",
              text="Markdown: the idea in the person's words, their choices and why, what is still open"),
    ]
    return read, ideas


READ_NAMES = {"list_files", "search_files", "read_file", "search_project_conversations", "read_project_conversation"}
NAMES = READ_NAMES | {"ask_question", "save_idea"}


def offered(adviser: str) -> list[dict]:
    read, ideas = _tools()
    return [*read, *(ideas if adviser == "idea" else [])]


def _inside(root: Path, rel: str) -> Path:
    """`rel` in the project, links followed, or a refusal the model can read."""
    clean = rel.strip().replace("\\", "/").strip("/")
    p = (root / clean).resolve()
    here = root.resolve()
    if p != here and here not in p.parents:
        raise ValueError("Outside the project")
    if SECRET.search(p.relative_to(here).as_posix()):
        raise ValueError("This file may hold secrets: it is not read")
    return p


def _files(root: Path) -> dict[str, list[int]]:
    return {rel: s for rel, s in sync.scan(root).items() if not SECRET.search(rel)}


def _list(root: Path, folder: str) -> str:
    at = _inside(root, folder)
    if not at.is_dir():
        raise ValueError("No such folder")
    base = at.relative_to(root.resolve()).as_posix()
    head = "" if base == "." else f"{base}/"
    folders: dict[str, int] = {}
    files = []
    for rel, (size, _) in _files(root).items():
        if rel.startswith(head):
            first, _, rest = rel[len(head):].partition("/")
            if rest:
                folders[first] = folders.get(first, 0) + 1
            else:
                files.append(f"{head}{first} ({size} bytes)")
    lines = [f"{head}{name}/ ({n} files)" for name, n in sorted(folders.items())] + sorted(files)
    more = f"\n... and {len(lines) - LISTED} more: open a folder" if len(lines) > LISTED else ""
    return ("\n".join(lines[:LISTED]) or "This folder is empty.") + more


def _text(p: Path) -> str:
    raw = p.read_bytes()
    if b"\0" in raw[:8000]:
        raise ValueError("Not a text file")
    return raw.decode("utf-8", "replace")


def _search(root: Path, words: str) -> str:
    from .kokpit_tools import _fold
    wanted = {w for w in re.findall(r"\w+", _fold(words)) if len(w) > 1}
    if not wanted:
        raise ValueError("Give at least one word")
    until, scored, stopped = time.monotonic() + SEARCH_S, [], False
    for rel, (size, when) in sorted(_files(root).items(), key=lambda f: -f[1][1]):      # the latest ones first
        if time.monotonic() > until:
            stopped = True
            break
        named = {w for w in wanted if w in _fold(rel)}
        lines: list[tuple[int, int, str]] = []
        if size <= SEARCHED_SIZE:
            try:
                text = _text(root / rel)
            except (OSError, ValueError):
                text = ""
            if any(w in _fold(text) for w in wanted):
                for n, line in enumerate(text.splitlines(), 1):
                    low = _fold(line)
                    hits = sum(w in low for w in wanted)
                    if hits:
                        lines.append((hits, n, line.strip()[:200]))
        if named or lines:
            best = sorted(lines, key=lambda x: (-x[0], x[1]))[:LINES_PER_FILE]
            scored.append((max([len(named), *(x[0] for x in best)]), when, rel, best))
    if not scored:
        return "Nothing found. Try other words" + (" (the search stopped before the end)." if stopped else ".")
    out = []
    for _, _, rel, best in sorted(scored, key=lambda s: (-s[0], -s[1]))[:FOUND_FILES]:
        out += [f"{rel}:{n}: {line}" for _, n, line in sorted(best, key=lambda x: x[1])] or [rel]
    return "\n".join(out) + ("\n(the search stopped before the last files)" if stopped else "")


def _read(root: Path, path: str, first: object) -> str:
    from .kokpit_tools import _number
    p = _inside(root, path)
    if not p.is_file():
        raise ValueError("No such file")
    start = max(_number(first or 1), 1)
    out, size = [], 0
    lines = _text(p).splitlines()
    for n, line in enumerate(lines[start - 1:], start):
        out.append(f"{n}: {line[:2000]}")
        size += len(out[-1]) + 1
        if size > READ_MOST:
            out.append(f"... {len(lines) - n} more lines: read again from line {n + 1}")
            break
    return "\n".join(out) or "Nothing at this line."


def _find_talks(project: str, words: str) -> str:
    from .kokpit_tools import EXCERPT, _fold
    from .sessions import service
    wanted = {w for w in re.findall(r"\w+", _fold(words)) if len(w) > 2}
    if not wanted:
        raise ValueError("Give at least one word of three letters")
    scored = []
    for c in access.project_chats(project):
        messages = access.thread(c["id"])
        best = max(((sum(w in _fold(m["content"]) for w in wanted), m) for m in messages), key=lambda x: x[0], default=(0, None))
        if best[0]:
            low = _fold(best[1]["content"])
            at = max(min(low.index(w) for w in wanted if w in low) - EXCERPT // 3, 0)
            scored.append((best[0], f"[{c['id']} · {c['title']}] …{' '.join(best[1]['content'][at:at + EXCERPT].split())}…"))
    out = [line for _, line in sorted(scored, key=lambda s: -s[0])[:10]]
    out += [f"[{s['id']} · {s['title']} · Work] …{s['snippet'][:EXCERPT]}…" for s in service.search(words, 50)
            if s["path"].startswith(f"projects/{project}/")][:10]
    return "\n".join(out) or "No conversation of this project holds these words."


def _read_talk(project: str, cid: str) -> str:
    from .kokpit_context import written
    from .sessions import runner, service, store
    if any(c["id"] == cid for c in access.project_chats(project)):
        text = written(access.thread(cid))
    else:
        s = service.get_session(cid)
        if not s or not str(s.get("path") or "").startswith(f"projects/{project}/"):
            raise ValueError("No such conversation in this project")
        text = runner.history_text(cid, 0, store.log_path(cid).stat().st_size, READ_MOST)
    return text if len(text) <= READ_MOST else f"{text[:READ_MOST // 3]}\n\n[... cut ...]\n\n{text[-READ_MOST * 2 // 3:]}"


def _save(root: Path, title: str, text: str) -> str:
    title = " ".join(title.split())[:120]
    if not title or not text.strip():
        raise ValueError("A title and a text are needed")
    slug, today = projects._slug(title), date.today().isoformat()
    folder = root / IDEAS_DIR
    folder.mkdir(exist_ok=True)
    note = folder / f"{slug}.md"
    if folder.is_symlink() or note.is_symlink():
        raise ValueError("This folder leads outside the project")
    created = today
    if note.exists():
        old = note.read_text(encoding="utf-8", errors="replace")
        created = (re.search(r"^created: (\d{4}-\d\d-\d\d)$", old, re.M) or [None, today])[1]
        kept = root / sync.TRASH / datetime.now().strftime("%Y%m%d-%H%M%S-%f") / IDEAS_DIR / note.name
        kept.parent.mkdir(parents=True)
        os.replace(note, kept)
    summary = next((" ".join(x.split()) for x in text.splitlines() if x.strip() and not x.startswith("#")), title)[:200]
    head = {"id": f"idee-{slug}", "title": title, "type": "note", "summary": summary, "created": created, "updated": today,
            "origin": "mixed"}
    # a JSON string is a valid YAML one
    front = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False) if k in ('title', 'summary') else v}" for k, v in head.items())
    note.write_text(f"---\n{front}\n---\n\n# {title}\n\n{text.strip()}\n", encoding="utf-8")
    return f"Written in {IDEAS_DIR}/{note.name}"


def ideas(project: str) -> list[dict]:
    """The ideas written in the project, the latest first: [{title, path, at}]."""
    folder, out = projects.place(project) / IDEAS_DIR, []
    for f in folder.glob("*.md") if folder.is_dir() else ():
        found = re.search(r"^# (.+)$", f.read_text(encoding="utf-8", errors="replace")[:4000], re.M)
        out.append({"title": found[1] if found else f.stem, "path": str(f), "at": int(f.stat().st_mtime)})
    return sorted(out, key=lambda x: -x["at"])[:100]


def run(name: str, args: dict, project: str) -> tuple[str, dict | None]:
    """(what the model reads, what the page shows). Raises ValueError or OSError: told to the model by the caller."""
    root = projects.place(project)
    text = {k: str(v or "") for k, v in args.items()}
    if name == "list_files":
        return _list(root, text.get("folder", "")), None
    if name == "search_files":
        return _search(root, text.get("words", "")), None
    if name == "read_file":
        return _read(root, text.get("path", ""), args.get("first")), None
    if name == "search_project_conversations":
        return _find_talks(project, text.get("words", "")), None
    if name == "read_project_conversation":
        return _read_talk(project, text.get("id", "")), None
    if name == "save_idea":
        return _save(root, text.get("title", ""), text.get("text", "")), None
    if name == "ask_question":
        if not text.get("question", "").strip():
            raise ValueError("A question is needed")
        options = args.get("options") or []
        if isinstance(options, str):                     # some models write the list as text
            try:
                options = json.loads(options)
            except ValueError:
                options = []
        options = options if isinstance(options, list) else []
        return "The question is shown. Wait for the answer.", {
            "do": "question", "question": text["question"].strip()[:600], "why": text.get("explanation", "").strip()[:3000],
            "options": [" ".join(str(o).split())[:160] for o in options if str(o).strip()][:OPTIONS_MOST]}
    raise ValueError("Unknown tool")
