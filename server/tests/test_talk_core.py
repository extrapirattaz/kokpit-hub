"""Conversations with a model: the front (core/src/talk.rs, store.rs, context.rs) and Python alone must give the page, the
model and the database the same things. The same conversations, drawn at random, are played on both, with a model server
that also answers badly. KOKPIT_TALK_SEED draws others."""
from __future__ import annotations

import json
import os
import random
import re
import signal
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from maxxing import config
from maxxing import kokpit_access as access

from test_corelink import CORE, Hub

pytestmark = pytest.mark.skipif(not CORE.is_file() or os.name != "posix", reason="kokpit-core is not there")
SEED = int(os.environ.get("KOKPIT_TALK_SEED", "1"))
SMALL, LARGE = "small:1b", "large:1b"
WINDOWS = {SMALL: 12_000, LARGE: 64_000}
H = {"X-Kokpit": "1"}
OWNER = "the owner"


class Model:
    """A model server. `script(n, body)` says how it answers its n-th request: a status, or the pieces of its stream."""

    def __init__(self, script) -> None:
        self.asked: list[dict] = []
        me = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, data) -> None:
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._json({"version": "9"} if self.path == "/api/version" else
                           {"models": [{"name": n, "size": 1, "details": {}} for n in WINDOWS]} if self.path == "/api/tags" else {"models": []})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path != "/v1/chat/completions":
                    n = WINDOWS.get(body.get("model") or body.get("name"), 0)
                    return self._json({"capabilities": ["completion", "tools"], "parameters": f"num_ctx {n}", "model_info": {"x.context_length": n}})
                me.asked.append(body)
                answer = script(len(me.asked), body)
                if isinstance(answer, int):
                    self.send_response(answer)
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                if None in answer:                     # cut short: less than announced
                    self.send_header("Content-Length", "1000000")
                self.end_headers()
                try:
                    for piece in answer:
                        if isinstance(piece, float):
                            time.sleep(piece)
                        elif piece:
                            self.wfile.write(piece)
                            self.wfile.flush()
                except OSError:
                    pass
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"


def event(delta: dict | None = None, **more) -> bytes:
    return b"data: " + json.dumps({**({"choices": [{"index": 0, "delta": delta}]} if delta is not None else {}), **more},
                                  ensure_ascii=False).encode() + b"\n\n"


def words(*said: str) -> list[bytes]:
    return [*(event({"content": w}) for w in said), event({}, usage={"total_tokens": 100}), b"data: [DONE]\n\n"]


class Side:
    """A hub, its model server and its people."""

    def __init__(self, tmp, core: str, script) -> None:
        self.mp = pytest.MonkeyPatch()
        for d in ("state", "ws", "files"):
            (tmp / d).mkdir(parents=True)
        self.state, self.model = tmp / "state", Model(script)
        self.here()
        self.mp.setenv("MAXXING_OLLAMA_URL", self.model.url)
        config.save_config({"workspace": str(tmp / "ws"), "files_root": str(tmp / "files"), "upload_min_free_mb": 0,
                            "local_models_feature": True, "timezone": "Europe/Paris"})
        self.hub = Hub({"tmp": tmp}, self.mp, core=core)
        self.people: dict[str, str] = {}

    def here(self) -> None:
        self.mp.setattr(config, "STATE", self.state)
        self.mp.setenv("MAXXING_STATE", str(self.state))

    def member(self, name: str, **changes) -> str:
        self.here()
        mid = access.add_member(name)["id"]
        access.update_member(mid, {"models": list(WINDOWS), "daily_tokens": 0, "features": list(access.FEATURES), **changes})
        self.people[name] = access.pair(access.new_code(mid), "Phone")
        return mid

    def call(self, who: str, method: str, path: str, **kw) -> httpx.Response:
        """`path` after the root of this person's conversations."""
        owner = who == OWNER
        return self.hub.http.request(method, ("/api/kokpit/talk" if owner else "/kokpit/api/chats") + path,
                                     cookies=self.hub.cookies if owner else {"kk_device": self.people[who]}, headers=H, **kw)

    def stream(self, who: str, cid: str, lines: list, **body):
        """An answer read in a thread, its lines as they come."""
        def read() -> None:
            with httpx.stream("POST", f"http://127.0.0.1:{self.hub.port}/kokpit/api/chats/{cid}/messages", timeout=60, headers=H,
                              cookies={"kk_device": self.people[who]}, json={"text": "Go", "model": LARGE, **body}) as r:
                for line in r.iter_lines():
                    lines.append(json.loads(line))
        t = threading.Thread(target=read, daemon=True)
        t.start()
        return t

    def rows(self, sql: str, *args) -> list[tuple]:
        with sqlite3.connect(self.state / "kokpit.db", timeout=10) as c:
            return c.execute(sql, args).fetchall()

    def close(self) -> None:
        if self.hub.p.poll() is None:
            self.hub.stop()
        self.model.srv.shutdown()
        self.mp.undo()



