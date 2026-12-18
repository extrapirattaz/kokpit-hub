"""Kokpit's agent maker: the skills an agent writes itself (Hermes style), its next scheduled run, and the machines the
owner names with a role (a VPS, a data center...)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from maxxing import agents, crons
from maxxing import kokpit_machines as km

A = "projects/acme/topics/blog/agents/watcher"


def _make(client, topic):
    assert client.put("/api/settings", json={"agents_page": True}).status_code == 200
    body = {"topic_path": topic, "name": "watcher", "display_name": "Watcher", "description": ""}
    r = client.post("/api/agents", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _skill(name: str, desc: str) -> None:
    d = agents.folder(A) / agents.SKILLS_DIR / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n1. Do it.\n")


def test_a_new_agent_has_no_skill_and_is_told_how_to_write_them(client, topic):
    a = _make(client, topic)
    assert a["skills"] == [] and a["next_run"] is None
    run = agents.run_settings(A)
    chat = agents.run_settings(A, manager=True)
    for note in (run["system_note"], chat["system_note"]):
        assert "skills/<name>/SKILL.md" in note and "You have no skill yet." in note
    assert agents.MANAGER_NEW.format(path=A) in chat["system_note"]          # empty: it still learns its role by talking


def test_skills_it_wrote_are_listed_and_given_back_to_each_turn(client, topic):
    _make(client, topic)
    _skill("market-brief", "Morning summary of the markets and AI news")
    _skill("security-scan", "Read-only audit of the machines")
    (agents.folder(A) / agents.SKILLS_DIR / "notes.txt").write_text("not a skill")
    note = agents.run_settings(A)["system_note"]
    assert "- market-brief: Morning summary of the markets and AI news (" in note
    assert "- security-scan: Read-only audit" in note and "no skill yet" not in note
    listed = next(x for x in client.get("/api/agents").json()["agents"] if x["path"] == A)
    assert listed["skills"] == ["market-brief", "security-scan"]
    assert client.get("/api/agents/acme/blog/watcher").json()["skills"] == ["market-brief", "security-scan"]


def test_next_run_is_the_earliest_of_its_schedules(client, topic):
    _make(client, topic)
    jobs = [{"topic_path": A, "next_run": 2000.0}, {"topic_path": A, "next_run": 1500.0},
            {"topic_path": A, "next_run": None}, {"topic_path": "projects/acme/topics/blog", "next_run": 10.0}]
    assert agents._plan(A, jobs)["next_run"] == 1500.0
    assert agents._plan(A, [])["next_run"] is None


def test_a_real_schedule_gives_the_agent_a_next_run(client, topic, monkeypatch):
    _make(client, topic)
    monkeypatch.setattr(crons, "list_jobs", lambda: [{"topic_path": A, "next_run": 4102444800.0}])
    assert client.get("/api/agents/acme/blog/watcher").json()["next_run"] == 4102444800.0


def test_the_owner_adds_names_and_forgets_a_machine(client):
    r = client.put("/api/kokpit/machines/vps.example.org", json={"label": "Hostinger", "role": "vps"})
    assert r.status_code == 200, r.text
    assert km.labels()["vps.example.org"] == {"label": "Hostinger", "role": "vps"}
    assert client.put("/api/kokpit/machines/dc.example.org", json={"role": "datacenter"}).status_code == 200
    assert client.put("/api/kokpit/machines/x.example.org", json={"role": "root"}).status_code == 422
    assert client.put("/api/kokpit/machines/x.example.org", json={"label": 3}).status_code == 422
    assert client.delete("/api/kokpit/machines/vps.example.org").json() == {"ok": True}
    assert "vps.example.org" not in km.labels() and "dc.example.org" in km.labels()


def test_machine_changes_are_owner_only(client):
    anon = TestClient(client.app)
    assert anon.put("/api/kokpit/machines/nas.local", json={"role": "storage"}).status_code == 401
    assert anon.delete("/api/kokpit/machines/nas.local").status_code == 401
