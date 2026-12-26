"""Kokpit, the Debug page: what the local models are doing now and what went wrong, in one place.

Nothing is stored here: the figures come from the relay of stats mode (kokpit_stats.py), the failures from the sessions,
the scheduled tasks, the harnesses and the services, the lines from the journal (logsearch.py). Every text goes through
logs.redact before it leaves: the page has a button that copies the whole of it. Never the words of a conversation."""
from __future__ import annotations

import logging
import subprocess
import time

from . import config, crons, engines, health, kokpit_services, kokpit_stats, logsearch
from .logs import redact

log = logging.getLogger("maxxing.kokpit_debug")
SHOWN = 50
LINES = 200
TEXT = 500
TAIL_BYTES = 65_536
FIGURES = ("at", "model", "status", "ttft_ms", "gen_ms", "ms", "in", "out", "cached", "messages", "tools", "stop")
UNITS = [health.SELF_UNIT, "maxxing-*"]                # the server, then each turn and each job
RUNNING, FAILED = "running", "error"


def _text(v: object) -> str:
    return redact(str(v or ""))[:TEXT]


def _part(name: str, read, empty):
    """One part that cannot be read never hides the others: the page says which."""
    try:
        return read()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as e:
        log.warning("debug: %s cannot be read: %r", name, e)
        return empty


def _sessions(after: float) -> dict:
    from .sessions import store
    metas = [m for m in map(store.read_cached, store.list_ids()) if m]
    row = lambda m: {"id": m["id"], "title": _text(m.get("title"))[:120], "model": m.get("model") or "",  # noqa: E731
                     "harness": m.get("engine") or "", "at": float(m.get("updated") or 0), "error": _text(m.get("error"))}
    metas.sort(key=lambda m: -float(m.get("updated") or 0))
    return {"running": [row(m) for m in metas if m.get("state") == RUNNING][:SHOWN],
            "failed": [row(m) for m in metas if m.get("state") == FAILED and float(m.get("updated") or 0) >= after][:SHOWN]}


def _calls(after: float) -> dict:
    """The requests to the local models: those under way, and those a model refused. Empty while stats mode is off."""
    live, refused = [], []
    for f in (config.STATE / "meter").glob("*.json") if kokpit_stats.on() else ():
        kept = config.read_json(f, None)
        if not isinstance(kept, dict):
            continue
        row = lambda c: {"key": f.stem, **{k: c.get(k) for k in FIGURES}}                                  # noqa: E731
        if time.time() - float(kept.get("at") or 0) <= kokpit_stats.LIVE_S:
            live += [row(c) for c in kept.get("live") or []]
        refused += [row(c) for c in kept.get("calls") or [] if (c.get("status") or 0) >= 400 and (c.get("at") or 0) >= after]
    newest = lambda rows: sorted(rows, key=lambda c: -(c["at"] or 0))[:SHOWN]                               # noqa: E731
    return {"live": newest(live), "refused": newest(refused)}


def _jobs(after: float) -> list[dict]:
    return [{"id": r.get("cron_id") or "", "name": _text(r.get("name") or r.get("cron_id"))[:120], "at": r["at"],
             "code": r.get("code"), "error": redact(str(r.get("output_tail") or ""))[-TEXT:]}
            for r in crons.read_runs(None, crons.MAX_RUNS) if not r.get("ok") and float(r.get("at") or 0) >= after][:SHOWN]


def _runner(after: float, q: str) -> list[str]:
    """What the turns said when they do not run as units (a server without root): a file, its lines have no date."""
    path = config.STATE / "logs" / "runner.log"
    if not path.is_file() or path.stat().st_mtime < after:
        return []
    with open(path, "rb") as f:
        f.seek(max(path.stat().st_size - TAIL_BYTES, 0))
        lines = redact(f.read().decode("utf-8", "replace")).splitlines()
    return [x[:logsearch.LINE_MAX] for x in lines if x.strip() and q.casefold() in x.casefold()][-LINES:]


def overview(since: str = "24h", level: str = "warning", q: str = "") -> dict:
    """`since`, `level`: those of logsearch (ValueError otherwise). `q` filters the lines of the logs only."""
    if since not in logsearch.SINCE or level not in logsearch.LEVELS:
        raise ValueError("since or level")
    after = time.time() - logsearch.SINCE[since]
    found = _part("journal", lambda: logsearch.search(UNITS, lines=LINES, since=since, level=level, q=q), {"rows": []})
    served = _part("services", kokpit_services.overview, {"services": []})["services"]
    return {"at": time.time(), "stats": kokpit_stats.on(),
            **_part("sessions", lambda: _sessions(after), {"running": [], "failed": []}),
            **_part("calls", lambda: _calls(after), {"live": [], "refused": []}),
            "jobs": _part("scheduled tasks", lambda: _jobs(after), []),
            "harnesses": {k: _text(v) for k, v in _part("harnesses", engines.problems, {}).items()},
            "services": [{k: s[k] for k in ("key", "name", "up", "state")} for s in served],
            "runner": _part("runner.log", lambda: _runner(after, q), []),
            "lines": [{**r, "text": redact(r["text"])} for r in found["rows"]]}