# ---- the same on both ---------------------------------------------------------------------------
def odd_model(seed: int):
    """Mostly sensible answers; every request gets its own draw, the same on both sides."""
    def script(n: int, body: dict):
        rnd = random.Random(f"{seed}/{n}")
        roll = rnd.random()
        if roll < 0.06:
            return rnd.choice([400, 422, 500])
        if roll < 0.10:
            return [event({"content": "Cut "}), event({"content": "short"}), None]
        if roll < 0.13:
            return []
        out = [b": hello\n\n"] if rnd.random() < 0.2 else []
        if rnd.random() < 0.2:
            out.append(event({rnd.choice(["reasoning", "reasoning_content"]): "Let me think… " * rnd.randint(1, 30)}))
        for _ in range(rnd.randint(0 if body.get("tools") else 1, 6)):
            out.append(event({"content": rnd.choice(["Hello ", "é\u2028è ", "🙂", "line\nline ", "`code` ", "x" * rnd.randint(1, 3000)])}))
            if rnd.random() < 0.1:
                out.append(rnd.choice([b"data: {broken\n\n", b"data: [1]\n\n", b"event: x\n\n", b"\n", event(None, choices=[]), event({"content": None})]))
        if body.get("tools") and rnd.random() < 0.6:
            for i in range(rnd.randint(1, 3)):
                name, args = rnd.choice([
                    ("search_conversation", {"words": rnd.choice(["question 3", "a", "été", "nothing like it"])}),
                    ("read_conversation", {"first": rnd.randint(-1, 9), "last": rnd.choice([3, "8", 99])}), ("read_conversation", {"first": "x"}),
                    ("open_page", {"url": "http://127.0.0.1/"}), ("no_such_tool", {}), ("open_screen", {"screen": "people"}),
                    ("list_models", {"mode": "chat"}), ("prepare_conversation", {"mode": "chat", "model": LARGE, "message": "Do it"})])
                raw = json.dumps(args)
                cut = rnd.randint(0, len(raw))
                out.append(event({"tool_calls": [{"index": i, **({"id": f"c{n}{i}"} if rnd.random() < 0.8 else {}),
                                                  "function": {"name": name, "arguments": raw[:cut]}}]}))
                out.append(event({"tool_calls": [{"index": i, "function": {"arguments": raw[cut:] if rnd.random() < 0.95 else "}"}}]}))
        if rnd.random() < 0.7:
            out.append(event(rnd.choice([None, {}]), usage={"total_tokens": rnd.randint(1, 900)}))
        out.append(rnd.choice([b"data: [DONE]\n\n", b"", event({"content": "the end"}).rstrip(b"\n")]))
        return [x.replace(b"\n", b"\r\n") for x in out] if rnd.random() < 0.2 else out
    return script


DATE = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d")


