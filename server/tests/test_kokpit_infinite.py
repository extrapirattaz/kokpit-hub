"""Infinite: the Hub only carries sealed lines, the process that reads them leaves nothing, the sandbox sees nothing of
this computer, and what is saved is opaque."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from maxxing import corelink
from maxxing import kokpit_infinite as infinite

SECRET = "le code du coffre est 7391"
ROOT = "/api/kokpit/infinite"
bwrap = pytest.mark.skipif(not shutil.which("bwrap"), reason="needs bubblewrap")


class Page:
    """What features/infinite/crypto.ts does in the browser."""

    def __init__(self, client):
        self.client, self.n = client, 0
        mine = ec.generate_private_key(ec.SECP256R1())
        pub = mine.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        r = client.post(f"{ROOT}/rooms", json={"pub": base64.b64encode(pub).decode()})
        assert r.status_code == 200, r.text
        self.sid, self.held = r.json()["sid"], r.json()["held"]
        theirs = base64.b64decode(r.json()["pub"])
        shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
        self.up, self.down = (AESGCM(HKDF(hashes.SHA256(), 32, salt=pub + theirs, info=b"kokpit-infinite " + way).derive(shared))
                              for way in (b"up", b"down"))

    def seal(self, op: str, data: dict) -> dict:
        self.n += 1
        return {"n": self.n, "ct": base64.b64encode(self.up.encrypt(self.n.to_bytes(12, "big"), json.dumps(data).encode(), op.encode())).decode()}

    def open(self, raw: str) -> list[dict]:
        lines = [json.loads(x) for x in raw.splitlines()]
        return [json.loads(self.down.decrypt(x["n"].to_bytes(12, "big"), base64.b64decode(x["ct"]), b"%d" % x["id"])) if "ct" in x else x
                for x in lines]

    def ask(self, text: str, box: bool = False) -> tuple[list[dict], str]:
        body = {"model": "secret-model", **self.seal("ask", {"messages": [{"role": "user", "content": text}], "box": box})}
        assert SECRET not in json.dumps(body)
        r = self.client.post(f"{ROOT}/rooms/{self.sid}/ask", json=body)
        assert r.status_code == 200, r.text
        return self.open(r.text), r.text

    def close(self) -> dict:
        return self.client.delete(f"{ROOT}/rooms/{self.sid}").json()


@pytest.fixture
def model(monkeypatch):
    """A local model server: answers `replies` in turn (a text, or a tool call), and notes what it is asked."""
    asked: list[tuple[str, dict]] = []
    replies: list = []

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
            asked.append((self.path, body))
            self.send_response(200)
            self.end_headers()
            if self.path != "/v1/chat/completions":
                return
            r = replies.pop(0)
            delta = {"content": r} if isinstance(r, str) else {"tool_calls": [{"index": 0, "function": {"name": r[0], "arguments": json.dumps(r[1])}}]}
            self.wfile.write(f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\ndata: [DONE]\n\n".encode())

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    async def target(_model):
        return {"base": f"http://127.0.0.1:{server.server_port}", "upstream": "m", "engine": "ollama", "most": 100, "chars": 5000}
    monkeypatch.setattr(infinite, "target", target)
    server.asked, server.replies = asked, replies
    yield server
    server.shutdown()


def _texts(folder: Path) -> str:
    return "".join(f.read_bytes().decode("utf-8", "replace") for f in folder.rglob("*") if f.is_file())


def test_a_conversation_is_sealed_for_the_hub_and_leaves_nothing(client, mx, model):
    model.replies.append(f"Compris : {SECRET}")
    page = Page(client)
    said, wire = page.ask(SECRET)
    assert said == [{"delta": f"Compris : {SECRET}"}]
    assert model.asked[0][1]["messages"][-1]["content"] == SECRET         # the model does read it, only it
    assert "7391" not in wire and SECRET not in _texts(mx["state"]) + _texts(mx["ws"])
    pid = infinite.room(page.sid).proc.pid
    assert page.held["dump"] is True
    if os.geteuid():
        with pytest.raises(PermissionError):                              # another program of the same user
            open(f"/proc/{pid}/mem", "rb")
    assert page.close() == {"forgotten": True}
    assert model.asked[-1] == ("/api/generate", {"model": "m", "keep_alive": 0})
    assert not Path(f"/proc/{pid}").exists()
    assert client.post(f"{ROOT}/rooms/{page.sid}/ping").status_code == 404


def test_a_changed_or_replayed_line_is_refused(client, mx, model):
    model.replies += ["un", "deux"]
    page = Page(client)
    body = {"model": "x", **page.seal("ask", {"messages": [{"role": "user", "content": "a"}]})}
    url = f"{ROOT}/rooms/{page.sid}/ask"
    assert page.open(client.post(url, json=body).text) == [{"delta": "un"}]
    for bad in (body, {**body, "n": 99}, {**body, "ct": "AAAA"}):
        assert json.loads(client.post(url, json=bad).text)["error"] == "sealed"
    assert client.post(f"{ROOT}/rooms/{page.sid}/file", json=page.seal("ask", {"path": "x"})).json()["error"] == "sealed"
    assert len(model.asked) == 1
    page.close()


def test_a_server_elsewhere_is_never_reached(client, mx, monkeypatch):
    async def target(_model):
        return {"base": "http://192.168.1.9:1234", "upstream": "m", "engine": "", "most": 10, "chars": 100}
    monkeypatch.setattr(infinite, "target", target)
    page = Page(client)
    assert page.ask("x")[0] == [{"error": "server_unreachable"}]
    page.close()


@bwrap
def test_the_sandbox_works_and_sees_nothing_of_this_computer(client, mx, model):
    host = mx["tmp"] / "prive.txt"
    host.write_text(SECRET)
    look = (f"echo bonjour > note.txt; cat note.txt; cat {host} || echo cache; ls /home; ls /etc; "
            "(echo > /dev/tcp/127.0.0.1/%d) 2>/dev/null && echo reseau || echo coupe; touch /usr/x || echo lecture; ps -e | wc -l" % model.server_port)
    model.replies += [("run_command", {"command": look}), "Fait.", ("run_command", {"command": "cat note.txt"}), "Toujours là."]
    page = Page(client)
    said, wire = page.ask("fais une note", box=True)
    out = said[0]["output"]
    assert out.startswith("bonjour\n") and "cache" in out and "infinite" in out and "coupe" in out and "lecture" in out
    assert SECRET not in out and "passwd" not in out and "bonjour" not in wire
    assert said[-1] == {"files": [{"path": "note.txt", "size": 8}]} and {"delta": "Fait."} in said
    assert page.ask("relis", box=True)[0][0]["output"] == "bonjour\n"                 # the same sandbox goes on
    for path, want in (("note.txt", {"data": base64.b64encode(b"bonjour\n").decode()}), ("../../etc/ld.so.cache", {"error": "not_found"})):
        r = client.post(f"{ROOT}/rooms/{page.sid}/file", json=page.seal("file", {"path": path}))
        assert page.open(r.text) == [want]
    mine = _sandboxes(infinite._rooms[page.sid].proc.pid)
    assert mine
    page.close()
    end = time.monotonic() + 1                                                        # for the system to bury them
    while (left := [p for p in mine if Path(f"/proc/{p}").exists()]) and time.monotonic() < end:
        time.sleep(0.01)
    assert left == []


def _sandboxes(pid: int) -> list[str]:
    """The processes under `pid`, whoever started them in between."""
    got = subprocess.run(["ps", "-o", "pid=", "--ppid", str(pid)], capture_output=True, text=True).stdout.split()
    return got + [x for p in got for x in _sandboxes(int(p))]


@bwrap
def test_a_command_without_end_neither_fills_the_memory_nor_the_answer(client, mx, model):
    model.replies += [("run_command", {"command": "yes | head -c 50000000"}), "ok"]
    page = Page(client)
    out = page.ask("x", box=True)[0][0]["output"]
    assert len(out) <= 4000
    page.close()


def test_the_pages_open_at_once_are_counted(client, mx, monkeypatch):
    monkeypatch.setattr(infinite, "MAX_ROOMS", 1)
    page = Page(client)
    assert client.post(f"{ROOT}/rooms", json={"pub": "A" * 88}).json()["error"] == "too_many"
    page.close()
    time.sleep(0.05)
    Page(client).close()


def test_saved_conversations_are_opaque_and_the_passphrase_is_never_replaced(client, mx):
    sealed = {"n": "A" * 16, "ct": "QUJD"}
    cid = "0" * 32
    kept = {"head": sealed, "body": sealed}
    assert client.put(f"{ROOT}/saved/{cid}", json=kept).json()["error"] == "no_vault"
    vault = {"salt": "B" * 24, "iterations": 600_000, **sealed}
    assert client.post(f"{ROOT}/vault", json={**vault, "iterations": 1000}).status_code == 422     # too easy to guess
    assert client.post(f"{ROOT}/vault", json=vault).json() == vault
    assert client.post(f"{ROOT}/vault", json={**vault, "salt": "C" * 24}).json()["error"] == "exists"
    assert client.put(f"{ROOT}/saved/{cid}", json={"head": {"title": SECRET}, "body": sealed}).status_code == 422
    assert client.put(f"{ROOT}/saved/{cid}", json={**kept, "title": SECRET}).status_code == 200
    assert SECRET not in _texts(mx["state"])
    assert infinite.saved() == [{"id": cid, "head": sealed}] and client.get(f"{ROOT}/saved/{cid}").json() == kept
    assert client.get(f"{ROOT}/saved/..%2Fvault").status_code == 404
    client.delete(f"{ROOT}/vault")
    assert infinite.saved() == [] and infinite.vault() is None


def test_only_the_owner(client, mx):
    client.cookies.clear()
    assert client.get(ROOT).status_code == 401 and client.post(f"{ROOT}/rooms", json={}).status_code in (401, 403)


def test_the_page_and_the_process_understand_each_other(tmp_path):
    """crypto.ts, as the browser runs it, with the real process at the other end."""
    from test_web_logic import WEB, _run_ts
    got = _run_ts(tmp_path, WEB / "features" / "infinite" / "crypto.ts", """
        const { spawn } = await import('node:child_process')
        const { createInterface } = await import('node:readline')
        const proc = spawn(%s, ['infinite'], { stdio: ['pipe', 'pipe', 'inherit'] })
        const lines = createInterface({ input: proc.stdout })[Symbol.asyncIterator]()
        const say = (x) => proc.stdin.write(JSON.stringify(x) + '\\n')
        const hear = async () => JSON.parse((await lines.next()).value)
        const half = await m.handshake()
        say({ op: 'hello', pub: half.pub })
        const channel = await half.finish((await hear()).pub)
        const ask = { messages: [{ role: 'user', content: 'é'.repeat(2000) }], box: false }
        say({ op: 'ask', id: 1, ...(await channel.seal('ask', ask)), base: 'http://192.168.1.9:1', upstream: 'm', engine: '', most: 10, chars: 9999 })
        const line = await hear()
        const said = await channel.reader()(line)
        const fails = async (f) => { try { await f(); return false } catch { return true } }
        const replayed = await fails(() => channel.reader()(line))
        proc.kill()
        const { vault, key } = await m.newVault('une phrase à moi')
        const again = await m.openVault('une phrase à moi', vault)
        const kept = await m.sealSaved(key, 'a:body', { turns: ['é'] })
        return { said, replayed, kept: await m.openSaved(again, 'a:body', kept), swapped: await fails(() => m.openSaved(again, 'b:body', kept)),
                 wrong: await fails(() => m.openVault('une autre phrase', vault)), sizes: [vault.salt.length, vault.n.length, vault.iterations] }
    """ % json.dumps(str(corelink.wanted())))
    assert got == {"said": {"error": "server_unreachable"}, "replayed": True, "kept": {"turns": ["é"]}, "swapped": True, "wrong": True,
                   "sizes": [24, 16, 600_000]}


def test_a_server_without_the_program_says_so(monkeypatch):
    monkeypatch.setenv("KOKPIT_CORE", "/nowhere/kokpit-core")
    with pytest.raises(infinite.InfiniteError) as e:
        asyncio.run(infinite.open_room("A" * 88))
    assert (e.value.status, e.value.code) == (503, "no_room")
