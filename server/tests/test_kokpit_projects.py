"""Kokpit projects: a folder of the server (the conversations work there), a project of the KNO vault, one click to
connect KNO; and the owner's Talk routes."""
from __future__ import annotations

import os
import stat
import textwrap

# the engines (providers, the runner) are imported inside the tests: imported at collection, before `mx` sets the
# workspace, they leave the engine registry empty for the whole run (see test_kokpit_memory.py).
from maxxing import config, kokpit_projects


def _fake_kno(mx, monkeypatch):
    """A `kno` that lists two projects of a vault at mx/tmp/vault."""
    vault = mx["tmp"] / "vault"
    (vault / "EON").mkdir(parents=True)
    (vault / "kno.toml").write_text("")
    exe = mx["tmp"] / "kno"
    exe.write_text(textwrap.dedent("""\
        #!/bin/sh
        echo "prj_01a | EON | development | EON"
        echo "prj_02b | Outside | active | ../../etc"
        """))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(kokpit_projects, "kno_bin", lambda: str(exe))
    config.update_config(kno_vault=str(vault))
    return vault


def test_a_project_works_in_its_own_folder(client, mx):
    from maxxing.sessions import runner
    work = mx["tmp"] / "real project"
    work.mkdir()
    r = client.post("/api/kokpit/projects", json={"name": "Mon Projet", "folder": str(work)})
    assert r.status_code == 200, r.text
    name = r.json()["name"]
    assert name == "mon-projet" and r.json()["folder"] == str(work.resolve())
    tree = {p["name"]: p for p in client.get("/api/workspace/tree").json()["projects"]}
    assert [t["name"] for t in tree[name]["topics"]] == ["main"] and tree[name]["folder"] == str(work.resolve())
    meta = {"path": f"projects/{name}/topics/main"}
    assert runner.Runner._cwd(config.load_config(), meta) == str(work.resolve())
    # nothing of the product is written into the real folder
    assert list(work.iterdir()) == []


def test_a_folder_must_exist_and_be_absolute(client, mx):
    assert client.post("/api/kokpit/projects", json={"name": "x", "folder": "relative/path"}).status_code == 422
    assert client.post("/api/kokpit/projects", json={"name": "x", "folder": str(mx["tmp"] / "nope")}).status_code == 404
    assert client.post("/api/kokpit/projects", json={"name": "  "}).status_code == 422


def test_an_accented_name_keeps_its_letters(client):
    assert client.post("/api/kokpit/projects", json={"name": "Démo dossier"}).json()["name"] == "demo-dossier"


def test_without_a_folder_the_workspace_stays(client, mx):
    from maxxing.sessions import runner
    name = client.post("/api/kokpit/projects", json={"name": "plain"}).json()["name"]
    cwd = runner.Runner._cwd(config.load_config(), {"path": f"projects/{name}/topics/main"})
    assert cwd == str((mx["ws"] / f"projects/{name}/topics/main").resolve())


def test_kno_projects_bring_their_folder_and_stay_in_the_vault(client, mx, monkeypatch):
    vault = _fake_kno(mx, monkeypatch)
    status = client.get("/api/kokpit/kno").json()
    assert status["available"] and status["vault"] == str(vault.resolve())
    assert [p["id"] for p in status["projects"]] == ["prj_01a"]     # the one outside the vault is dropped
    r = client.post("/api/kokpit/projects", json={"name": "EON", "kno": "prj_01a"})
    assert r.status_code == 200, r.text
    assert r.json()["kno"] == {"id": "prj_01a", "name": "EON"} and r.json()["folder"] == str((vault / "EON").resolve())
    note = kokpit_projects.note_of("projects/eon/topics/main")
    assert "prj_01a" in note and "kno_context" in note
    assert client.post("/api/kokpit/projects", json={"name": "x", "kno": "prj_99"}).status_code == 404


def test_link_and_unlink_an_existing_project(client, mx, monkeypatch):
    _fake_kno(mx, monkeypatch)
    name = client.post("/api/kokpit/projects", json={"name": "later"}).json()["name"]
    r = client.patch(f"/api/kokpit/projects/{name}", json={"kno": "prj_01a"})
    assert r.status_code == 200 and r.json()["kno"]["id"] == "prj_01a"
    r = client.patch(f"/api/kokpit/projects/{name}", json={"kno": "", "folder": ""})
    assert r.json() == {"name": name, "folder": "", "kno": None, "pc": None}


def test_a_new_folder_for_a_project(client, mx):
    at = str(mx["tmp"])
    r = client.post("/api/kokpit/folders", json={"parent": at, "name": "Mon jeu"})
    assert r.status_code == 200 and r.json()["path"] == f"{at}/Mon jeu" and (mx["tmp"] / "Mon jeu").is_dir()
    for body, code in (({"parent": at, "name": "Mon jeu"}, 409), ({"parent": at, "name": "../x"}, 422),
                       ({"parent": at + "/nope", "name": "x"}, 404), ({"parent": "relative", "name": "x"}, 422)):
        assert client.post("/api/kokpit/folders", json=body).status_code == code, body