def play(side: Side, seed: int, steps: int) -> list:
    """The same draws on each side; what the page, the model and the database got."""
    rnd, seen, ids = random.Random(seed), [], {}
    side.member("Sam")
    side.member("Ana", daily_tokens=6_000, features=["chat", "advisers"])
    side.member("Leo", models=[SMALL])
    people = [OWNER, "Sam", "Ana", "Leo"]
    for i in range(steps):
        who = rnd.choice(people)
        mine = [k for k in ids if k[0] == who]
        what = rnd.choice(["new", "ask", "ask", "ask", "ask", "prepare", "fill", "read", "list", "hide"] if mine else ["new"])
        model, key = rnd.choice([SMALL, SMALL, LARGE, "gone:1b"] if rnd.random() < 0.4 else [SMALL]), rnd.choice(mine) if mine else None
        if what == "new":
            mode = rnd.choice(["chat", "work", "advisers"])
            r = side.call(who, "POST", "", json={"mode": mode, "adviser": "ideas" if mode == "advisers" else ""})
            if r.status_code == 200:
                ids[(who, i)] = r.json()["id"]
        elif what == "ask":
            more = {"documents": [{"name": "a]b.txt", "text": "doc " * rnd.randint(1, 500)}]} if rnd.random() < 0.2 else {}
            r = side.call(who, "POST", f"/{ids[key]}/messages", json={"text": rnd.choice(["Hi", "  Été 🙂 ", "x" * 9_000, ""]), "model": model,
                                                                      "control": rnd.random() < 0.5, **more})
        elif what == "prepare":
            r = side.call(who, "POST", f"/{ids[key]}/prepare", json={"model": model})
        elif what == "fill":                           # a long conversation, some of it unusual
            size = rnd.choice([200, 2_000, 9_000])
            with sqlite3.connect(side.state / "kokpit.db", timeout=10) as c:
                for n in range(rnd.randint(2, 24)):
                    c.execute("INSERT INTO messages(chat, role, content, model, created) VALUES(?,?,?,?,?)",
                              (ids[key], "user" if n % 2 == 0 or rnd.random() < 0.1 else "assistant", f"question {n} é " + "q" * size, "", 1_790_000_000 + n))
            continue
        elif what == "read":
            r = side.call(who, "GET", rnd.choice([f"/{ids[key]}", f"/{ids[key]}", "/00", "/no-id"]))
        elif what == "list":
            r = side.call(who, "GET", "")
        else:
            r = side.call(rnd.choice(people), "DELETE", f"/{ids[key]}")
        kind = r.headers["content-type"]
        got = [json.loads(x) for x in r.text.split("\n") if x] if "ndjson" in kind else r.json()
        if what == "list" and r.status_code == 200:    # those of a same second come by id, which is drawn by each side
            got = sorted(got["chats"] if isinstance(got, dict) else got, key=lambda c: list(ids.values()).index(c["id"]))
        seen.append((i, who, what, r.status_code, kind, got))
    names = {v: f"{k[0]} {k[1]}" for k, v in ids.items()}
    seen.append(side.rows("SELECT member, tokens FROM usage JOIN members ON id=member ORDER BY name") and
                side.rows("SELECT name, tokens FROM usage JOIN members ON id=member ORDER BY name"))
    for table, fields in (("messages", "role, content, model"), ("notes", "text, model"), ("chats", "title, hidden")):
        at = "id" if table == "chats" else "chat"
        seen.append(sorted((names[r[0]], *r[1:]) for r in side.rows(f"SELECT {at}, {fields} FROM {table} ORDER BY rowid")))
    seen.append([json.loads(DATE.sub("DATE", json.dumps(b))) for b in side.model.asked])
    return json.loads(re.sub("|".join(names) or "^$", lambda m: names[m[0]], re.sub(r'"(created|updated)": \d+', r'"\1": 0', json.dumps(seen))))


def _first(a, b, where: str = "") -> str:
    """The first place where they differ."""
    if type(a) is type(b) and isinstance(a, (list, dict)):
        for k in range(max(len(a), len(b))) if isinstance(a, list) else sorted({*a, *b}):
            x, y = ((v[k] if (k in v if isinstance(v, dict) else k < len(v)) else "(nothing)") for v in (a, b))
            if x != y:
                return _first(x, y, f"{where}[{k!r}]")
    at = next((i for i, (x, y) in enumerate(zip(str(a), str(b))) if x != y), 0)
    return f"{where}: front {str(a)[max(at - 80, 0):at + 200]!r}, Python {str(b)[max(at - 80, 0):at + 200]!r}"


