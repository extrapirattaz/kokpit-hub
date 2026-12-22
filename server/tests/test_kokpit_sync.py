"""A folder of a computer kept the same as a folder of the server: what is carried which way, and that nothing is lost."""
from __future__ import annotations

import base64
import os

from maxxing import kokpit_sync as sync

STAMP = "20261217-120000"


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
