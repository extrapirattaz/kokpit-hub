"""Kokpit's project mode: the conversations of a project, what a model may read and write there, its two helpers."""
from __future__ import annotations

import asyncio
import json

import pytest

from maxxing import kokpit_access as access
from maxxing import kokpit_chat as chat
from maxxing import kokpit_project_tools as inside
from maxxing import kokpit_sync as sync
from maxxing import kokpit_tools as tools

from test_kokpit_access import MODEL, _add, _device, _fresh_limiter  # noqa: F401
from test_kokpit_talk import _call, _owner_ask, _say, model  # noqa: F401
from test_local_models import SEEN, ollama  # noqa: F401


@pytest.fixture
def project(client, mx):
    folder = mx["tmp"] / "Jeu"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "player.py").write_text("import os\n\nclass PlayerController:\n    speed = 4\n")
    (folder / "README.md").write_text("# Jeu\nLe moteur choisi est Godot.\n")
    (folder / ".env").write_text("TOKEN=hidden-value\n")
    (mx["tmp"] / "outside.txt").write_text("hidden-value")
    (folder / "link.txt").symlink_to(mx["tmp"] / "outside.txt")
    name = client.post("/api/kokpit/projects", json={"name": "Jeu", "folder": str(folder)}).json()["name"]
    return {"name": name, "folder": folder}


def _new(client, project, **body):
    r = client.post("/api/kokpit/talk", json={"project": project["name"], **body})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _names(body: dict) -> set[str]:
    return {t["function"]["name"] for t in body.get("tools") or []}


def test_a_model_reads_the_project_and_nothing_else(project):
    run = lambda name, **a: asyncio.run(tools.run(name, json.dumps(a), inside.NAMES, [], [], project["name"]))[0]
    assert "src/ (1 files)" in run("list_files") and ".env" not in run("list_files")
    assert "src/player.py:3: class PlayerController:" in run("search_files", words="playercontroller")
    assert "3: class PlayerController:" in run("read_file", path="src/player.py")
    for bad in ("../outside.txt", "link.txt", ".env", "/etc/passwd", "src/../../outside.txt", "nope"):
        out = run("read_file", path=bad)
        assert out.startswith("Failed") and "hidden-value" not in out, bad
    assert "hidden-value" not in run("search_files", words="hidden value TOKEN")


def test_an_idea_is_written_once_and_its_last_version_kept(client, project):
    run = lambda **a: asyncio.run(tools.run("save_idea", json.dumps(a), {"save_idea"}, [], [], project["name"]))[0]
    assert run(title="Mode nuit", text="Un mode sombre.") == "Written in Idées/mode-nuit.md"
    run(title="Mode nuit", text="Un mode sombre, le soir seulement.")
    note = project["folder"] / inside.IDEAS_DIR / "mode-nuit.md"
    assert "le soir seulement" in note.read_text() and 'title: "Mode nuit"' in note.read_text()
    kept = list((project["folder"] / sync.TRASH).rglob("mode-nuit.md"))
    assert len(kept) == 1 and "Un mode sombre." in kept[0].read_text()
    assert [i["title"] for i in client.get(f"/api/kokpit/projects/{project['name']}").json()["ideas"]] == ["Mode nuit"]
    assert run(title="../../x", text="y").startswith("Written in Idées/")
    assert run(title="", text="y").startswith("Failed")


def test_the_ideas_folder_never_leads_outside(project, mx):
    (project["folder"] / inside.IDEAS_DIR).symlink_to(mx["tmp"])
    out = asyncio.run(tools.run("save_idea", {"title": "a", "text": "b"}, {"save_idea"}, [], [], project["name"]))[0]
    assert out.startswith("Failed") and not (mx["tmp"] / "a.md").exists()


