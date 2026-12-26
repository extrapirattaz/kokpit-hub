"""Kokpit: the owner's advisers became agents (1.2). Done once, a minute after the first start of that version: one agent
for each adviser the owner kept, with its role and its face, in a sub-folder of general/inbox. The conversations they had
stay readable (/chat?c=<id>), and the family keeps its advisers (People)."""
from __future__ import annotations

import logging
import threading

from . import config

log = logging.getLogger("maxxing.kokpit_advisers")

DONE = "kokpit_advisers_moved"
HOME = "projects/general/topics/inbox"
WAIT_S = 60.0                         # after the start: the server answers first
# the built-in ones; the other languages of the interface show their English names
FRENCH = {"models": "Guide", "ideas": "Idées", "reading": "Lecture", "planning": "Organisation", "writing": "Critique d’écriture"}
FOLDER = {"en": "Advisers", "fr": "Conseillers", "de": "Berater", "es": "Asesores", "it": "Consulenti", "ja": "アドバイザー",
          "pt": "Assessores", "zh": "顾问"}
_timer: threading.Timer | None = None


def move() -> list[str]:
    """The paths of the agents made. Nothing is ever replaced: an agent of that name stays as it is."""
    from . import agents, managed
    from .kokpit_chat import adviser_list
    from .importer import slug
    cfg = config.load_config()
    if cfg.get(DONE) or not (config.workspace() / HOME).is_dir():       # no workspace yet: at a next start
        return []
    if managed.locked().get("agents_page") is False:                    # the organization keeps its agents off
        return []
    french, made = config.language() == "fr", []
    retry = False
    for a in adviser_list():
        name = FRENCH.get(a["id"], a["name"]) if french and a["builtin"] else a["name"]
        try:
            made.append(agents.create(HOME, slug(name), {
                "name": name, "description": a["role"], "avatar": a["avatar"], "sandbox": False,
                "folder": FOLDER[config.language()]})["path"])
        except agents.AgentError as e:
            if e.code != "exists":
                retry = True  # a partial migration must resume on the next start
            log.info("adviser %s: no agent made (%s)", a["id"], e)
    config.replace_config(**{DONE: not retry, **({"agents_page": True} if made else {})})
    return made


def _run() -> None:
    try:
        move()
    except Exception:                 # tried again at the next start
        log.exception("the advisers could not be made agents")


def start() -> None:
    global _timer
    stop()
    if not config.load_config().get(DONE):
        _timer = threading.Timer(WAIT_S, _run)
        _timer.daemon = True
        _timer.start()


def stop() -> None:
    global _timer
    if _timer:
        _timer.cancel()
        _timer = None
