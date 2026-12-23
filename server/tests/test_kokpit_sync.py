"""A folder of a computer kept the same as a folder of the server: what is carried which way, and that nothing is lost."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import random
import re
import threading
from pathlib import Path

import pytest

from maxxing import kokpit_sync as sync
from test_corelink import CORE, Hub

STAMP = "20261217-120000"
STAMPED = re.compile(r"\d{8}-\d{6}")


def _ops(acts):
    return {a["path"]: a["op"] for a in acts}


def test_new_files_go_to_the_side_without_them():
    acts, keep = sync.plan({"a.txt": [3, 10]}, {"b.txt": [4, 20]}, {}, STAMP)
    assert _ops(acts) == {"a.txt": "up", "b.txt": "down"} and keep == {}


def test_a_change_on_one_side_goes_to_the_other():
    last = {"a.txt": {"pc": [3, 10], "srv": [3, 11]}, "b.txt": {"pc": [4, 20], "srv": [4, 21]}}
    acts, _ = sync.plan({"a.txt": [5, 30], "b.txt": [4, 20]}, {"a.txt": [3, 11], "b.txt": [6, 40]}, last, STAMP)
    assert _ops(acts) == {"a.txt": "up", "b.txt": "down"}
    acts, keep = sync.plan({"a.txt": [3, 10]}, {"a.txt": [3, 11]}, {"a.txt": last["a.txt"]}, STAMP)
    assert acts == [] and keep == {"a.txt": last["a.txt"]}


def test_a_file_removed_on_one_side_goes_to_the_others_trash():
    last = {"a.txt": {"pc": [3, 10], "srv": [3, 11]}, "d/b.txt": {"pc": [4, 20], "srv": [4, 21]}}
    acts, _ = sync.plan({"d/b.txt": [4, 20]}, {"a.txt": [3, 11]}, last, STAMP)
    assert {a["path"]: (a["op"], a["to"]) for a in acts} == {
        "a.txt": ("trash-srv", f".kokpit-corbeille/{STAMP}/a.txt"),
        "d/b.txt": ("trash-pc", f".kokpit-corbeille/{STAMP}/d/b.txt")}


def test_both_sides_changed_keeps_both_versions():
    last = {"d/a.txt": {"pc": [3, 10], "srv": [3, 11]}}
    acts, _ = sync.plan({"d/a.txt": [5, 30]}, {"d/a.txt": [6, 31]}, last, STAMP)
    assert acts[0]["op"] == "conflict" and acts[0]["as"] == f"d/a (serveur {STAMP}).txt"
    # new on both sides with two sizes: the same
    acts, _ = sync.plan({".env": [5, 30]}, {".env": [6, 31]}, {}, STAMP)
    assert acts[0]["op"] == "conflict" and acts[0]["as"] == f".env (serveur {STAMP})"
    # an edit wins over a removal, on either side
    acts, _ = sync.plan({"d/a.txt": [5, 30]}, {}, last, STAMP)
    assert _ops(acts) == {"d/a.txt": "up"}
    acts, _ = sync.plan({}, {"d/a.txt": [6, 31]}, last, STAMP)
    assert _ops(acts) == {"d/a.txt": "down"}


def test_settled_without_carrying():
    last = {"gone.txt": {"pc": [1, 1], "srv": [1, 2]}}
    acts, keep = sync.plan({"same.txt": [7, 1]}, {"same.txt": [7, 9]}, last, STAMP)
    assert acts == [] and keep == {"same.txt": {"pc": [7, 1], "srv": [7, 9]}}     # gone on both sides: forgotten


def test_big_files_stay_where_they_are():
    acts, _ = sync.plan({"v.mp4": [sync.FILE_MAX + 1, 1]}, {}, {}, STAMP)
    assert _ops(acts) == {"v.mp4": "big"}


def _b64(s: bytes) -> str:
    return base64.b64encode(s).decode()


def test_a_folder_round_trip(client, mx, monkeypatch):
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    r = client.post("/api/kokpit/sync", json={"device": "PC-1", "dir": "C:\\Users\\me\\Notes"})
    assert r.status_code == 200, r.text
    pair = r.json()
    folder = mx["tmp"] / "Kokpit-PC" / "PC-1" / "Notes"
    assert pair["folder"] == str(folder) and folder.is_dir()
    assert client.get("/api/kokpit/sync", params={"device": "PC-1"}).json()[0]["id"] == pair["id"]
    assert client.get("/api/kokpit/sync", params={"device": "PC-2"}).json() == []
    base = f"/api/kokpit/sync/{pair['id']}"

    # the computer has a new file (and one in a skipped folder): it goes up
    acts = client.post(f"{base}/plan", json={"files": {"a.txt": [3, 10], "node_modules/x.js": [1, 1]}}).json()["actions"]
    assert acts == [{"path": "a.txt", "pc": [3, 10], "srv": None, "op": "up"}]
    r = client.put(f"{base}/file", json={"path": "a.txt", "data": _b64(b"one"), "pc": [3, 10], "srv": None})
    assert r.status_code == 200, r.text
    assert (folder / "a.txt").read_bytes() == b"one"
    assert client.post(f"{base}/plan", json={"files": {"a.txt": [3, 10]}}).json()["actions"] == []
    # sent twice: the server's file is no longer the one expected
    r = client.put(f"{base}/file", json={"path": "a.txt", "data": _b64(b"one"), "pc": [3, 10], "srv": None})
    assert r.status_code == 409 and r.json()["error"] == "changed"

    # an agent of the server edits it: it comes down
    (folder / "a.txt").write_bytes(b"two!")
    os.utime(folder / "a.txt", ns=(5_000_000_000, 5_000_000_000))
    acts = client.post(f"{base}/plan", json={"files": {"a.txt": [3, 10]}}).json()["actions"]
    assert _ops(acts) == {"a.txt": "down"}
    got = client.get(f"{base}/file", params={"path": "a.txt"}).json()
    assert base64.b64decode(got["data"]) == b"two!" and got["srv"] == [4, 5000]
    client.post(f"{base}/done", json={"path": "a.txt", "pc": [4, 60], "srv": got["srv"]})
    assert client.post(f"{base}/plan", json={"files": {"a.txt": [4, 60]}}).json()["actions"] == []

    # removed on the computer: the server's copy goes to its trash, nothing is deleted
    acts = client.post(f"{base}/plan", json={"files": {}}).json()["actions"]
    assert _ops(acts) == {"a.txt": "trash-srv"}
    r = client.post(f"{base}/trash", json={"path": "a.txt", "to": acts[0]["to"], "srv": acts[0]["srv"]})
    assert r.status_code == 200, r.text
    assert not (folder / "a.txt").exists() and (folder / acts[0]["to"]).read_bytes() == b"two!"
    assert client.post(f"{base}/plan", json={"files": {}}).json()["actions"] == []   # the trash is not synced

    # stop syncing: both folders stay
    assert client.delete(base).status_code == 200
    assert folder.is_dir() and client.get("/api/kokpit/sync", params={"device": "PC-1"}).json() == []


def test_paths_stay_inside_the_folder(client, mx, monkeypatch):
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    pair = client.post("/api/kokpit/sync", json={"device": "PC-1", "dir": "D:\\work"}).json()
    base = f"/api/kokpit/sync/{pair['id']}"
    for bad in ("../x.txt", "/etc/passwd", "a/../../x", "a\\b", "c:x", "a.", ""):
        r = client.put(f"{base}/file", json={"path": bad, "data": _b64(b"x"), "pc": [1, 1], "srv": None})
        assert r.status_code == 422, bad
    r = client.post(f"{base}/trash", json={"path": "a.txt", "to": "elsewhere/a.txt", "srv": [1, 1]})
    assert r.status_code == 422
    # a link the server's agent made that leads out is not followed
    (mx["tmp"] / "Kokpit-PC" / "PC-1" / "work" / "out").symlink_to(mx["tmp"])
    r = client.get(f"{base}/file", params={"path": "out/secret.txt"})
    assert r.status_code == 403
    assert client.post("/api/kokpit/sync/0123456789abcdef/plan", json={"files": {}}).status_code == 404


def test_the_same_folder_name_twice_gets_two_folders(client, mx, monkeypatch):
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    a = client.post("/api/kokpit/sync", json={"device": "PC-1", "dir": "C:\\a\\Notes"}).json()
    b = client.post("/api/kokpit/sync", json={"device": "PC-1", "dir": "D:\\Notes"}).json()
    again = client.post("/api/kokpit/sync", json={"device": "PC-1", "dir": "C:\\a\\Notes"}).json()
    assert a["folder"].endswith("/Notes") and b["folder"].endswith("/Notes-2") and again["id"] == a["id"]


def test_every_computer_shares_one_folder(mx, monkeypatch):
    import pytest
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    with pytest.raises(sync.SyncError):
        sync.set_shared("relative/folder")
    shared = sync.set_shared(str(mx["tmp"] / "Partage"))
    assert shared.is_dir() and sync.shared_root() == shared
    a = sync.add("pc-a", "C:/Users/a/Partage", shared=True)
    b = sync.add("pc-b", "D:/Partage", shared=True)
    again = sync.add("pc-a", "C:/Users/a/Partage")                # already kept: never carried twice
    assert a["folder"] == b["folder"] == str(shared) and a["shared"] and b["shared"]
    assert again["id"] == a["id"] and again["folder"] == str(shared) and len(sync.pairs("pc-a")) == 1


def test_the_shared_folder_is_where_the_agents_work_unless_chosen(mx):
    from maxxing import config
    assert sync.shared_root() == config.workspace() / "projects"


def test_a_computer_keeps_one_shared_folder(mx, monkeypatch):
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    first = sync.add("pc-a", "C:/Dev", shared=True)
    second = sync.add("pc-a", "D:/Agents", shared=True)             # chosen again: replaces, never two copies
    other = sync.add("pc-b", "E:/Agents", shared=True)              # another computer keeps its own side
    assert [p["id"] for p in sync.pairs("pc-a")] == [second["id"]] and first["id"] != second["id"]
    assert [p["id"] for p in sync.pairs("pc-b")] == [other["id"]]


def test_a_python_environment_is_left_alone_on_both_sides(client, mx, monkeypatch):
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    pair = client.post("/api/kokpit/sync", json={"device": "PC-1", "dir": "C:\\work"}).json()
    base, folder = f"/api/kokpit/sync/{pair['id']}", mx["tmp"] / "Kokpit-PC" / "PC-1" / "work"
    for rel in ("srv-env/pyvenv.cfg", "srv-env/lib/a.py", "keep.txt"):
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text("x")
    there = {"pc-env/pyvenv.cfg": [1, 1], "pc-env/lib/b.py": [1, 1], "srv-env/old.py": [1, 1], "mine.txt": [1, 1]}
    acts = client.post(f"{base}/plan", json={"files": there}).json()["actions"]
    assert _ops(acts) == {"keep.txt": "down", "mine.txt": "up"}
    # files known from before the environment was recognised are forgotten, not removed
    state = sync._load(pair["id"])
    known = {"srv-env/lib/a.py": {"pc": [1, 1], "srv": sync.scan(folder / "srv-env")["lib/a.py"]}}
    sync._save({**state, "files": {**state["files"], **known}})
    acts = client.post(f"{base}/plan", json={"files": {}}).json()["actions"]
    assert "srv-env/lib/a.py" not in _ops(acts) and (folder / "srv-env/lib/a.py").exists()


def test_a_folder_inside_a_synced_one_uses_its_place(mx, monkeypatch):
    import pytest
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    outer = sync.add("pc-a", "D:\\Dev")
    inner = sync.add("pc-a", "d:\\dev\\Jeu")
    assert inner["id"] == outer["id"] and inner["folder"] == outer["folder"] + "/Jeu" and len(sync.pairs("pc-a")) == 1
    assert sync.add("pc-a", "D:\\Development")["id"] != outer["id"]        # a name that only starts the same
    with pytest.raises(sync.SyncError):
        sync.add("pc-a", "D:\\")                                          # around it: carried twice


def test_a_project_folder_on_two_computers(client, mx, monkeypatch):
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    first = client.post("/api/kokpit/sync", json={"device": "PC-1", "dir": "C:\\Jeu"}).json()
    name = client.post("/api/kokpit/projects", json={"name": "Jeu", "folder": first["folder"]}).json()["name"]
    second = client.post("/api/kokpit/sync", json={"device": "PC-2", "dir": "E:\\Mes jeux", "project": name})
    assert second.status_code == 200 and second.json()["folder"] == first["folder"]
    page = client.get(f"/api/kokpit/projects/{name}").json()
    assert {(c["device"], c["dir"]) for c in page["computers"]} == {("PC-1", "C:\\Jeu"), ("PC-2", "E:\\Mes jeux")}
    again = client.post("/api/kokpit/sync", json={"device": "PC-2", "dir": "F:\\Autre", "project": name})
    assert again.status_code == 409
    assert client.post("/api/kokpit/sync", json={"device": "PC-3", "dir": "C:\\x", "project": "nope"}).status_code == 404


# ---- the Rust front (core/src/sync.rs) and this module: the same exchange --------------------------------------------
class Computer:
    """What the page and the Windows app do (FolderSync.tsx, files.rs), on a folder of this test."""

    def __init__(self, http, folder: Path, name: str, **kw) -> None:
        self.http, self.folder, self.kw = http, folder, kw
        folder.mkdir()
        self.pair = http.post("/api/kokpit/sync", json={"device": name, "dir": f"C:/{name}"}, **kw).json()
        self.server, self.base = Path(self.pair["folder"]), f"/api/kokpit/sync/{self.pair['id']}"

    def _ok(self, r):
        assert r.status_code == 200, r.text
        return r.json()

    def scan(self) -> dict:
        """Every file but those of the folders to skip: the app does not know a Python environment."""
        rels = (p.relative_to(self.folder).as_posix() for p in self.folder.rglob("*") if p.is_file())
        return {rel: sync._stat(self.folder / rel) for rel in rels if not sync._skipped(rel)}

    def plan(self) -> list[dict]:
        return self._ok(self.http.post(f"{self.base}/plan", json={"files": self.scan()}, **self.kw))["actions"]

    def _put(self, rel: str, data: str, expect: list[int] | None) -> list[int]:
        p = self.folder / rel
        assert sync._stat(p) == expect, rel                          # the app refuses to write over anything else
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(base64.b64decode(data))
        return sync._stat(p)

    def carry(self, a: dict) -> None:
        rel, srv = a["path"], a["srv"]
        if a["op"] in ("down", "conflict"):
            f = self._ok(self.http.get(f"{self.base}/file", params={"path": rel}, **self.kw))
            pc = self._put(a.get("as") or rel, f["data"], None if "as" in a else a["pc"])
            srv = f["srv"]
            if a["op"] == "down":
                self._ok(self.http.post(f"{self.base}/done", json={"path": rel, "pc": pc, "srv": srv}, **self.kw))
        if a["op"] in ("up", "conflict"):
            p = self.folder / rel
            self._ok(self.http.put(f"{self.base}/file", json={"path": rel, "data": _b64(p.read_bytes()), "pc": sync._stat(p), "srv": srv}, **self.kw))
        if a["op"] == "trash-pc":
            to = self.folder / a["to"]
            to.parent.mkdir(parents=True, exist_ok=True)
            (self.folder / rel).rename(to)
            self._ok(self.http.post(f"{self.base}/done", json={"path": rel}, **self.kw))
        if a["op"] == "trash-srv":
            self._ok(self.http.post(f"{self.base}/trash", json={"path": rel, "to": a["to"], "srv": srv}, **self.kw))

    def exchange(self) -> list[tuple]:
        acts = self.plan()
        for a in acts:
            self.carry(a)
        return [(a["op"], a["path"]) for a in acts]


def _tree(folder: Path) -> dict[str, str]:
    """path -> content, but for the time in the names made for a conflict and in the trash."""
    return {STAMPED.sub("T", p.relative_to(folder).as_posix()): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


NAMES = ("a.txt", "b", ".env", "d/é ü.txt", "d/e/f.tar.gz", "d/e/+&=%.txt", "node_modules/x.js", "v/pyvenv.cfg", "v/lib.py", "d (1)/x.md")


def _edit(rng: random.Random, folder: Path, at: int) -> None:
    for rel in rng.sample(NAMES, rng.randint(0, 4)):
        p = folder / rel
        if p.exists() and rng.random() < 0.4:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(bytes(rng.choices(range(256), k=rng.randint(0, 40))))
            os.utime(p, (at, at))


rust = pytest.mark.skipif(not CORE.is_file() or os.name == "nt", reason="no front for this machine")


@pytest.fixture
def both(client, mx, monkeypatch):
    """The same state served by Python alone, and through the Rust front."""
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    hub = Hub(mx, monkeypatch)
    client.cookies.clear()
    client.cookies.update(hub.cookies)                               # one password for the state they share
    yield client, hub
    hub.stop()


@rust
def test_rust_and_python_carry_the_same_files_and_lose_none(both, mx):
    client, hub = both
    for seed in range(12):
        sides = [Computer(client, mx["tmp"] / f"p{seed}", f"py{seed}"), Computer(hub.http, mx["tmp"] / f"r{seed}", f"rs{seed}", cookies=hub.cookies)]
        for turn in range(6):
            done = []
            for c in sides:
                rng, held = random.Random(f"{seed}/{turn}"), lambda c=c: {*_tree(c.folder).values(), *_tree(c.server).values()}
                for p in (p for f in (c.folder, c.server) for p in f.rglob("*") if p.is_file() and STAMPED.search(str(p.relative_to(f)))):
                    p.unlink()                                           # turns of one second would give a copy a name twice
                old = held()
                _edit(rng, c.folder, 1_000_000 + turn)
                _edit(rng, c.server, 2_000_000 + turn)
                new = held() - old
                # the second one carries the copies the first made of what both sides had changed
                done.append([(op, STAMPED.sub("T", rel)) for _ in range(2) for op, rel in c.exchange()])
                assert c.plan() == [], (seed, turn)
                assert new <= held(), (seed, turn)                       # what was just written is somewhere, whoever won
            assert done[0] == done[1], (seed, turn)
            assert _tree(sides[0].folder) == _tree(sides[1].folder), (seed, turn)
            assert _tree(sides[0].server) == _tree(sides[1].server), (seed, turn)
            # both ends hold the same, but for "v", a Python environment as soon as one end has its file
            pc, srv = ({r for r in sync.scan(x) if not r.startswith("v/")} for x in (sides[1].folder, sides[1].server))
            assert pc == srv, (seed, turn)


@rust
def test_an_exchange_begun_by_one_goes_on_with_the_other(both, mx):
    client, hub = both
    c = Computer(hub.http, mx["tmp"] / "pc", "pc", cookies=hub.cookies)
    for i in range(20):
        (c.folder / f"{i}.txt").write_text(str(i))
    c.exchange()
    c.http, c.kw = client, {}
    assert c.plan() == [] and sync._load(c.pair["id"])["files"].keys() == {f"{i}.txt" for i in range(20)}
    (c.server / "3.txt").write_text("changed there")
    assert c.exchange() == [("down", "3.txt")]
    c.http, c.kw = hub.http, {"cookies": hub.cookies}
    assert c.plan() == [] and (c.folder / "3.txt").read_text() == "changed there"
    # at once, by both: nothing is written over
    for i in range(20, 60):
        (c.folder / f"{i}.txt").write_text(str(i))
    acts = c.plan()
    other = Computer.__new__(Computer)
    other.__dict__ = {**c.__dict__, "http": client, "kw": {}}
    lost: list[Exception] = []

    def run(who, part):
        try:
            for a in part:
                who.carry(a)
        except Exception as e:                                       # told to the test's own thread
            lost.append(e)
    threads = [threading.Thread(target=run, args=(w, p)) for w, p in ((c, acts[::2]), (other, acts[1::2]))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert lost == [] and c.plan() == [] and len(sync._load(c.pair["id"])["files"]) == 60


@rust
def test_the_front_answers_as_python_what_it_refuses(both, mx):
    client, hub = both
    pair = client.post("/api/kokpit/sync", json={"device": "x", "dir": "C:/x"}).json()
    base = f"/api/kokpit/sync/{pair['id']}"
    Path(pair["folder"], "here").write_text("x")
    ok = {"path": "a", "data": _b64(b"x"), "pc": [1, 1], "srv": None}
    asks = [("PUT", f"{base}/file", {**ok, "path": bad}) for bad in ("../x", "/etc/passwd", "a\\b", "a.", "")]
    asks += [("PUT", f"{base}/file", {**ok, "data": "é"}), ("PUT", f"{base}/file", {**ok, "pc": [1, -1]}),
             ("PUT", f"{base}/file", {**ok, "path": "here"}), ("POST", f"{base}/trash", {"path": "here", "to": "x/here", "srv": [1, 1]}),
             ("POST", f"{base}/trash", {"path": "here", "to": f"{sync.TRASH}/1/here", "srv": [1, 1]}),
             ("POST", f"{base}/plan", {"files": {"a": "x"}}), ("GET", f"{base}/file?path=nope", None), ("GET", f"{base}/file?path=..%2Fx", None),
             ("POST", "/api/kokpit/sync/0123456789abcdef/plan", {"files": {}}), ("GET", "/api/kokpit/sync/0123456789abcdef/file?path=a", None)]
    for method, url, body in asks:
        a, b = client.request(method, url, json=body), hub.http.request(method, url, json=body, cookies=hub.cookies)
        assert a.status_code == b.status_code >= 400 and a.json()["error"] == b.json()["error"], (method, url, body, a.text, b.text)
    # who may ask
    assert httpx_plain(hub, f"{base}/done", cookies=hub.cookies).json()["error"] == "csrf"
    assert httpx_plain(hub, f"{base}/done").status_code == 401
    assert hub.http.get(f"{base}/file?path=here").status_code == 401


def httpx_plain(hub, url: str, **kw):
    import httpx
    return httpx.post(f"http://127.0.0.1:{hub.port}{url}", json={"path": "a"}, **kw)


def test_what_cannot_be_read_is_never_taken_for_removed(client, mx, monkeypatch):
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    c = Computer(client, mx["tmp"] / "pc", "pc")
    for rel in ("a.txt", "d/b.txt"):
        (c.folder / rel).parent.mkdir(exist_ok=True)
        (c.folder / rel).write_text("x")
    c.exchange()
    ask = lambda **body: client.post(f"{c.base}/plan", json=body)    # noqa: E731
    known = sync.scan(c.folder)
    assert ask(files={"a.txt": known["a.txt"]}, unread=["d/"]).json()["actions"] == []
    if os.geteuid():
        (c.server / "d").chmod(0)
        assert c.plan() == []
        (c.server / "d").chmod(0o755)
    assert c.plan() == []
    c.server.rename(mx["tmp"] / "elsewhere")                          # a disk not mounted
    assert ask(files=known).json()["error"] == "folder_missing" and not c.server.exists()


def test_a_pair_survives_a_line_cut_inside_a_letter_and_odd_names(client, mx, monkeypatch):
    monkeypatch.setattr(sync, "root", lambda: mx["tmp"] / "Kokpit-PC")
    c = Computer(client, mx["tmp"] / "pc", "pc")
    c.exchange()
    log, known = sync._log(sync._load(c.pair["id"])), {"pc": [1, 1], "srv": [1, 1]}
    lines = [json.dumps([rel, known], ensure_ascii=False).encode() + b"\n" for rel in ("a\u2028b", "c", "é")]
    log.write_bytes(b"".join(lines)[:-len(lines[2]) + 3])             # as the Rust front writes it, then the power goes
    assert set(sync._load(c.pair["id"])["files"]) == {"a\u2028b", "c"} and sync.pairs("pc")
    old = c.server / "old"
    old.write_text("x")
    os.utime(old, (-5, -5))
    assert sync.scan(c.server)["old"] == sync._stat(old) == [1, 0]
    Path(os.fsdecode(bytes(c.server / "n") + b"\xff")).write_text("x")
    assert set(sync.scan(c.server)) == {"old"}


@rust
def test_a_file_received_never_makes_the_folder_again_nor_follows_a_link(both, mx):
    client, hub = both
    ask = lambda c, rel: c.http.put(f"{c.base}/file", json={"path": rel, "data": _b64(b"new"), "pc": [3, 1], "srv": None}, **c.kw)  # noqa: E731
    for c in (Computer(client, mx["tmp"] / "p", "p"), Computer(hub.http, mx["tmp"] / "r", "r", cookies=hub.cookies)):
        away = mx["tmp"] / "away"
        away.write_text("mine")
        (c.server / f".{os.getpid()}{sync.TMP}").symlink_to(away)
        assert ask(c, "a").status_code == 200 and away.read_text() == "mine"
        c.server.rename(mx["tmp"] / f"gone-{c.folder.name}")
        assert ask(c, "b").status_code == 409 and not c.server.exists()
