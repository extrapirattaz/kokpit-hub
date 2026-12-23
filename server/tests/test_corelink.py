"""The server behind its Rust front (core/, corelink.py): real processes, a real port, real falls."""
import gzip
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

from maxxing import bodylimit, config, corelink, security
from maxxing.sessions import store

CORE = config.CODE / "core" / "bin" / f"kokpit-core-{platform.machine()}"
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux") or not CORE.is_file(), reason="no front for this machine")


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Hub:
    def __init__(self, mx: dict, monkeypatch, cwd=Path(__file__).parents[1], start=(sys.executable, "-m", "maxxing"), core=str(CORE)) -> None:
        self.port = _port()
        dist = mx["tmp"] / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<html><script>go()</script>the page</html>")
        (dist / "assets" / "a.js").write_text("1;" * 2000)
        security.set_password("correct horse battery")
        self.cookies = {security.COOKIE: security.make_cookie()}
        env = {**os.environ, "KOKPIT_CORE": core, "MAXXING_WEB_DIST": str(dist), "XDG_RUNTIME_DIR": str(mx["tmp"]),
               "MAXXING_CRONTAB_FILE": str(mx["tmp"] / "crontab"), "MAXXING_CLAUDE_UPDATE": "0", "MAXXING_LICENSE_PING": "0",
               "MAXXING_AUTH_CHECK": "0", "MAXXING_SYSTEM_TZ": "0", "MAXXING_NO_TELEMETRY": "1", "HOME": str(mx["tmp"])}
        self.log = open(mx["tmp"] / "hub.log", "w+")
        self.p = subprocess.Popen([*start, "serve", "--port", str(self.port), "--host", "127.0.0.1"],
                                  env=env, stdout=self.log, stderr=self.log, cwd=cwd)
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=30, headers={"X-Maxxing": "1"})
        self.until(lambda: self.get("/api/sessions").status_code == 200)

    def get(self, path: str, **kw):
        return self.http.get(path, cookies=self.cookies, **kw)

    def python(self) -> int:
        """The process id of the server behind."""
        return int(Path(f"/proc/{self.p.pid}/task/{self.p.pid}/children").read_text().split()[0])

    def until(self, ok, seconds: float = 25) -> None:
        end = time.monotonic() + seconds
        while True:
            try:
                if ok():
                    return
            except (httpx.HTTPError, OSError, IndexError):
                pass
            if time.monotonic() > end:
                self.log.seek(0)
                raise AssertionError(self.log.read()[-3000:] or "nothing in the log")
            time.sleep(0.05)

    def stop(self) -> int:
        self.p.send_signal(signal.SIGTERM)
        return self.p.wait(15)


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    """One hub for the tests that do not break it."""
    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp("hub")
    mx = {"tmp": tmp}
    for d in ("state", "ws", "files"):
        (tmp / d).mkdir()
    mp.setattr(config, "STATE", tmp / "state")
    mp.setenv("MAXXING_STATE", str(tmp / "state"))
    config.save_config({"workspace": str(tmp / "ws"), "files_root": str(tmp / "files"), "upload_min_free_mb": 0})
    h = Hub(mx, mp)
    yield h
    h.stop()
    mp.undo()


@pytest.fixture
def hub(mx, monkeypatch):
    h = Hub(mx, monkeypatch)
    yield h
    if h.p.poll() is None:
        h.stop()


def test_the_front_holds_the_port_and_python_is_its_child(shared):
    assert Path(f"/proc/{shared.p.pid}/exe").resolve() == CORE.resolve()
    assert "python" in Path(f"/proc/{shared.python()}/exe").resolve().name


def test_the_page_and_its_headers(shared):
    r = shared.http.get("/projects/some/page")
    assert "the page" in r.text and r.headers["cache-control"] == "no-store"
    assert "script-src 'self' 'sha256-" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "SAMEORIGIN" and r.headers["x-content-type-options"] == "nosniff"
    a = shared.http.get("/assets/a.js")
    assert a.headers["content-encoding"] == "gzip" and "immutable" in a.headers["cache-control"]
    assert shared.http.get("/assets/a.js", headers={"If-None-Match": a.headers["etag"]}).status_code == 304
    assert shared.http.get("/assets/gone.js").status_code == 404
    assert shared.http.head("/").status_code == 200