@pytest.mark.parametrize("draw", range(4))
def test_the_front_answers_as_python_does(tmp_path, draw):
    seed, got = SEED * 100 + draw, {}
    for name, core in (("rust", str(CORE)), ("python", "0")):
        side = Side(tmp_path / name, core, odd_model(seed))
        try:
            got[name] = play(side, seed, 45)
            log = side.hub.log
            log.seek(0)
            assert "Traceback" not in (text := log.read()), text[-3000:]
        finally:
            side.close()
    assert len(got["rust"]) == len(got["python"])
    for a, b in zip(got["rust"], got["python"]):
        assert a == b, _first(a, b)
    kinds = {k for x in got["rust"][:-5] if isinstance(x[5], list) for line in x[5] for k in line}
    assert {"delta", "done"} <= kinds, kinds


# ---- what only the front does ---------------------------------------------------------------------
def slow(n: int, body: dict):
    return [*(x for i in range(60) for x in (event({"content": f"w{i} "}), 0.1)), event({}, usage={"total_tokens": 100})]


@pytest.fixture
def side(tmp_path):
    s = Side(tmp_path / "hub", str(CORE), slow)
    yield s
    s.close()


def _said(lines: list) -> str:
    return "".join(x.get("delta", "") for x in lines)


def _new(side: Side, who: str) -> str:
    return side.call(who, "POST", "", json={"mode": "chat"}).json()["id"]


def test_an_answer_goes_on_while_python_starts_again(side):
    side.member("Sam")
    cid, lines = _new(side, "Sam"), []
    t = side.stream("Sam", cid, lines)
    side.hub.until(lambda: len(lines) > 5)
    before = side.hub.python()
    os.kill(before, signal.SIGKILL)
    assert side.call("Sam", "GET", f"/{cid}").json()["messages"][0]["content"] == "Go"      # read without Python
    t.join(30)
    assert lines[-1] == {"done": True, "tokens": 100} and "w59" in _said(lines)
    assert side.call("Sam", "GET", f"/{cid}").json()["messages"][-1]["content"] == _said(lines)
    side.hub.until(lambda: side.hub.python() != before)


def test_leaving_and_stopping_the_server_keep_what_was_written(side):
    side.member("Sam")
    side.member("Ana")
    for who, leave in (("Sam", True), ("Ana", False)):
        cid = _new(side, who)
        if leave:
            with httpx.stream("POST", f"http://127.0.0.1:{side.hub.port}/kokpit/api/chats/{cid}/messages", headers=H,
                              cookies={"kk_device": side.people[who]}, json={"text": "Go", "model": LARGE}) as r:
                first = json.loads(next(r.iter_lines()))["delta"]
        else:
            lines: list = []
            side.stream(who, cid, lines)
            side.hub.until(lambda: len(lines) > 5)
            first = _said(lines)
            assert side.hub.stop() == 0
        kept = "SELECT content FROM messages WHERE chat=? AND role='assistant'"
        side.hub.until(lambda: side.rows(kept, cid))
        assert side.rows(kept, cid)[0][0].startswith(first) and "w59" not in side.rows(kept, cid)[0][0]
        assert side.rows("SELECT tokens FROM usage JOIN members ON id=member WHERE name=?", who)[0][0] > 0


def test_a_paused_member_stops_within_seconds(side):
    mid = side.member("Sam")
    cid, lines = _new(side, "Sam"), []
    t = side.stream("Sam", cid, lines)
    side.hub.until(lambda: lines)
    access.update_member(mid, {"paused": True})
    t.join(4)
    assert not t.is_alive() and lines[-1]["error"] == "paused" and "w59" not in _said(lines)


