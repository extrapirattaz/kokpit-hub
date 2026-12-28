"""Kokpit: people other than the owner. A member is not a Harness user: they never get the owner's sign-in cookie,
so every Harness route refuses them. They have their own token, their own routes (api/kokpit.py, under /kokpit/) and
their own store, a SQLite file in the state folder.

A member talks to local models only: no tool, no file of the server, no memory of the owner. The owner sets what each
one may use (features, models, tokens a day), pauses them or everyone, and revokes their devices.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator
from zoneinfo import ZoneInfo

from . import config, kokpit_stats, security

CHAT_MODES = ("chat", "work", "code", "advisers")    # the modes of a conversation kept in kokpit.db
# tools: Work with tools, always in a sandbox that goes with the conversation (api/kokpit.py, talk-tools)
FEATURES = (*CHAT_MODES, "tools")
CODE_TTL = 15 * 60
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"   # no 0/O, 1/I/L, U
SEEN_EVERY = 60
MAX_CHATS = 500                                    # conversations kept per member
MAX_MEMBERS = 100
MAX_STORED = 20_000_000                              # characters of conversation kept per member
PRIORITIES = range(1, 6)                             # 1: answered first when several people wait
HOURS = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")
COLUMNS = {"priority": "INTEGER NOT NULL DEFAULT 3", "hours": "TEXT NOT NULL DEFAULT ''",
           "daily_minutes": "INTEGER NOT NULL DEFAULT 0",   # added after the first release: older databases get them
           "role": "TEXT NOT NULL DEFAULT 'user'", "password": "TEXT NOT NULL DEFAULT ''",
           "advisers": "TEXT", "voice_models": "TEXT"}     # NULL: every adviser / every dictation model
CHAT_COLUMNS = {"project": "TEXT NOT NULL DEFAULT ''"}      # the project it was opened in ("" = none), same reason
ROLES = ("admin", "user")       # an admin signs in to the whole app like the owner; a user gets the member page
MIN_PASSWORD = {"admin": 12, "user": 8}
ADVISER_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
MAX_ADVISERS = 50
MAX_DRAFT = 20_000                                   # a message an adviser prepares (kokpit_tools.py)

SCHEMA = """
CREATE TABLE IF NOT EXISTS members(id TEXT PRIMARY KEY, name TEXT NOT NULL, paused INTEGER NOT NULL DEFAULT 0,
    removed INTEGER NOT NULL DEFAULT 0, features TEXT NOT NULL, models TEXT, daily_tokens INTEGER NOT NULL DEFAULT 0,
    created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY, member TEXT NOT NULL, name TEXT NOT NULL,
    token TEXT NOT NULL UNIQUE, created INTEGER NOT NULL, seen INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS codes(code TEXT PRIMARY KEY, member TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS usage(member TEXT NOT NULL, day TEXT NOT NULL, tokens INTEGER NOT NULL,
    PRIMARY KEY(member, day));
CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, member TEXT NOT NULL, mode TEXT NOT NULL, adviser TEXT NOT NULL,
    title TEXT NOT NULL, hidden INTEGER NOT NULL DEFAULT 0, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT NOT NULL, role TEXT NOT NULL,
    content TEXT NOT NULL, model TEXT NOT NULL, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat, id);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS minutes(member TEXT NOT NULL, day TEXT NOT NULL, minute INTEGER NOT NULL,
    PRIMARY KEY(member, day, minute));
CREATE TABLE IF NOT EXISTS notes(chat TEXT PRIMARY KEY, upto INTEGER NOT NULL, text TEXT NOT NULL, model TEXT NOT NULL,
    created INTEGER NOT NULL);
"""


class Refused(Exception):
    """A rule said no: `status` and `code` become the HTTP answer."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


_ready: tuple | None = None                          # the file whose tables were made or checked


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    """One connection per operation, committed on success."""
    path = config.STATE / "kokpit.db"
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    global _ready
    st = os.stat(path)
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        if not st.st_size or _ready != (str(path), st.st_dev, st.st_ino):       # once per file: a backup put back is another one
            c.executescript(SCHEMA)
            for table, columns in (("members", COLUMNS), ("chats", CHAT_COLUMNS)):
                have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
                for key, kind in columns.items():     # fixed names, never the client's
                    if key not in have:
                        try:
                            c.execute(f"ALTER TABLE {table} ADD COLUMN {key} {kind}")
                        except sqlite3.OperationalError as e:     # another request added it a moment ago
                            if "duplicate column" not in str(e):
                                raise
            _ready = (str(path), st.st_dev, st.st_ino)
        with c:
            yield c
    finally:
        c.close()


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def today() -> str:
    from .sessions import store
    return store.day_of(time.time())


def _clock(when: float) -> str:
    """HH:MM of `when` in the Harness time zone (Settings -> timezone), like the days of `today()`."""
    try:
        zone = ZoneInfo(config.load_config().get("timezone") or "UTC")
    except Exception:  # noqa: BLE001 - unknown zone name: the system's
        return time.strftime("%H:%M", time.localtime(when))
    return datetime.fromtimestamp(when, zone).strftime("%H:%M")


def in_hours(hours: str, clock: str) -> bool:
    """"" : any time. "08:00-21:00", or across midnight "20:00-07:00"; the end minute is outside."""
    if not hours:
        return True
    start, end = hours.split("-")
    return start <= clock < end if start < end else clock >= start or clock < end


def _name(value: object) -> str:
    name = " ".join(str(value or "").split())[:40]
    if not name:
        raise Refused(422, "invalid", "A name is needed")
    return name


def _minutes(c: sqlite3.Connection, mid: str) -> int:
    return c.execute("SELECT COUNT(*) FROM minutes WHERE member=? AND day=?", (mid, today())).fetchone()[0]


def _used(c: sqlite3.Connection, mid: str) -> int:
    row = c.execute("SELECT tokens FROM usage WHERE member=? AND day=?", (mid, today())).fetchone()
    return row["tokens"] if row else 0


def _paused_all(c: sqlite3.Connection) -> bool:
    row = c.execute("SELECT value FROM settings WHERE key='paused_all'").fetchone()
    return bool(row) and row["value"] == "1"


# ---- owner -------------------------------------------------------------------------------------
def _member(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "paused": bool(row["paused"]),
            "features": json.loads(row["features"]),
            "models": None if row["models"] is None else json.loads(row["models"]),
            "daily_tokens": row["daily_tokens"], "priority": row["priority"], "hours": row["hours"],
            "daily_minutes": row["daily_minutes"], "role": row["role"], "has_password": bool(row["password"]),
            "advisers": None if row["advisers"] is None else json.loads(row["advisers"]),
            "voice_models": None if row["voice_models"] is None else json.loads(row["voice_models"])}


def _require(c: sqlite3.Connection, mid: str) -> sqlite3.Row:
    row = c.execute("SELECT * FROM members WHERE id=? AND removed=0", (mid,)).fetchone()
    if row is None:
        raise Refused(404, "not_found", "No such member")
    return row


def _unique(c: sqlite3.Connection, name: str, mid: str = "") -> None:
    """Accounts sign in by name: two people never share one (case and accents as typed)."""
    if c.execute("SELECT 1 FROM members WHERE removed=0 AND id!=? AND lower(name)=lower(?)", (mid, name)).fetchone():
        raise Refused(409, "name_taken", "Another account already has this name")


def _password(value: object, role: str) -> str:
    from .security import hash_password
    if not isinstance(value, str) or len(value) < MIN_PASSWORD[role] or len(value) > 200:
        raise Refused(422, "weak_password", f"Use at least {MIN_PASSWORD[role]} characters")
    return hash_password(value)


def add_member(name: str, password: object = None, role: object = "user") -> dict:
    """A new account may chat and ask the advisers; no model is allowed until the owner ticks one. With a password,
    it signs in by name (an admin to the whole app); without one, its devices pair with a one-time code."""
    if role not in ROLES:
        raise Refused(422, "invalid", f"role: among {', '.join(ROLES)}")
    stored = "" if password in (None, "") else _password(password, str(role))
    if role == "admin" and not stored:
        raise Refused(422, "weak_password", "An admin account needs a password")
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM members WHERE removed=0").fetchone()[0] >= MAX_MEMBERS:
            raise Refused(409, "too_many", f"At most {MAX_MEMBERS} members")
        _unique(c, _name(name))
        mid = secrets.token_hex(8)
        c.execute("INSERT INTO members(id, name, features, models, daily_tokens, created, role, password) "
                  "VALUES(?,?,?,?,?,?,?,?)",
                  (mid, _name(name), json.dumps(["chat", "advisers"]), "[]", 200_000, int(time.time()), role,
                   stored))
        return _member(_require(c, mid))


def _names(value: object, what: str) -> str | None:
    """None: all of them; a list: these only."""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 500 or any(not isinstance(x, str) or len(x) > 200 for x in value):
        raise Refused(422, "invalid", f"{what}: a list of names, or null for all of them")
    return json.dumps(value)


def update_member(mid: str, changes: dict) -> dict:
    sets: dict[str, object] = {}
    if "name" in changes:
        sets["name"] = _name(changes["name"])
    if "role" in changes and changes["role"] not in ROLES:
        raise Refused(422, "invalid", f"role: among {', '.join(ROLES)}")
    if "advisers" in changes:
        sets["advisers"] = _names(changes["advisers"], "advisers")
    if "voice_models" in changes:
        sets["voice_models"] = _names(changes["voice_models"], "voice_models")
    if "paused" in changes:
        sets["paused"] = int(changes["paused"] is True)
    if "features" in changes:
        f = changes["features"]
        if not isinstance(f, list) or any(x not in FEATURES for x in f):
            raise Refused(422, "invalid", f"features: among {', '.join(FEATURES)}")
        sets["features"] = json.dumps(sorted(set(f), key=FEATURES.index))
    if "models" in changes:                        # None: every local model; a list: these only
        m = changes["models"]
        if m is not None and (not isinstance(m, list) or len(m) > 500 or any(not isinstance(x, str) for x in m)):
            raise Refused(422, "invalid", "models: a list of model names, or null for all of them")
        sets["models"] = None if m is None else json.dumps(m)
    if "daily_tokens" in changes:
        n = changes["daily_tokens"]
        if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 10**10:
            raise Refused(422, "invalid", "daily_tokens: 0 (no limit) or a number of tokens")
        sets["daily_tokens"] = n
    if "priority" in changes:
        p = changes["priority"]
        if not isinstance(p, int) or isinstance(p, bool) or p not in PRIORITIES:
            raise Refused(422, "invalid", "priority: 1 (first) to 5")
        sets["priority"] = p
    if "hours" in changes:
        h = changes["hours"]
        if h != "" and not (isinstance(h, str) and HOURS.match(h) and h[:5] != h[6:]):
            raise Refused(422, "invalid", "hours: \"\" (any time) or \"HH:MM-HH:MM\"")
        sets["hours"] = h
    if "daily_minutes" in changes:
        n = changes["daily_minutes"]
        if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 1440:
            raise Refused(422, "invalid", "daily_minutes: 0 (no limit) to 1440")
        sets["daily_minutes"] = n
    with db() as c:
        row = _require(c, mid)
        if "name" in sets:
            _unique(c, str(sets["name"]), mid)
        role = changes.get("role", row["role"])
        if "role" in changes:
            sets["role"] = role
        if changes.get("password") not in (None, ""):
            sets["password"] = _password(changes["password"], role)
        if role == "admin" and not (sets.get("password") or row["password"]):
            raise Refused(422, "weak_password", "An admin account needs a password")
        for key, value in sets.items():            # keys are the fixed names above, never the client's
            c.execute(f"UPDATE members SET {key}=? WHERE id=?", (value, mid))
        if "password" in sets or "role" in sets:   # a new password or role: every device signs in again
            c.execute("DELETE FROM devices WHERE member=?", (mid,))
        member = _member(_require(c, mid))
    if "password" in sets or role != "admin" or sets.get("paused"):      # and an admin's browsers (outside `c`: one lock at a time)
        security.end_signins_of(mid)
    return member


def _by_password(name: object, password: object) -> sqlite3.Row | None:
    """The account behind a name and its password; None when either is wrong (scrypt runs either way)."""
    if not isinstance(name, str) or not isinstance(password, str) or len(password) > 200:
        return None
    with db() as c:
        row = c.execute("SELECT * FROM members WHERE removed=0 AND lower(name)=lower(?) AND password!=''",
                        (" ".join(name.split())[:40],)).fetchone()
    stored = row["password"] if row else "scrypt$16384$8$1$" + "00" * 16 + "$" + "00" * 32   # same time when unknown
    return row if security.verify_password(password, stored) and row is not None else None


def login(name: object, password: object, device_name: object) -> str:
    """A device token for an account that signs in by name and password (the member page)."""
    row = _by_password(name, password)
    if row is None:
        raise Refused(401, "bad_password", "Wrong name or password")
    token, now = secrets.token_urlsafe(32), int(time.time())
    with db() as c:
        c.execute("INSERT INTO devices(id, member, name, token, created, seen) VALUES(?,?,?,?,?,?)",
                  (secrets.token_hex(8), row["id"], " ".join(str(device_name or "").split())[:60] or "Device",
                   _hash(token), now, now))
    return token


def admin_login(name: object, password: object) -> dict | None:
    """The admin account behind a name and password, when it may sign in now (not paused)."""
    row = _by_password(name, password)
    if row is None or row["role"] != "admin" or row["paused"]:
        return None
    return _member(row)


# ---- advisers: the built-in ones (kokpit_chat.ADVISERS) and the owner's own ----------------------
def _setting(c: sqlite3.Connection, key: str, default: object) -> object:
    row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    try:
        return json.loads(row["value"]) if row else default
    except ValueError:
        return default


def _put(c: sqlite3.Connection, key: str, value: object) -> None:
    c.execute("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
              (key, json.dumps(value)))


def advisers_state() -> tuple[dict, list]:
    """(the owner's advisers {id: {name, prompt}}, the ids of the built-in ones he removed)."""
    with db() as c:
        own, gone = _setting(c, "advisers", {}), _setting(c, "advisers_removed", [])
    return (own if isinstance(own, dict) else {}), (gone if isinstance(gone, list) else [])


def save_adviser(aid: object, name: object, prompt: object) -> dict:
    if not isinstance(aid, str) or not ADVISER_ID.match(aid):
        raise Refused(422, "invalid", "id: lowercase letters, digits and dashes")
    if not isinstance(prompt, str) or not 10 <= len(prompt.strip()) <= 4000:
        raise Refused(422, "invalid", "prompt: 10 to 4000 characters")
    with db() as c:
        own = _setting(c, "advisers", {})
        own = own if isinstance(own, dict) else {}
        if aid not in own and len(own) >= MAX_ADVISERS:
            raise Refused(409, "too_many", f"At most {MAX_ADVISERS} advisers")
        own[aid] = {"name": _name(name), "prompt": prompt.strip()}
        _put(c, "advisers", own)
        gone = [g for g in _setting(c, "advisers_removed", []) if g != aid]
        _put(c, "advisers_removed", gone)
    return {"id": aid, **own[aid]}


def remove_adviser(aid: str) -> None:
    """The owner's own one goes; a built-in one is only hidden (it comes back if saved again)."""
    with db() as c:
        own = _setting(c, "advisers", {})
        own = own if isinstance(own, dict) else {}
        own.pop(aid, None)
        _put(c, "advisers", own)
        gone = _setting(c, "advisers_removed", [])
        _put(c, "advisers_removed", sorted({*(gone if isinstance(gone, list) else []), aid}))


def remove_member(mid: str) -> None:
    """Their devices and codes go; their conversations stay in the database."""
    with db() as c:
        _require(c, mid)
        c.execute("UPDATE members SET removed=1 WHERE id=?", (mid,))
        c.execute("DELETE FROM devices WHERE member=?", (mid,))
        c.execute("DELETE FROM codes WHERE member=?", (mid,))
    security.end_signins_of(mid)


def new_code(mid: str) -> str:
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(10))
    with db() as c:
        _require(c, mid)
        c.execute("DELETE FROM codes WHERE member=? OR expires<?", (mid, int(time.time())))
        c.execute("INSERT INTO codes(code, member, expires) VALUES(?,?,?)",
                  (_hash(code), mid, int(time.time()) + CODE_TTL))
    return f"{code[:5]}-{code[5:]}"


