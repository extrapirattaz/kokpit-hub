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
import secrets
import sqlite3
import time
from contextlib import contextmanager
from typing import Iterator

from . import config

FEATURES = ("chat", "work", "code", "advisers")
CODE_TTL = 15 * 60
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"   # no 0/O, 1/I/L, U
SEEN_EVERY = 60
MAX_CHATS = 500                                    # conversations kept per member
MAX_MEMBERS = 100
MAX_STORED = 20_000_000                              # characters of conversation kept per member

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
"""


class Refused(Exception):
    """A rule said no: `status` and `code` become the HTTP answer."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    """One connection per operation, committed on success."""
    path = config.STATE / "kokpit.db"
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        c.executescript(SCHEMA)
        with c:
            yield c
    finally:
        c.close()


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def today() -> str:
    from .sessions import store
    return store.day_of(time.time())


def _name(value: object) -> str:
    name = " ".join(str(value or "").split())[:40]
    if not name:
        raise Refused(422, "invalid", "A name is needed")
    return name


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
            "daily_tokens": row["daily_tokens"]}


def _require(c: sqlite3.Connection, mid: str) -> sqlite3.Row:
    row = c.execute("SELECT * FROM members WHERE id=? AND removed=0", (mid,)).fetchone()
    if row is None:
        raise Refused(404, "not_found", "No such member")
    return row


def add_member(name: str) -> dict:
    """A new member may chat and ask the advisers; no model is allowed until the owner ticks one."""
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM members WHERE removed=0").fetchone()[0] >= MAX_MEMBERS:
            raise Refused(409, "too_many", f"At most {MAX_MEMBERS} members")
        mid = secrets.token_hex(8)
        c.execute("INSERT INTO members(id, name, features, models, daily_tokens, created) VALUES(?,?,?,?,?,?)",
                  (mid, _name(name), json.dumps(["chat", "advisers"]), "[]", 200_000, int(time.time())))
        return _member(_require(c, mid))


def update_member(mid: str, changes: dict) -> dict:
    sets: dict[str, object] = {}
    if "name" in changes:
        sets["name"] = _name(changes["name"])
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
    with db() as c:
        _require(c, mid)
        for key, value in sets.items():            # keys are the fixed names above, never the client's
            c.execute(f"UPDATE members SET {key}=? WHERE id=?", (value, mid))
        return _member(_require(c, mid))


def remove_member(mid: str) -> None:
    """Their devices and codes go; their conversations stay in the database."""
    with db() as c:
        _require(c, mid)
        c.execute("UPDATE members SET removed=1 WHERE id=?", (mid,))
        c.execute("DELETE FROM devices WHERE member=?", (mid,))
        c.execute("DELETE FROM codes WHERE member=?", (mid,))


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


def member_of(token: str | None) -> dict:
    """The member behind a device token; refused when unknown, removed or paused."""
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
        if row["paused"] or _paused_all(c):
            raise Refused(403, "paused", "The owner paused access")
        m = _member(row)
        m["used_today"] = _used(c, m["id"])
    return m


def forget_device(token: str) -> None:
    with db() as c:
        c.execute("DELETE FROM devices WHERE token=?", (_hash(token),))


def check(member: dict, feature: str, model: str | None = None) -> None:
    if feature not in member["features"]:
        raise Refused(403, "blocked", f"The owner did not allow {feature!r}")
    if model is not None and member["models"] is not None and model not in member["models"]:
        raise Refused(403, "blocked", "The owner did not allow this model")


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


# ---- conversations: every query is filtered by member -------------------------------------------
def chats(mid: str) -> list[dict]:
    with db() as c:
        return [dict(r) for r in c.execute(
            "SELECT id, mode, adviser, title, updated FROM chats WHERE member=? AND hidden=0 "
            "ORDER BY updated DESC, id LIMIT 100", (mid,))]


def new_chat(mid: str, mode: str, adviser: str = "") -> dict:
    cid = secrets.token_hex(8)
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM chats WHERE member=?", (mid,)).fetchone()[0] >= MAX_CHATS:
            raise Refused(409, "too_many", "Too many conversations: ask the owner")
        c.execute("INSERT INTO chats(id, member, mode, adviser, title, updated) VALUES(?,?,?,?,?,?)",
                  (cid, mid, mode, adviser, "New conversation", int(time.time())))
    return {"id": cid, "mode": mode, "adviser": adviser, "title": "New conversation"}


def chat(mid: str, cid: str) -> dict:
    with db() as c:
        row = c.execute("SELECT id, mode, adviser, title FROM chats WHERE id=? AND member=? AND hidden=0",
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