def test_two_write_and_the_next_waits_its_turn(side):
    names = ["Sam", "Ana", "Leo", "Zoe"]
    people = {n: side.member(n, priority=1 if n == "Zoe" else 3) for n in names}
    lines: dict = {n: [] for n in names}

    def activity() -> dict:
        return {m["name"]: m["activity"] for m in side.hub.get("/api/kokpit").json()["members"]}
    for i, n in enumerate(names):
        side.stream(n, _new(side, n), lines[n])
        side.hub.until(lambda: lines[n])
    assert "delta" in lines["Sam"][0] and lines["Leo"][0] == {"queued": 1} and lines["Zoe"][0] == {"queued": 1}
    side.hub.until(lambda: activity() == {"Sam": "writing", "Ana": "writing", "Leo": "waiting 2", "Zoe": "waiting 1"})
    second = side.call("Sam", "POST", f"/{_new(side, 'Sam')}/messages", json={"text": "Me too", "model": LARGE})
    assert json.loads(second.text)["error"] == "busy"
    access.remove_member(people["Zoe"])                # she leaves the queue: the next one is served
    side.hub.until(lambda: lines["Zoe"][-1].get("error") == "auth_required" and lines["Leo"][-1].get("done"), 40)
    side.hub.until(lambda: set(activity().values()) == {""})


def test_a_silent_model_does_not_look_like_a_dead_connection(tmp_path):
    side = Side(tmp_path / "hub", str(CORE), lambda n, body: [17.0, *words("Hello")])
    try:
        side.member("Sam")
        r = side.call("Sam", "POST", f"/{_new(side, 'Sam')}/messages", json={"text": "Go", "model": LARGE}, timeout=16)
        assert [json.loads(x) for x in r.text.split("\n") if x] == [{"delta": "Hello"}, {"done": True, "tokens": 100}]
        assert r.text.startswith("\n")
    finally:
        side.close()


def test_a_visitor_never_gets_a_plan(side):
    side.member("Sam")
    cid = _new(side, "Sam")
    url = f"http://127.0.0.1:{side.hub.port}/kokpit/api/chats/{cid}/prepare"
    r = httpx.post(url, headers={**H, "x-kokpit-core-plan": "1"}, cookies={"kk_device": side.people["Sam"]}, json={"model": LARGE})
    assert json.loads(r.text) == {"done": True, "tokens": 0} and "x-kokpit-core-plan" not in r.headers
    assert httpx.post(url, cookies={"kk_device": side.people["Sam"]}, json={"model": LARGE}).json()["error"] == "csrf"
    assert httpx.delete(url.removesuffix("/prepare"), cookies={"kk_device": side.people["Sam"]}).json()["error"] == "csrf"
    assert httpx.get(url.removesuffix("/prepare"), cookies={"kk_device": "x"}).json()["error"] == "auth_required"


def test_one_answer_at_a_time_whoever_carries_it(side):
    side.member("Sam")
    first, second, lines = _new(side, "Sam"), _new(side, "Sam"), []
    t = side.stream("Sam", first, lines)
    side.hub.until(lambda: lines)
    for path in (f"/{second}/%6Dessages", f"/{second}/messages"):      # the same address, written another way
        r = side.call("Sam", "POST", path, json={"text": "Me too", "model": LARGE})
        assert json.loads(r.text)["error"] == "busy", (path, r.text)
    t.join(30)
    assert lines[-1].get("done")
    r = side.call("Sam", "POST", f"/{second}/messages", json={"text": "Now", "model": "gone:1b"})
    assert json.loads(r.text)["error"] != "busy"


def test_stopping_while_python_is_away_keeps_the_answer(side):
    side.member("Sam")
    cid, lines = _new(side, "Sam"), []
    side.stream("Sam", cid, lines)
    side.hub.until(lambda: len(lines) > 5)
    for _ in range(2):                                 # the second time, the front waits before it starts it again
        gone = side.hub.python()
        os.kill(gone, signal.SIGKILL)
        side.hub.until(lambda: side.hub.python() != gone)
    said = _said(lines)
    side.hub.stop()
    kept = side.rows("SELECT content FROM messages WHERE chat=? AND role='assistant'", cid)
    assert kept and kept[0][0].startswith(said)
    assert side.rows("SELECT tokens FROM usage")[0][0] > 0
