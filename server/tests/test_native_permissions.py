"""The permission modes of each harness itself (engines.permissions), picked in a conversation."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import wait_for

from maxxing import engines
from maxxing.api.engines import KOKPIT_HARNESSES
from maxxing.engines import acp, claude_code, codex, copilot, deepseek_harness, opencode, qwen

KINDS = {"auto", "full", "edits", "ask", "refuse", "folder", "read"}


def _calls() -> list[dict]:
    f = Path(os.environ["FAKE_CLAUDE_DIR"]) / "calls.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


@pytest.mark.parametrize("eng", KOKPIT_HARNESSES)
def test_every_harness_declares_its_modes_and_one_automatic(eng):
    rows = engines.caps(eng)["permissions"]
    assert {r["kind"] for r in rows} <= KINDS and len({r["id"] for r in rows}) == len(rows)
    default = [r for r in rows if r.get("default")]
    assert len(default) == 1 and default[0]["kind"] in ("auto", "full")
    assert engines.permission(eng) == engines.permission(eng, "no-such-mode") == default[0]


def _turn(cls, native: str, **more):
    t = SimpleNamespace(spec=SimpleNamespace(native=native, only_kinds=None, add_dirs=[], **more), allows=lambda: True,
                        MODE=getattr(cls, "MODE", ""), thread="", model="ollama/m")
    return t


def test_each_harness_is_given_its_own_mode_and_none_changes_nothing(monkeypatch):
    assert claude_code.permission_args("default", "manual")[0] == ["--permission-mode", "manual"]
    assert claude_code.permission_args("default", "auto")[0] == ["--permission-mode", "acceptEdits"]   # (with the judge)
    assert claude_code.permission_args("bypass", "bypassPermissions")[0] == ["--dangerously-skip-permissions"]
    assert codex.permission_args("") == codex.permission_args("danger-full-access") \
        == ["--dangerously-bypass-approvals-and-sandbox"]
    assert codex.permission_args("approve-for-me") == ["--approve-for-me"]
    assert codex.permission_args("read-only")[:2] == ["-s", "read-only"]
    assert acp.Turn.before_prompt(_turn(qwen.Turn, "auto")) == [("session/set_mode", {"modeId": "auto"})]
    assert acp.Turn.before_prompt(_turn(qwen.Turn, "")) == [("session/set_mode", {"modeId": "yolo"})]
    assert copilot.Turn.before_prompt(_turn(copilot.Turn, "off"))[0][1]["value"] == "off"
    assert copilot.Turn.before_prompt(_turn(copilot.Turn, ""))[0][1]["value"] == "on"
    monkeypatch.setattr(deepseek_harness, "command", lambda b: [b])
    argv = deepseek_harness.Turn.argv(_turn(deepseek_harness.Turn, "workspace-write"), "dsh")
    assert argv[argv.index("--permission-mode") + 1] == "workspace-write"
    assert "plan" in opencode.Turn.argv(_turn(opencode.Turn, "plan"), "opencode")
    assert "plan" not in opencode.Turn.argv(_turn(opencode.Turn, ""), "opencode")


def test_the_conversation_chooses_then_the_topic_then_the_harness(client):
    from maxxing.sessions import runner
    pick = runner.native_permission
    assert pick({}, "qwen", "auto")["id"] == "auto"
    assert pick({"permission": "yolo"}, "qwen", "default")["id"] == "yolo"
    assert pick({}, "qwen", "default") is pick({}, "qwen", "bypass") is None      # the owner chose that for the topic
    assert pick({"cron": True}, "qwen", "auto") is None               # nobody to ask
    assert pick({"temp_box": "/x"}, "qwen", "auto") is None and pick({"chat_tools": True}, "qwen", "auto") is None


def test_a_conversation_runs_in_the_mode_it_picked(client, topic, mx):
    first = client.post("/api/sessions", json={"path": topic, "message": "hello", "permission": "bypassPermissions"}).json()
    assert first["permission"] == "bypassPermissions"
    wait_for(lambda: any("--dangerously-skip-permissions" in c["argv"] for c in _calls()), timeout=15)
    s = client.post("/api/sessions", json={"path": topic, "message": "APPROVE push", "permission": "manual"}).json()
    assert s["permission"] == "manual"
    p = wait_for(lambda: client.get(f"/api/approvals?session={s['id']}").json()["approvals"], timeout=15)[0]
    argv = _calls()[-1]["argv"]
    assert argv[argv.index("--permission-mode") + 1] == "manual" and "--permission-prompt-tool" in argv
    assert client.post(f"/api/approvals/{p['id']}", json={"decision": "allow"}).status_code == 200
    url = f"/api/sessions/{s['id']}"
    r = client.patch(url, json={"permission": "yolo"})
    assert r.status_code == 400 and "bad_permission" in r.text           # another harness's mode
    assert client.patch(url, json={"permission": ""}).json()["permission"] == ""


def test_full_access_chosen_for_the_topic_is_full_access(client, topic, mx):
    from maxxing import workspace
    workspace.set_topic_permission_mode(topic, "bypass")
    n = len(_calls())
    client.post("/api/sessions", json={"path": topic, "message": "hi NOTOOL"})
    wait_for(lambda: len(_calls()) > n)
    assert "--dangerously-skip-permissions" in _calls()[-1]["argv"]


def test_a_continuation_keeps_the_harness_its_computer_and_its_mode(client, topic, mx):
    from maxxing.sessions import store
    sid = client.post("/api/sessions", json={"path": topic, "message": "hi NOTOOL"}).json()["id"]
    wait_for(lambda: (store.read(sid) or {}).get("state") == "idle" and store.read(sid).get("turns"))
    store.update(sid, harness="codex", permission="read-only", on="pc")
    assert client.get(f"/api/sessions/{sid}").json()["engine_choice"] == "codex"            # what the chat shows
    new = store.read(client.post(f"/api/sessions/{sid}/handoff").json()["id"])
    assert (new["harness"], new["permission"], new["on"]) == ("codex", "read-only", "pc")
    client.patch(f"/api/sessions/{new['id']}", json={"engine": ""})                         # another harness chosen
    m = store.read(new["id"])
    assert not m.get("harness") and not m.get("permission")


def test_changing_the_harness_drops_the_mode_of_the_old_one(client, topic, monkeypatch):
    s = client.post("/api/sessions", json={"path": topic, "permission": "acceptEdits"}).json()
    from maxxing.sessions import service
    monkeypatch.setattr(service, "_check_engine", lambda e: e)          # (qwen is not installed here)
    assert s["permission"] == "acceptEdits"
    assert service.update_session(s["id"], engine="qwen")["permission"] == ""
