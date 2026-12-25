"""Kokpit: what a model may do inside a conversation (kokpit_chat.answer). Four groups, each given only when it applies:

- the thread: find and read the older messages of this very conversation, when they no longer fit in the context;
- the Internet: search and read public pages, for the advisers (kokpit_internet.py);
- the project it was opened in: its files, its conversations, its ideas (kokpit_project_tools.py);
- Kokpit itself, for the owner when he allows it under the conversation: go to a screen, prepare a conversation, an
  adviser, an agent or an extension to install. The page does it (features/kokpit/actions.ts); nothing is sent or created before he presses the
  button, because a page read on the Internet may have written the text.
"""
from __future__ import annotations

import asyncio
import json
import re
import unicodedata

from . import kokpit_access as access

RESULT_CHARS = 14_000
FOUND_MOST = 12
EXCERPT = 300
MODES = ("chat", "sandbox", "work")
SCREENS = ("home", "overview", "connection", "project", "chat", "sessions", "agents", "advisers", "local-models", "machines", "files", "connectors", "people",
           "settings", "telegram", "discord", "whatsapp", "plugins", "skills", "mcp")


def _tool(name: str, description: str, /, required: tuple[str, ...] = (), **fields: str | dict) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "required": list(required),
        "properties": {k: v if isinstance(v, dict) else {"type": "string", "description": v} for k, v in fields.items()}}}}


THREAD = [
    _tool("search_conversation", "Finds messages of this conversation, from its first day, by words. Returns their number, "
          "date and an extract.", ("words",), words="A few words likely to be in the message"),
    _tool("read_conversation", "Reads messages of this conversation word for word.", ("first",),
          first={"type": "integer", "description": "Number of the first message"},
          last={"type": "integer", "description": "Number of the last message (10 at most)"}),
]
INTERNET = [
    _tool("web_search", "Searches the Internet. Returns titles, addresses and extracts.", ("query",), query="Precise words"),
    _tool("open_page", "Reads the text of a public web page.", ("url",), url="Full https address"),
]


def control_tools() -> list[dict]:
    from .api.engines import KOKPIT_HARNESSES
    harness = {"type": "string", "enum": list(KOKPIT_HARNESSES), "description": "Needed for sandbox and work"}
    mode = {"type": "string", "enum": list(MODES), "description": "chat: answers only, no file. sandbox: a harness works in "
            "a temporary place, the files it makes can be downloaded, then all is deleted. work: a harness works on the "
            "computer, in a project"}
    return [
        _tool("find_extension", "Finds a plugin, a skill or an MCP server that does what the person wants, or the one they name (they may have "
              "dictated it: Printail is Ponytail). Returns exact ids.", ("kind", "words"),
              kind={"type": "string", "enum": ["plugin", "skill", "mcp"]}, words="What it must do, in English, a few words"),
        _tool("prepare_install", "Shows what a plugin, a skill or an MCP server adds and runs, with the button that installs it. The person "
              "decides.", ("kind", "id"), kind={"type": "string", "enum": ["plugin", "skill", "connector", "mcp"], "description": "As find_extension said"},
              id="Exact id, from find_extension"),
        _tool("open_screen", "Shows a screen of Kokpit to the person. telegram, discord, whatsapp: where they connect that app; they "
              "paste its key there themselves, never here: do not ask for it.", ("screen",),
              screen={"type": "string", "enum": list(SCREENS)}),
        _tool("list_models", "The exact model names that can be used: in chat, or with a harness (sandbox, work).",
              ("mode",), mode=mode, harness=harness),
        _tool("prepare_conversation", "Opens a new conversation with the right mode, model and harness, its first message "
              "written. The person reads it and presses Send.", ("mode", "model", "message"),
              mode=mode, model="Exact name, from list_models", harness=harness,
              message="The complete request, written for the model that will do the work"),
        _tool("model_details", "How much context a model of this server runs with, the most it can take, and what VS Code "
              "shows now.", ("model",), model="Exact name, from list_models (mode chat)"),
        _tool("prepare_model", "Prepares a model of this server with the context wanted (its most when none is said), and "
              "shows it in VS Code on the person's Windows computer when asked. The person presses one button and it is "
              "made.", ("model", "vscode"), model="Exact name, from list_models (mode chat)",
              context={"type": "integer", "description": "Tokens; 0 or nothing: the most the model can take"},
              vscode={"type": "boolean", "description": "Show it in VS Code"},
              name="Only when the person wants another name: small letters, digits, dashes"),
        _tool("prepare_adviser", "Opens the form of a new adviser, filled in. The person saves it.", ("name", "instructions"),
              name="Short name", instructions="Its role in a few sentences: what it knows, how it answers"),
        _tool("prepare_agent", "Opens the form of a new agent, filled in. An agent works alone, on a schedule, day and "
              "night. The person creates it.", ("name", "mission"), name="Short name",
              mission="What it does, when, and what it reports"),
    ]


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def find(messages: list[dict], words: str) -> str:
    """The messages holding the most of these words, oldest first."""
    wanted = {w for w in re.findall(r"\w+", _fold(words)) if len(w) > 2}
    if not wanted:
        raise ValueError("Give at least one word of three letters")
    scored = []
    for m in messages:
        text = _fold(m["content"])
        hits = [w for w in wanted if w in text]
        if hits:
            scored.append((len(hits), m, min(text.index(w) for w in hits)))
    best = sorted(sorted(scored, key=lambda s: -s[0])[:FOUND_MOST], key=lambda s: s[1]["n"])
    if not best:
        return "No message holds these words. Try others."
    from .kokpit_context import _day
    return "\n".join(f"[{m['n']} · {_day(m['created'])} · {'person' if m['role'] == 'user' else 'assistant'}] …"
                     f"{' '.join(m['content'][max(at - EXCERPT // 3, 0):at + EXCERPT].split())}…" for _, m, at in best)


