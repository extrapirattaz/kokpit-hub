"""The owner's advisers become agents, once, and nothing of the owner's is replaced."""
from __future__ import annotations

from maxxing import agents, config, kokpit_access, kokpit_advisers, workspace


def test_each_adviser_kept_becomes_one_agent_once(mx):
    workspace.create_project("general")
    workspace.create_topic("general", "inbox")
    config.replace_config(language="fr", agents_page=False)
    kokpit_access.save_adviser("coach", "Coach sportif", "Help the person train every week.")
    kokpit_access.remove_adviser("writing")
    mine = agents.create(kokpit_advisers.HOME, "lecture", {"name": "Lecture", "description": "mine"})
    made = kokpit_advisers.move()
    assert sorted(p.rsplit("/", 1)[1] for p in made) == ["coach-sportif", "guide", "idees", "organisation"]
    guide = agents.get(f"{kokpit_advisers.HOME}/agents/guide")
    assert (guide["display_name"], guide["folder"], guide["sandbox"]) == ("Guide", "Conseillers", False)
    assert agents.get(mine["path"])["description"] == "mine" and config.load_config()["agents_page"] is True
    agents.delete(made[0])                                   # the owner's choice holds
    assert kokpit_advisers.move() == [] and made[0] not in [a["path"] for a in agents.list_agents()]


def test_without_a_workspace_yet_it_waits_for_a_next_start(mx, monkeypatch):
    monkeypatch.setattr(kokpit_advisers, "HOME", "projects/none/topics/inbox")
    assert kokpit_advisers.move() == [] and not config.load_config()[kokpit_advisers.DONE]


def test_the_server_that_stops_drops_the_move(mx):
    kokpit_advisers.start()
    timer = kokpit_advisers._timer
    kokpit_advisers.stop()
    assert timer.finished.is_set() and kokpit_advisers._timer is None


def test_partial_move_retries_only_missing_agents(mx, monkeypatch):
    workspace.create_project("general")
    workspace.create_topic("general", "inbox")
    create = agents.create

    def unavailable(topic, name, fields):
        if name == "guide":
            raise agents.AgentError(503, "busy", "temporarily unavailable")
        return create(topic, name, fields)

    config.replace_config(language="fr")
    with monkeypatch.context() as patch:
        patch.setattr(agents, "create", unavailable)
        assert kokpit_advisers.move()
        assert not config.load_config()[kokpit_advisers.DONE]
    assert kokpit_advisers.move() == [f"{kokpit_advisers.HOME}/agents/guide"]
    assert config.load_config()[kokpit_advisers.DONE]