def revoke_device(did: str) -> None:
    with db() as c:
        if not c.execute("DELETE FROM devices WHERE id=?", (did,)).rowcount:
            raise Refused(404, "not_found", "No such device")


def paused_all() -> bool:
    with db() as c:
        return _paused_all(c)


def set_paused_all(paused: bool) -> None:
    with db() as c:
        c.execute("INSERT INTO settings(key, value) VALUES('paused_all', ?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value", ("1" if paused else "0",))


def overview() -> list[dict]:
    with db() as c:
        out = []
        for row in c.execute("SELECT * FROM members WHERE removed=0 ORDER BY created, id").fetchall():
            m = _member(row)
            m["used_today"] = _used(c, m["id"])
            m["minutes_today"] = _minutes(c, m["id"])
            m["devices"] = [dict(d) for d in c.execute(
                "SELECT id, name, created, seen FROM devices WHERE member=? ORDER BY created", (m["id"],))]
            out.append(m)
    return out


# ---- member ------------------------------------------------------------------------------------
def pair(code: str, device_name: str) -> str:
    """Trades a one-time code for this device's token."""
    clean = "".join(ch for ch in str(code).upper() if ch in CODE_ALPHABET)
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    with db() as c:
        row = c.execute("SELECT member FROM codes WHERE code=? AND expires>=?", (_hash(clean), now)).fetchone()
        # the delete decides: of two devices sending the same code, one gets it
        if row is None or not c.execute("DELETE FROM codes WHERE code=?", (_hash(clean),)).rowcount:
            raise Refused(401, "bad_code", "This code is wrong, used or too old")
        _require(c, row["member"])
        c.execute("INSERT INTO devices(id, member, name, token, created, seen) VALUES(?,?,?,?,?,?)",
                  (secrets.token_hex(8), row["member"], " ".join(str(device_name).split())[:60] or "Device",
                   _hash(token), now, now))
    return token