def _number(value: object) -> int:
    try:
        return int(value)                            # some models write "12"
    except (TypeError, ValueError):
        raise ValueError("A message number is needed") from None


async def _models(mode: str, harness: str, chat_ids: list[str]) -> list[str]:
    if mode == "chat":
        return chat_ids
    from .api import engines as api
    if harness not in api.KOKPIT_HARNESSES:
        raise ValueError(f"harness: among {', '.join(api.KOKPIT_HARNESSES)}")
    return [m["id"] for m in (await asyncio.to_thread(api.chat_models, harness))["models"] if not m["missing"]]


async def _control(name: str, args: dict, chat_ids: list[str]) -> tuple[str, dict | None]:
    text = {k: str(v or "").strip() for k, v in args.items()}
    if name == "open_screen":
        if text.get("screen") not in SCREENS:
            raise ValueError(f"screen: among {', '.join(SCREENS)}")
        return "The screen opens when your answer ends.", {"do": "screen", "screen": text["screen"]}
    if name == "find_extension":
        from . import kokpit_market as market
        if text.get("kind") not in ("plugin", "skill", "mcp"):
            raise ValueError("kind: plugin, skill or mcp")
        rows = await asyncio.to_thread(market.find, text["kind"], text.get("words", ""))
        return "\n".join(f"{r['kind']} | {r['id']} | {r['name']}: {r['description']}" for r in rows) or "Nothing found. Try other words.", None
    if name == "prepare_install":
        if text.get("kind") not in ("plugin", "skill", "connector", "mcp") or not text.get("id"):
            raise ValueError("kind and id, as find_extension gave them")
        return ("A window opens when your answer ends: it says what is added and what it runs. Nothing is installed before the "
                "person presses the button: tell them.", {"do": "install", "kind": text["kind"], "id": text["id"][:410]})
    if name == "list_models":
        return "\n".join(await _models(text.get("mode", "chat"), text.get("harness", ""), chat_ids)) or "No model.", None
    if name == "prepare_conversation":
        mode, harness, model = text.get("mode", ""), text.get("harness", ""), text.get("model", "")
        if mode not in MODES or not text.get("message"):
            raise ValueError(f"mode ({', '.join(MODES)}) and message are needed")
        have = await _models(mode, harness, chat_ids)
        if model not in have:
            raise ValueError(f"Unknown model here. Use one of: {', '.join(have)}")
        return ("The conversation is ready and opens when your answer ends. The person only has to press Send: tell them.",
                {"do": "conversation", "mode": mode, "model": model, "harness": "" if mode == "chat" else harness,
                 "message": text["message"][:access.MAX_DRAFT]})
    if name in ("model_details", "prepare_model"):
        from . import kokpit_chat as chat
        from . import kokpit_models as made
        have, model = await chat.own_models(), text.get("model", "")
        if name == "model_details":
            shown = [x["id"] for x in made.listed()]
            return json.dumps({**await asyncio.to_thread(made.details, model, have), "vscode_shows": shown}), None
        p = await asyncio.to_thread(made.plan, model, _number(args.get("context") or 0), text.get("name", ""), have)
        what = f"a copy called {p['result']}" if p["copy"] else p["result"]
        return (f"Ready: {what}, {p['context']} tokens. A window asks the person to confirm when your answer ends: tell them. "
                "Nothing is made before.",
                {"do": "model", "model": model, "name": text.get("name", ""), "result": p["result"], "context": p["context"],
                 "copy": p["copy"], "vscode": text.get("vscode", "").lower() == "true"})
    if name in ("prepare_adviser", "prepare_agent"):
        body = text.get("instructions") or text.get("mission") or ""
        if not text.get("name") or not body:
            raise ValueError("A name and a text are needed")
        kind = name.removeprefix("prepare_")
        return ("The form is filled in and opens when your answer ends. The person checks it and saves: tell them.",
                {"do": kind, "name": text["name"][:40], "text": body[:4000]})
    raise ValueError("Unknown tool")


async def run(name: str, raw: object, allowed: set[str], messages: list[dict], chat_ids: list[str],
              project: str = "") -> tuple[str, dict | None]:
    """(what the model reads, what the page must do). A refusal is told to the model, never raised."""
    from . import kokpit_internet as net
    from . import kokpit_project_tools as inside
    from .kokpit_projects import ProjectError
    try:
        args = json.loads(raw) if isinstance(raw, str) and raw.strip() else raw or {}
        if name not in allowed or not isinstance(args, dict):
            raise ValueError("Unknown tool")
        if name == "search_conversation":
            out: tuple[str, dict | None] = find(messages, str(args.get("words") or "")), None
        elif name == "read_conversation":
            from .kokpit_context import written
            first = max(_number(args.get("first")), 1)
            last = min(_number(args.get("last") or first), first + 9)
            out = written([m for m in messages if first <= m["n"] <= last]) or "No such message.", None
        elif name in inside.NAMES:
            out = await asyncio.to_thread(inside.run, name, args, project)
        elif name == "web_search":
            out = await asyncio.to_thread(net.search, str(args.get("query") or "")), None
        elif name == "open_page":
            out = await asyncio.to_thread(net.read, str(args.get("url") or "")), None
        else:
            out = await _control(name, args, chat_ids)
        return out[0][:RESULT_CHARS], out[1]
    except (*net.FAILURES, ProjectError) as e:
        return f"Failed: {str(e)[:1500] or type(e).__name__}", None