def test_without_a_sign_in_nothing_is_written_or_followed(shared):
    for r in (shared.http.post("/api/sessions", json={}), shared.http.get("/api/stream"),
              shared.http.get("/api/sessions/x/stream"), shared.http.get("/api/sessions")):
        assert r.status_code == 401 and r.json()["error"] == "auth_required"
    # what checks its own permission still reaches Python
    assert shared.http.post("/api/hooks/none", json={}).status_code != 401
    assert shared.http.get("/api/auth/state").status_code == 200


def test_the_pages_python_answers_itself_reach_it(shared):
    assert "the page" not in shared.http.get("/kokpit").text
    assert "the page" not in shared.http.get("/%6bokpit/api/me").text
    assert "html" not in shared.http.get("/metrics").headers["content-type"]       # off: an error, not the page


def test_a_visitor_cannot_pass_for_the_front(shared):
    forged = {"x-kokpit-core-call": "1", "x-kokpit-core-peer": "6.6.6.6"}
    assert "the page" in shared.http.get("/_core/feed", headers=forged).text
    assert shared.http.post("/_core/browsers", headers=forged, json={"open": 9}).status_code in (404, 405)


def test_the_visitor_is_the_one_the_front_saw(mx):
    seen = []

    async def app(scope, receive, send):
        seen.append(scope)
    import asyncio
    head = [(corelink.PEER, b"192.168.1.9"), (corelink.SCHEME, b"https"), (b"host", b"h")]
    for kind in ("http", "websocket"):
        asyncio.run(corelink.Behind(app, 8787)({"type": kind, "path": "/", "headers": head}, None, None))
    assert [s["scheme"] for s in seen] == ["https", "wss"]
    assert seen[0]["client"] == ("192.168.1.9", 0) and seen[0]["headers"] == [(b"host", b"h")]