def test_connect_kno_in_one_click(client, mx, monkeypatch):
    from maxxing import mcp
    _fake_kno(mx, monkeypatch)
    added = []
    monkeypatch.setitem(mcp.__dict__, "servers", lambda: [{"name": "kno", "where": {"path": ""}}] if added else [])
    monkeypatch.setitem(mcp.__dict__, "add", lambda name, spec, where: added.append(spec) or {"exposed": []})
    r = client.post("/api/kokpit/kno/connect")
    assert r.status_code == 200, r.text
    assert r.json()["connected"] and "mcp --vault" in added[0]["command"]
    assert config.load_config()["memory_provider"] == "kno"


def test_connecting_makes_the_first_vault_and_disconnecting_leaves_it(client, mx, monkeypatch):
    from maxxing import kokpit_memory, mcp
    exe, home = mx["tmp"] / "kno", mx["tmp"] / "home"
    home.mkdir()
    exe.write_text('#!/bin/sh\n[ "$1" = init ] && mkdir -p "$2" && touch "$2/kno.toml"\nexit 0\n')
    exe.chmod(0o755)
    monkeypatch.setattr(kokpit_projects, "kno_bin", lambda: str(exe))
    monkeypatch.setattr(kokpit_projects.Path, "home", staticmethod(lambda: home))
    monkeypatch.delenv("KNO_VAULT", raising=False)
    kept = []
    monkeypatch.setitem(mcp.__dict__, "servers", lambda: list(kept))
    monkeypatch.setitem(mcp.__dict__, "add", lambda name, spec, where: kept.append({"id": "k", "name": name, "where": {"path": ""}}) or {"exposed": []})
    monkeypatch.setitem(mcp.__dict__, "remove", lambda i: kept.clear())
    s = client.get("/api/kokpit/kno").json()
    assert s["installed"] and not s["available"] and not s["connected"]
    (home / "KNO").mkdir()
    (home / "KNO" / "mine.txt").write_text("not a vault")
    assert client.post("/api/kokpit/kno/connect").status_code == 409             # never mixed with someone's files
    (home / "KNO" / "mine.txt").unlink()
    s = client.post("/api/kokpit/kno/connect").json()
    assert s["connected"] and s["vault"] == str(home / "KNO")
    # a harness without MCP servers gets the command, the others the tools
    assert "kno_context then" in kokpit_memory.note() and f"{exe} -C {home / 'KNO'}" in kokpit_memory.note(mcp=False)
    s = client.post("/api/kokpit/kno/disconnect").json()
    assert not s["connected"] and s["available"] and (home / "KNO" / "kno.toml").is_file()
    assert kokpit_memory.note() == "" == kokpit_memory.note(mcp=False)


def test_kno_without_an_mcp_store_says_so_instead_of_failing(client, mx, monkeypatch):
    from maxxing import mcp

    def gone(*_a, **_k):
        raise RuntimeError("no engine keeps MCP servers")
    _fake_kno(mx, monkeypatch)
    monkeypatch.setitem(mcp.__dict__, "servers", gone)
    monkeypatch.setitem(mcp.__dict__, "add", gone)
    r = client.get("/api/kokpit/kno")
    assert r.status_code == 200 and r.json()["connected"] is False
    r = client.post("/api/kokpit/kno/connect")
    assert r.status_code == 502 and r.json()["error"] == "mcp_unavailable"


def test_bad_names_and_paths_are_refused_not_crashed(client):
    assert client.patch("/api/kokpit/projects/Foo Bar", json={"folder": ""}).status_code == 400
    assert client.get("/api/kokpit/folders", params={"path": "/tmp/a\x00b"}).status_code in (404, 422)
    r = client.post("/api/kokpit/projects", json={"name": "Nul", "folder": "/tmp/a\x00b"})
    assert r.status_code == 422


def test_folders_lists_sub_folders_only(client, mx):
    base = mx["tmp"] / "browse"
    (base / "a").mkdir(parents=True)
    (base / ".hidden").mkdir()
    (base / "file.txt").write_text("x")
    r = client.get("/api/kokpit/folders", params={"path": str(base)})
    assert r.json()["folders"] == ["a"] and r.json()["parent"] == str(base.parent.resolve())
    assert client.get("/api/kokpit/folders", params={"path": "relative"}).status_code == 404


def test_the_owner_talks_through_the_routes(client):
    overview = client.get("/api/kokpit/talk").json()
    assert {"chats", "models", "advisers", "features"} <= set(overview)
    chat = client.post("/api/kokpit/talk", json={"mode": "chat"}).json()
    assert client.get(f"/api/kokpit/talk/{chat['id']}").json()["id"] == chat["id"]
    assert client.delete(f"/api/kokpit/talk/{chat['id']}").status_code == 200
    assert chat["id"] not in [c["id"] for c in client.get("/api/kokpit/talk").json()["chats"]]


def test_ollama_is_a_local_provider_without_a_key(mx, monkeypatch):
    from maxxing import providers
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    local = next(p for p in providers.all_providers() if p["id"] == "ollama")
    assert local["local"] and local["openai"].endswith("/v1")
    assert providers.key_value({}, "ollama") == providers.LOCAL_KEY
    assert os.environ.get("OLLAMA_API_KEY") is None