def test_the_idea_helper_asks_and_waits(client, ollama, model, project):
    cid = _new(client, project, mode="advisers", adviser="idea")
    model.answers = [[_call("save_idea", title="Noyau", text="Un OS")],
                     [_call("ask_question", question="Quel noyau ?", options=["Linux", "Le tien"], explanation="Le `noyau`...")]]
    lines = _owner_ask(client, cid)
    assert len(model.asked) == 2 and lines[-1]["done"]                       # the turn ends with the question
    said = access.thread(cid)[-1]["content"]
    card = json.loads(said.split("```kokpit-question\n")[1].split("\n```")[0])
    assert card == {"question": "Quel noyau ?", "options": ["Linux", "Le tien"], "why": "Le 'noyau'..."}
    assert (project["folder"] / "Idées" / "noyau.md").exists()
    # it searches the web, never opens a page: the project's files stay here
    assert {"web_search", "ask_question", "save_idea", "read_file"} <= _names(model.asked[0])
    assert "read_page" not in _names(model.asked[0])


def test_the_project_helper_and_chat_only_read(client, ollama, model, project):
    for body in ({"mode": "advisers", "adviser": "project"}, {"mode": "chat"}):
        cid = _new(client, project, **body)
        model.asked.clear()
        model.answers = [[_call("search_files", words="Godot")], [_say("Godot, README.md:2")]]
        assert _owner_ask(client, cid)[-1]["done"]
        assert _names(model.asked[0]) == inside.READ_NAMES
        assert "Godot" in model.asked[1]["messages"][-1]["content"]


def test_the_conversations_of_a_project_are_found(client, project, mx):
    mine, other = _new(client, project, mode="chat"), access.new_chat(chat.OWNER, "chat")["id"]
    access.add_message(mine, "assistant", "On a choisi PostgreSQL pour les parties", MODEL)
    access.add_message(other, "assistant", "PostgreSQL ailleurs", MODEL)
    run = lambda name, **a: asyncio.run(tools.run(name, a, inside.NAMES, [], [], project["name"]))[0]
    found = run("search_project_conversations", words="postgresql")
    assert mine in found and other not in found
    assert "pour les parties" in run("read_project_conversation", id=mine)
    assert run("read_project_conversation", id=other).startswith("Failed")


def test_a_server_added_by_hand_never_gets_the_files(client, ollama, model, project, monkeypatch):
    real = chat.text_models

    async def added(*a, **k):
        return [{**m, "added": True} for m in await real(*a, **k)]
    monkeypatch.setattr(chat, "text_models", added)
    _owner_ask(client, _new(client, project, mode="chat"))
    assert not _names(model.asked[0]) and "cannot see its files" in model.asked[0]["messages"][0]["content"]


def test_helpers_exist_only_in_a_project(client, project):
    assert client.post("/api/kokpit/talk", json={"mode": "advisers", "adviser": "idea"}).status_code == 422
    assert client.post("/api/kokpit/talk", json={"mode": "chat", "project": "nope"}).status_code == 404
    assert client.post("/api/kokpit/talk", json={"mode": "chat", "project": "../x"}).status_code in (400, 422)
    listed = client.get("/api/kokpit/talk").json()
    assert {h["id"] for h in listed["helpers"]} == {"idea", "project"}
    cid = _new(client, project, mode="chat")
    assert {c["id"]: c["project"] for c in client.get("/api/kokpit/talk").json()["chats"]}[cid] == project["name"]


def test_a_person_never_opens_a_project(client, ollama, project):
    m = _add(client, models=[MODEL], daily_tokens=0)
    made = _device(client, m["id"]).post("/kokpit/api/chats", json={"mode": "chat", "project": project["name"]}).json()
    assert access.chat(m["id"], made["id"])["project"] == ""


def test_a_project_without_a_linked_folder_shows_its_notes_and_every_topic(mx):
    from maxxing import kokpit_project_tools as tools, kokpit_projects, workspace
    workspace.create_project("carnet")
    folder = mx["ws"] / "projects" / "carnet"
    (folder / "notes").mkdir(exist_ok=True)
    (folder / "notes" / "choix.md").write_text("On garde le tourniquet.", encoding="utf-8")
    assert kokpit_projects.place("carnet") == folder.resolve()
    assert "notes/choix.md" in tools.run("search_files", {"words": "tourniquet"}, "carnet")[0]