def test_a_long_answer_is_compressed_once(shared):
    r = shared.get("/api/engines")
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip" and r.json()
    with shared.http.stream("GET", "/api/engines", cookies=shared.cookies) as raw:
        assert json.loads(gzip.decompress(b"".join(raw.iter_raw())))
    plain = shared.get("/api/engines", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.json() == r.json()


def _events(hub: Hub, out: list, opened: threading.Event):
    try:
        with httpx.stream("GET", f"http://127.0.0.1:{hub.port}/api/stream", cookies=hub.cookies, timeout=30) as r:
            for line in r.iter_lines():
                opened.set()
                out.append(line)
    except httpx.HTTPError:
        pass
    out.append("END")


def test_a_change_reaches_every_open_page_and_a_sign_out_closes_it(hub):
    pages = [([], threading.Event()) for _ in range(3)]
    for out, opened in pages:
        threading.Thread(target=_events, args=(hub, out, opened), daemon=True).start()
    assert all(opened.wait(10) for _, opened in pages)
    hub.http.patch("/api/workspace/root", cookies=hub.cookies, json={})
    r = hub.http.post("/api/tasks", cookies=hub.cookies, json={"title": "one"})
    assert r.status_code < 300, r.text
    hub.until(lambda: all(any("tasks" in x for x in out) for out, _ in pages), 5)
    assert hub.http.post("/api/auth/logout", cookies=hub.cookies).status_code == 200
    hub.until(lambda: all(out[-1] == "END" for out, _ in pages), 20)
    assert hub.get("/api/sessions").status_code == 401


def test_python_falls_and_comes_back_while_the_page_stays(hub):
    old = hub.python()
    out, opened = [], threading.Event()
    threading.Thread(target=_events, args=(hub, out, opened), daemon=True).start()
    assert opened.wait(10)
    os.kill(old, signal.SIGKILL)
    assert "the page" in hub.http.get("/").text                # at once, without Python
    assert hub.get("/api/sessions").status_code == 200         # waits for the new one instead of failing
    assert hub.python() != old
    hub.until(lambda: out[-1] == "END", 5)                     # the open page connects again: it may have missed news


def test_a_stop_ends_everything_and_leaves_nothing(hub, mx):
    child = hub.python()
    threading.Thread(target=_events, args=(hub, [], threading.Event()), daemon=True).start()
    t = time.monotonic()
    assert hub.stop() == 0 and time.monotonic() - t < 3       # open pages do not hold it back
    assert not Path(f"/proc/{child}").exists()
    assert not list(mx["tmp"].glob("kokpit-core-*"))


def test_the_front_killed_takes_python_with_it(hub):
    child = hub.python()
    hub.p.kill()
    hub.p.wait(5)
    hub.until(lambda: not Path(f"/proc/{child}").exists() or "Z" in Path(f"/proc/{child}/stat").read_text().split()[2], 12)


def test_a_visitor_that_leaves_is_gone_for_python_too(hub):
    """A conversation's live stream: its place and its connection come back at once, not at the next event."""
    sid = hub.http.post("/api/sessions", cookies=hub.cookies, json={"path": "", "message": "hello"}).json()["id"]

    def held() -> int:
        return len(subprocess.run(["ss", "-xH", "state", "connected"], capture_output=True, text=True).stdout.split(f"kokpit-core-{hub.p.pid}-")) - 1
    hub.until(lambda: held() == 1, 5)                          # the feed
    for _ in range(30):                                        # more than the places of one sign-in
        with hub.http.stream("GET", f"/api/sessions/{sid}/stream", cookies=hub.cookies) as r:
            assert r.status_code == 200
            assert next(r.iter_raw())
    hub.until(lambda: held() == 1, 3)


class Page:
    """A page that follows a conversation: the frames it received."""

    def __init__(self, hub: Hub, sid: str, start: int = 0) -> None:
        self.frames: list[tuple[str, object]] = []
        self.ended = False
        self.thread = threading.Thread(target=self._read, args=(hub, sid, start), daemon=True)
        self.thread.start()

    def _read(self, hub: Hub, sid: str, start: int) -> None:
        url = f"http://127.0.0.1:{hub.port}/api/sessions/{sid}/stream" + (f"?from={start}" if start else "")
        with httpx.stream("GET", url, cookies=hub.cookies, timeout=60) as r:
            rest = b""
            for raw in r.iter_raw():                           # (iter_lines cuts on U+2028 too, a browser does not)
                *frames, rest = (rest + raw).split(b"\n\n")
                for f in frames:
                    if f.startswith(b"event: "):
                        kind, data = f[7:].split(b"\ndata: ")
                        self.frames.append((kind.decode(), json.loads(data)))
        self.ended = True

    def events(self) -> list[dict]:
        return [e for k, d in self.frames if k == "events" for e in d["events"]]

    def states(self) -> list:
        return [d for k, d in self.frames if k == "state"]


def _session(**meta) -> str:
    sid = store.new_id()
    store.create({"id": sid, "path": "", "title": "T", "state": "idle", "created": 1.0, "updated": 1.0, **meta})
    return sid


def _write(sid: str, *lines) -> None:
    with open(store.log_path(sid), "ab") as f:
        f.write(b"".join((x if isinstance(x, bytes) else json.dumps(x, ensure_ascii=False).encode()) + b"\n" for x in lines))


JOURNAL = [
    {"v": 2, "type": "init", "model": "m", "cwd": "/w", "engine": "claude-code", "_connectors": ["x"], "at": 1},
    {"v": 2, "type": "assistant", "text": "é\u2028 🚀", "at": 2.5}, {"v": 2, "type": "usage", "model": "m", "input": 1, "at": 3},
    {"v": 2, "type": "tool_use", "id": "t", "name": "Bash", "kind": "shell", "input": {"command": "ls"}, "summary": "Bash: ls", "at": 4},
    {"v": 2, "type": "tool_use", "id": "t", "name": "Bash", "sub": True, "at": 4}, {"v": 2, "type": "tool_result", "tool_use_id": "t", "text": "x", "is_error": False},
    {"v": 2, "type": "result", "ok": True, "final_text": "f", "windows": {"m": 5}, "thread_cost_total": 0.5, "at": 5},
    {"v": 2, "type": "result", "ok": True, "cost_usd": 0.1, "num_turns": 3, "context_window": 5, "at": 5}, {"v": 2, "type": "new_kind"},
    {"type": "mx_user", "text": "hi", "at": 6}, {"type": "mx_user", "text": None, "attachments": ["/a/b.txt"], "source": "", "voice": ["/v.ogg", "x"],
     "client_ids": ["c"], "injected": True, "kind": "compact", "mentions": [{"label": "L", "id": 1}, {"label": ""}, 3], "mx_at": 7,
     "from": {"title": "Ann", "session": "s", "reports": [{"id": 4}, {"id": "x"}, {"id": 5, "outcome": "late"}]}, "shown": " s "},
    {"type": "mx_user", "text": "x", "from": {"kind": "agent", "path": "p"}, "shown": "  "}, {"type": "mx_voice", "text": "t", "stopped": 1, "at": 1},
    {"type": "mx_voice", "error": "no"}, {"type": "mx_hide", "ref": 12, "at": 1}, {"type": "mx_hide", "ref": "x"}, {"type": "mx_hide", "ref": 1.5, "hidden": False},
    {"type": "mx_changes", "n": 2, "repos": [{"root": "/r", "add": 3, "other": 1}, {"root": ""}], "at": 1}, {"type": "mx_changes", "repos": []},
    {"type": "mx_note", "text": "Stopped.", "level": "warn"}, {"type": "mx_note", "text": "n", "stopped": True}, {"type": "mx_note", "level": "error"},
    {"type": "mx_done", "code": 0}, {"type": "mx_done", "code": 1, "stderr": " " + "é" * 700 + "\n", "at": 9}, {"type": "mx_done", "code": -9, "stderr": ""},
    {"type": "mx_done", "code": 1, "stopped": True}, {"type": "mx_done"}, {"type": "mx_else", "x": 1}, b"   ",
]
# read by Python: a line of an old journal, a picture to prepare, what is not JSON for everybody, odd types
FOR_PYTHON = [
    {"type": "assistant", "message": {"content": [{"type": "text", "text": "old"}], "model": "m"}, "mx_at": 3}, {"v": 9, "type": "init", "at": 1},
    {"v": 2, "type": "assistant", "text": "see /w/a.png", "at": 1}, {"type": "mx_user", "text": "p", "attachments": ["/w/b.JPG"]}, b"not json",
    b'{"v": 2, "type": "thinking", "text": "\\ud800x", "at": 1}', b'{"v": 2, "type": "thinking", "text": "y", "at": NaN}', b"[1]",
    {"type": "mx_note", "text": "t", "timestamp": "2026-01-02T03:04:05Z"}, {"type": "mx_done", "code": "x"}, {"type": "mx_user", "text": 5},
]


def test_a_conversation_is_told_line_by_line_as_python_would(hub):
    """Python is stopped (SIGSTOP) while the lines are written: what comes is the front's own reading."""
    from maxxing.sessions import normalize
    for some in (JOURNAL, FOR_PYTHON):
        for i in range(0, len(some), 20):
            part = some[i:i + 20]
            ids = [_session() for _ in part]
            pages = [Page(hub, sid) for sid in ids]
            hub.until(lambda: all(p.states() for p in pages))
            os.kill(hub.python(), signal.SIGSTOP)
            try:
                for sid, line in zip(ids, part):
                    _write(sid, line)
                want = [normalize.normalize_lines([x.decode() if isinstance(x, bytes) else json.dumps(x)]) for x in part]
                if some is JOURNAL:
                    hub.until(lambda: all(p.events() == w for p, w in zip(pages, want)), 5)
                else:
                    time.sleep(0.6)
                    assert not any(p.events() for p in pages)
            finally:
                os.kill(hub.python(), signal.SIGCONT)
            hub.until(lambda: all(p.events() == w for p, w in zip(pages, want)), 10)
            for sid in ids:
                store.meta_path(sid).unlink()                  # deleted: the page is told, its stream ends
            hub.until(lambda: all(p.ended and p.states()[-1] is None for p in pages), 5)


def test_the_page_follows_the_state_and_the_journal_while_python_starts_again(hub):
    sid = _session()
    _write(sid, *JOURNAL[:2])
    page = Page(hub, sid)
    hub.until(lambda: page.states() and len(page.events()) == 2)
    store.update(sid, title="New")
    hub.until(lambda: page.states()[-1]["title"] == "New", 3)
    child = hub.python()
    os.kill(child, signal.SIGKILL)
    _write(sid, JOURNAL[3])
    hub.until(lambda: len(page.events()) == 3, 1)              # long before Python is back
    store.update(sid, title="Newer")
    hub.until(lambda: page.states()[-1]["title"] == "Newer")
    assert not page.ended and hub.python() != child


def test_a_journal_written_again_is_read_again_by_the_page(hub):
    sid = _session()
    _write(sid, *JOURNAL[:2])
    size = store.log_path(sid).stat().st_size
    later, wrong = Page(hub, sid, size), Page(hub, sid, size - 1)
    hub.until(lambda: wrong.ended and later.states())
    assert wrong.frames == [("reset", {})] and not later.events()
    new = store.log_path(sid).with_suffix(".new")
    new.write_bytes(store.log_path(sid).read_bytes())
    new.rename(store.log_path(sid))
    hub.until(lambda: later.ended, 3)
    assert later.frames[-1] == ("reset", {})
    for bad in ("nope", store.new_id()):
        assert hub.get(f"/api/sessions/{bad}/stream").status_code == 404
    assert hub.get(f"/api/sessions/{sid}/stream?from=x").status_code == 422


def test_a_sign_in_that_ends_closes_the_stream(hub):
    sid = _session()
    page = Page(hub, sid)
    hub.until(lambda: page.states())
    security.revoke_cookie(hub.cookies[security.COOKIE])
    hub.until(lambda: page.ended, 5)


def test_a_terminal_goes_through_both_ways(hub):
    from websockets.sync.client import connect
    config.update_config(code_mode=True)
    r = hub.http.post("/api/term", cookies=hub.cookies, json={"cwd": str(config.load_config()["files_root"])})
    assert r.status_code == 200, r.text
    where = f"127.0.0.1:{hub.port}"
    head = {"Cookie": f"{security.COOKIE}={hub.cookies[security.COOKIE]}"}
    with connect(f"ws://{where}/api/term/{r.json()['id']}/ws?token={r.json()['token']}", origin=f"http://{where}",
                 additional_headers=head) as ws:
        ws.send(json.dumps({"i": "echo $((40+2))x\n"}))
        got = b""
        while b"42x" not in got:
            got += ws.recv(timeout=10)


def test_a_websocket_that_never_ends_gives_its_place_back(hub):
    """Refused by Python, kept open by the visitor: nothing stays in the front."""
    def files() -> int:
        return len(os.listdir(f"/proc/{hub.p.pid}/fd"))
    before = files()
    held = []
    for _ in range(20):
        s = socket.create_connection(("127.0.0.1", hub.port))
        s.sendall(b"GET /api/devices/x/live HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n")
        assert s.recv(100)
        held.append(s)
    hub.until(lambda: files() <= before + 2, 40)
    for s in held:
        s.close()


def test_what_lies_in_the_workspace_is_never_run(mx, monkeypatch):
    """The service runs in the workspace, where agents write."""
    for name in ("maxxing", "uvicorn", "json"):
        (mx["ws"] / f"{name}.py").write_text("raise SystemExit('taken over')")
    h = Hub(mx, monkeypatch, cwd=mx["ws"], start=[sys.executable, "-P", "-c", corelink.START, str(config.CODE / "server")])
    try:
        old = h.python()
        os.kill(old, signal.SIGKILL)
        assert h.get("/api/sessions").status_code == 200 and h.python() != old
    finally:
        h.stop()


def test_a_cookie_of_another_program_does_not_sign_out(shared):
    raw = f"other=\xe9; {security.COOKIE}={shared.cookies[security.COOKIE]}".encode("latin-1")
    r = httpx.post(f"http://127.0.0.1:{shared.port}/api/tasks", headers={"Cookie": raw, "X-Maxxing": "1"}, json={"title": "a"})
    assert r.status_code < 300, r.text


def test_a_half_sent_request_does_not_stop_the_others(shared):
    held = []
    for _ in range(40):
        s = socket.create_connection(("127.0.0.1", shared.port))
        s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nX-Slow: ")
        held.append(s)
    assert shared.http.get("/").status_code == 200
    big = socket.create_connection(("127.0.0.1", shared.port))
    big.settimeout(10)
    try:
        big.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nX-Big: " + b"a" * 200_000)
        answer = big.recv(200)
    except OSError:
        answer = b""                                           # closed on it: as good
    assert b" 200 " not in answer
    for s in (*held, big):
        s.close()
    assert shared.get("/api/sessions").status_code == 200


def test_no_front_and_python_holds_the_port_alone(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("KOKPIT_CORE", "0")
    assert corelink.binary() is None
    bad = tmp_path / "core"
    bad.write_text("not a program")
    bad.chmod(0o755)
    monkeypatch.setenv("KOKPIT_CORE", str(bad))
    assert corelink.binary() is None and "does not run here" in capsys.readouterr().out


def test_the_open_routes_are_told_to_the_front(client):
    p = corelink.policy(client.app)
    assert p["open_prefixes"] == list(bodylimit.OPEN_PREFIXES)
    assert {"kokpit", "ext", "link", "metrics"} <= set(p["own"]) and not {"api", ""} & set(p["own"])