def _let_in(c: sqlite3.Connection, row: sqlite3.Row, now: int) -> bool:
    """Refused when paused, outside the allowed hours or out of time. -> this minute already counts in their day."""
    if row["paused"] or _paused_all(c):
        raise Refused(403, "paused", "The owner paused access")
    if not in_hours(row["hours"], _clock(now)):
        raise Refused(403, "outside_hours", f"Allowed hours: {row['hours']}")
    # time of use: each minute with the page open or an answer running counts once
    counted = c.execute("SELECT 1 FROM minutes WHERE member=? AND day=? AND minute=?",
                        (row["id"], today(), now // 60)).fetchone()
    if not counted and row["daily_minutes"] and _minutes(c, row["id"]) >= row["daily_minutes"]:
        raise Refused(429, "time_limit", "Today's time is used up")
    return bool(counted)


def stopped(mid: str) -> str:
    """Why the Work of a member may not go on now, "" = it may. Asked again before each turn (sessions/runner.py): a
    message may have waited since it was let in, while the owner paused them or their tokens ran out."""
    try:
        with db() as c:
            row = _require(c, mid)
            _let_in(c, row, int(time.time()))
            m = {**_member(row), "used_today": _used(c, mid)}
        check(m, "tools")
        tokens_left(m)
    except Refused as e:
        return e.message
    except (sqlite3.Error, OSError) as e:                       # it cannot be known: no
        return f"The rights of this person could not be read: {e}"
    return ""


def member_of(token: str | None, leaving: bool = False) -> dict:
    """The member behind a device token; refused when unknown, removed or paused. `leaving`: only to close what is theirs,
    which a pause or the end of their hours never prevents."""
    if not token:
        raise Refused(401, "auth_required", "Pair this device first")
    now = int(time.time())
    with db() as c:
        d = c.execute("SELECT id, member, seen FROM devices WHERE token=?", (_hash(token),)).fetchone()
        if d is None:
            raise Refused(401, "auth_required", "This device is not paired any more")
        row = _require(c, d["member"])
        if now - d["seen"] > SEEN_EVERY:
            c.execute("UPDATE devices SET seen=? WHERE id=?", (now, d["id"]))
        if not leaving and not _let_in(c, row, now):
            c.execute("INSERT OR IGNORE INTO minutes(member, day, minute) VALUES(?,?,?)", (row["id"], today(), now // 60))
        m = _member(row)
        m["used_today"] = _used(c, m["id"])
        m["minutes_today"] = _minutes(c, m["id"])
    return m


def forget_device(token: str) -> None:
    with db() as c:
        c.execute("DELETE FROM devices WHERE token=?", (_hash(token),))


def check(member: dict, feature: str, model: str | None = None) -> None:
    if feature not in member["features"]:
        raise Refused(403, "blocked", f"The owner did not allow {feature!r}")
    if model is not None and member["models"] is not None and model not in member["models"]:
        raise Refused(403, "blocked", "The owner did not allow this model")


def check_adviser(member: dict, adviser: str) -> None:
    if member.get("advisers") is not None and adviser not in member["advisers"]:
        raise Refused(403, "blocked", "The owner did not allow this adviser")


def tokens_left(member: dict) -> int | None:
    """None: no limit. Refused when today's limit is reached."""
    if not member["daily_tokens"]:
        return None
    left = member["daily_tokens"] - member["used_today"]
    if left <= 0:
        raise Refused(429, "limit", "Today's token limit is reached")
    return left


def add_usage(mid: str, tokens: int) -> None:
    with db() as c:
        c.execute("INSERT INTO usage(member, day, tokens) VALUES(?,?,?) "
                  "ON CONFLICT(member, day) DO UPDATE SET tokens=tokens+excluded.tokens",
                  (mid, today(), max(int(tokens), 0)))


def add_turn(meta: dict) -> int:
    """What the sandbox of a member asked its model for since it was last counted (meta `metered`) goes in their day. -> all
    of it so far."""
    spent = kokpit_stats.spent(meta["id"])
    add_usage(meta["chat_member"], spent - int(meta.get("metered") or 0))
    return spent


# ---- conversations: every query is filtered by member -------------------------------------------
def chats(mid: str) -> list[dict]:
    with db() as c:
        return [dict(r) for r in c.execute(
            "SELECT id, mode, adviser, title, updated, project FROM chats WHERE member=? AND hidden=0 "
            "ORDER BY updated DESC, id LIMIT 100", (mid,))]


def project_chats(project: str) -> list[dict]:
    """The conversations of a project, for its tools (kokpit_project_tools.py): only the owner opens some in a project."""
    with db() as c:
        return [dict(r) for r in c.execute(
            "SELECT id, title FROM chats WHERE project=? AND hidden=0 ORDER BY updated DESC", (project,))]


def new_chat(mid: str, mode: str, adviser: str = "", project: str = "") -> dict:
    cid = secrets.token_hex(8)
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM chats WHERE member=?", (mid,)).fetchone()[0] >= MAX_CHATS:
            raise Refused(409, "too_many", "Too many conversations: ask the owner")
        c.execute("INSERT INTO chats(id, member, mode, adviser, title, updated, project) VALUES(?,?,?,?,?,?,?)",
                  (cid, mid, mode, adviser, "New conversation", int(time.time()), project))
    return {"id": cid, "mode": mode, "adviser": adviser, "title": "New conversation", "project": project}


def chat(mid: str, cid: str) -> dict:
    with db() as c:
        row = c.execute("SELECT id, mode, adviser, title, project FROM chats WHERE id=? AND member=? AND hidden=0",
                        (cid, mid)).fetchone()
        if row is None:
            raise Refused(404, "not_found", "No such conversation")
        messages = [dict(m) for m in c.execute(
            "SELECT role, content, model, created FROM messages WHERE chat=? ORDER BY id", (cid,))]
    return {**dict(row), "messages": messages}


def hide_chat(mid: str, cid: str) -> None:
    """Out of the member's list; the text stays in the database."""
    with db() as c:
        if not c.execute("UPDATE chats SET hidden=1 WHERE id=? AND member=?", (cid, mid)).rowcount:
            raise Refused(404, "not_found", "No such conversation")
    kokpit_stats.forget(cid)


def check_room(mid: str, more: int) -> None:
    """Refused when the member's conversations would take too much of the disk."""
    with db() as c:
        used = c.execute("SELECT COALESCE(SUM(LENGTH(m.content)), 0) FROM messages m JOIN chats h ON m.chat=h.id "
                         "WHERE h.member=?", (mid,)).fetchone()[0]
    if used + more > MAX_STORED:
        raise Refused(409, "full", "Your conversations take too much space: ask the owner")


def add_message(cid: str, role: str, content: str, model: str, title: str = "") -> None:
    now = int(time.time())
    with db() as c:
        c.execute("INSERT INTO messages(chat, role, content, model, created) VALUES(?,?,?,?,?)",
                  (cid, role, content, model, now))
        c.execute("UPDATE chats SET updated=?, title=CASE WHEN title='New conversation' AND ?!='' THEN ? "
                  "ELSE title END WHERE id=?", (now, title, title, cid))


# ---- long conversations (kokpit_context.py) -----------------------------------------------------
def thread(cid: str) -> list[dict]:
    """Every message of a conversation the caller already checked, numbered from 1."""
    with db() as c:
        rows = c.execute("SELECT id, role, content, model, created FROM messages WHERE chat=? ORDER BY id", (cid,))
        return [{"n": n, **dict(r)} for n, r in enumerate(rows, 1)]


def head(cid: str) -> dict | None:
    with db() as c:
        row = c.execute("SELECT id, mode, adviser, title FROM chats WHERE id=?", (cid,)).fetchone()
    return dict(row) if row else None


def notes(cid: str) -> dict | None:
    """{upto: id of the last message they cover, text, model}."""
    with db() as c:
        row = c.execute("SELECT upto, text, model FROM notes WHERE chat=?", (cid,)).fetchone()
    return dict(row) if row else None


def save_notes(cid: str, upto: int, text: str, model: str) -> None:
    with db() as c:
        c.execute("INSERT INTO notes(chat, upto, text, model, created) VALUES(?,?,?,?,?) ON CONFLICT(chat) DO UPDATE SET "
                  "upto=excluded.upto, text=excluded.text, model=excluded.model, created=excluded.created",
                  (cid, upto, text, model, int(time.time())))


def folder_of(mid: str) -> str:
    """Where this person's conversations are also kept as files ("" = nowhere)."""
    with db() as c:
        folders = _setting(c, "folders", {})
    return str(folders.get(mid) or "") if isinstance(folders, dict) else ""


def set_folder(mid: str, path: str) -> None:
    """Set on the server only (docs/kokpit/MEMBERS.md): no route takes a path from a page."""
    with db() as c:
        folders = _setting(c, "folders", {})
        _put(c, "folders", {**(folders if isinstance(folders, dict) else {}), mid: path})
