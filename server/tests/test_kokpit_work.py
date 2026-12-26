"""Work in a temporary environment, "Allow everything", follow-ups an automatic agent plans for itself, what KNO is
told about the writer, and the model files found on disk."""
from __future__ import annotations

import shutil
from types import SimpleNamespace
from pathlib import Path

import pytest

from maxxing import agent_guard, cli, config, kokpit_memory
from maxxing import local_models as lm


def _sessions():
    # imported in the test, not at collection: an early import of the sessions package breaks test_kokpit_memory
    from maxxing.sessions import runner, service, store
    return runner, service, store


def test_a_temporary_environment_lives_and_goes_with_its_conversation(client, topic, mx):
    runner, service, store = _sessions()
    up = mx["state"] / "uploads"
    up.mkdir(exist_ok=True)
    s = service.create_session(topic, title="Unzip", temp_box=True)
    meta = store.read(s["id"])
    box = Path(meta["temp_box"])
    assert box.is_dir() and box.parent == mx["ws"] / service.BOXES and meta["permission_mode"] == "sandbox"
    assert s["temp_box"] == str(box)
    assert runner.Runner._cwd(config.load_config(), meta) == str(box)          # the turns work there, nothing else
    pol = agent_guard.temp_policy(str(box))
    assert pol.write == [str(box)] and not pol.retry_outside and pol.walled
    assert service._into_box(meta, []) == []
    f = mx["tmp"] / "secret.zip"
    f.write_bytes(b"PK")
    assert service._into_box(meta, [str(f)]) == [str(box / "inbox" / "secret.zip")]
    assert (box / "inbox" / "secret.zip").read_bytes() == b"PK"
    service.delete_session(s["id"])
    assert not box.exists()


@pytest.mark.skipif(not shutil.which("bwrap"), reason="bubblewrap")
def test_a_sandbox_sees_its_own_folder_only(client, topic, mx):
    """A member's sandbox runs with the same walls: neither the owner's projects nor another sandbox are readable."""
    import test_engine_sandbox as walls
    runner, service, store = _sessions()
    from maxxing.engines import contract, sandbox
    mine, other = (Path(store.read(service.create_session("", title=t, temp_box=True)["id"])["temp_box"]) for t in "ab")
    project = mx["ws"] / topic / "plan.md"
    for f in (mine / "f", other / "f", project, mx["ws"] / "memory.md"):
        f.write_text("private")
    w = sandbox.walls_of(contract.TurnSpec(session="s", cwd=str(mine), policy=agent_guard.temp_policy(str(mine))))
    sh = "; ".join(f"grep -c private {f} 2>/dev/null || echo closed" for f in (mine / "f", other / "f", project, mx["ws"] / "memory.md"))
    out = walls._box(w, sh + f"; echo x > {mine}/new && echo wrote", mine)
    assert [x for x in out if x != "0"] == ["1", "closed", "closed", "closed", "wrote"], out
    assert project.read_text() == "private" and (mine / "new").exists()


@pytest.mark.parametrize("known, first", [(True, "OOMPolicy=continue"), (False, "MemoryMax=8G")])
def test_the_limits_of_a_sandbox_stay_on_an_older_systemd(mx, monkeypatch, known, first):
    _sessions()
    from types import SimpleNamespace
    from maxxing.sessions import spawn
    monkeypatch.setattr(spawn.config, "user_mode", lambda: True)
    monkeypatch.setattr(spawn.shutil, "which", lambda name: name)
    monkeypatch.setattr(spawn.subprocess, "run", lambda cmd, **k: SimpleNamespace(returncode=0 if known or "OOMPolicy=continue" not in cmd else 1))
    cmd = spawn.box_scope({})
    assert cmd[cmd.index("-p") + 1] == first and "MemoryMax=8G" in cmd and cmd[-1] == "--"


def test_boxes_of_gone_sessions_are_swept(client, topic, mx):
    runner, service, store = _sessions()
    s = service.create_session(topic, title="x", temp_box=True)
    orphan = mx["ws"] / service.BOXES / "0123456789abcdef"
    orphan.mkdir()
    assert service.sweep_boxes() == 1 and not orphan.exists() and Path(store.read(s["id"])["temp_box"]).is_dir()
    service.delete_session(s["id"])
    assert not (mx["ws"] / service.BOXES / s["id"]).exists()


def test_allow_everything_is_a_switch_of_the_conversation(client, topic):
    runner, service, store = _sessions()
    s = client.post("/api/sessions", json={"path": topic}).json()
    assert s["full_access"] is False and s["temp_box"] is None
    assert client.patch(f"/api/sessions/{s['id']}", json={"full_access": True}).json()["full_access"] is True
    assert "sudo" in runner.ROOT_COMMANDS
    r = client.get("/api/kokpit/full-access").json()
    assert r["setup"].startswith("echo '") and "NOPASSWD" in r["setup"] and r["undo"].startswith("sudo rm")
    first = client.post("/api/sessions", json={"path": topic, "full_access": True}).json()
    assert first["full_access"] is True                   # on from the first message, before any PATCH


def test_every_harness_works_in_a_temporary_environment(mx):
    runner, service, store = _sessions()
    from maxxing import engines
    secrets = agent_guard.temp_policy(str(mx["tmp"] / "box")).deny
    walled = [e for e in engines.registry() if engines.caps(e)["sandbox"] == "harness"]
    assert {"copilot", "codex", "opencode", "vibe"} <= set(walled)
    for e in walled:
        deny = secrets + runner.root_rules(e, True)
        assert engines.unsupported(e, mode="sandbox", sandbox=True, tools=([], deny)) == "", e
        assert len(runner.root_rules(e, False)) == len(runner.ROOT_COMMANDS)        # outside the walls: the rules stay
    assert len(runner.root_rules("claude-code", True)) == len(runner.ROOT_COMMANDS)  # it applies them itself


def test_an_automatic_agent_plans_its_follow_up_in_its_conversation(client, topic, mx, monkeypatch, capsys):
    runner, service, store = _sessions()
    monkeypatch.setenv("MAXXING_CRONTAB_FILE", str(mx["tmp"] / "crontab"))
    s = service.create_session(topic, title="Updates", model="ollama/qwen3:8b")
    monkeypatch.setenv("MAXXING_SESSION", s["id"])
    rc = cli.main(["cron", "add", "--name", "New releases", "--schedule", "0 9 * * *",
                   "--prompt", "Check for new releases of the apps I updated"])
    assert rc == 0, capsys.readouterr().err
    from maxxing import crons
    job = [j for j in crons.list_jobs() if j["name"] == "New releases"][0]
    assert job["reuse_session"] and job["notify"] == "always" and job["topic_path"] == topic
    assert cli.main(["cron", "add", "--name", "x", "--schedule", "0 9 * * *", "--prompt", "y",
                     "--session", "nope"]) == 2
    assert kokpit_memory.auto_note({"auto_agent": True}).startswith("You are an automatic agent")
    assert kokpit_memory.auto_note({}) == ""


def test_kno_is_told_who_writes():
    assert kokpit_memory.who_note({"memory_provider": "files"}, "m", "s" * 16, "t", "work") == ""
    note = kokpit_memory.who_note({"memory_provider": "kno"}, "ollama/gpt-oss:120b", "abcdef0123456789",
                                  "Update my apps", "work, temporary sandbox")
    assert "ollama/gpt-oss:120b" in note and "'Update my apps' (abcdef01)" in note and "temporary sandbox" in note


def test_models_on_disk_are_listed_too(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for f in ("ComfyUI/models/checkpoints/flux1-dev.safetensors", "ComfyUI/models/loras/style.safetensors",
              "ComfyUI/models/diffusion_models/wan2.1_t2v.safetensors", "ComfyUI/models/vae/notes.txt",
              ".cache/huggingface/hub/models--microsoft--TRELLIS-image-large/blobs/a",
              ".cache/huggingface/hub/models--coqui--XTTS-v2/blobs/b",
              ".local/share/piper-voices/fr_FR-siwis-medium.onnx", "whisper.cpp/models/ggml-large-v3.bin"):
        p = tmp_path / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"0" * 10)
    found = {m["id"]: m["kind"] for m in lm.disk_models()}
    assert found == {"comfyui/checkpoints/flux1-dev.safetensors": "image", "comfyui/loras/style.safetensors": "image",
                     "comfyui/diffusion_models/wan2.1_t2v.safetensors": "video", "hf/microsoft/TRELLIS-image-large": "3d",
                     "hf/coqui/XTTS-v2": "tts", "piper/fr_FR-siwis-medium": "tts", "whisper/ggml-large-v3": "transcript"}
    assert all(m["server"] == lm.DISK and m["size"] == 10 for m in lm.disk_models())


def test_a_chat_with_tools_is_a_sandbox_that_leaves_nothing(client, mx, monkeypatch):
    runner, service, store = _sessions()
    from maxxing import trash
    monkeypatch.setenv("MAXXING_SANDBOX_CHECK", "0")
    monkeypatch.setattr(runner.Runner, "start_turn", lambda *a, **k: None, raising=False)
    assert client.post("/api/kokpit/talk-tools", json={"text": " "}).status_code == 422
    sid = client.post("/api/kokpit/talk-tools", json={"text": "Unzip this"}).json()["sid"]
    meta = store.read(sid)
    box = Path(meta["temp_box"])
    assert meta["chat_tools"] and meta["permission_mode"] == "sandbox" and box.is_dir()
    assert sid not in [s["id"] for s in client.get("/api/sessions").json()]       # not in the Work list
    r = client.get(f"/api/kokpit/talk-tools/{sid}").json()
    assert set(r) == {"state", "answer", "error", "files"} and r["files"] == []
    (box / "out").mkdir()
    (box / "out" / "exposé.docx").write_bytes(b"DOC")
    (box / "secret").symlink_to("/etc/passwd")
    (box / "up").symlink_to("/etc")
    from maxxing.api import kokpit                                            # listed once the turn has ended
    assert kokpit._box_files(box) == [{"path": "out/exposé.docx", "size": 3}]
    got = client.get(f"/api/kokpit/talk-tools/{sid}/files/out/exposé.docx")
    assert got.content == b"DOC" and got.headers["content-disposition"].startswith("attachment;")
    for bad in ("secret", "up/passwd", "out", "none", "%2e%2e/%2e%2e/x", "%2fetc%2fpasswd"):          # never outside its folder
        assert client.get(f"/api/kokpit/talk-tools/{sid}/files/{bad}").status_code == 404, bad
    work = client.post("/api/sessions", json={"path": ""}).json()["id"]         # a Work conversation is not one
    assert client.get(f"/api/kokpit/talk-tools/{work}").status_code == 404
    before = len(trash.list_items(purge=False))
    assert client.delete(f"/api/kokpit/talk-tools/{sid}").json() == {"ok": True}
    assert not box.exists() and store.read(sid) is None
    assert len(trash.list_items(purge=False)) == before                       # not even in the trash


def test_allow_everything_of_an_agent_reaches_its_turns_but_not_outside_text(client, topic):
    from maxxing import agents
    assert client.put("/api/settings", json={"agents_page": True}).status_code == 200
    a = client.post("/api/agents", json={"topic_path": topic, "name": "updates"}).json()
    assert a["full_access"] is False and agents.run_settings(a["path"])["full_access"] is False
    p = a["path"].split("/")
    url = f"/api/agents/{p[1]}/{p[3]}/{p[5]}"
    assert client.patch(url, json={"full_access": True}).json()["full_access"] is True
    assert client.patch(url, json={"sandbox": True, "approvals": True}).status_code == 200
    run = agents.run_settings(a["path"])
    assert run["full_access"] is True and run["sandbox"] is False and run["approvals"] is False
    assert agents.run_settings(a["path"], outside=True)["full_access"] is False      # a webhook never gets it
    assert "full_access" in agents.SECURITY_FIELDS                                   # the agent cannot give it itself


def test_a_member_works_with_tools_only_in_a_sandbox_of_their_own(client, mx, monkeypatch):
    from test_kokpit_access import _add, _device
    runner, service, store = _sessions()
    monkeypatch.setenv("MAXXING_SANDBOX_CHECK", "0")
    sam = _device(client, _add(client)["id"])
    assert sam.post("/kokpit/api/tools", json={"text": "hi"}).status_code == 403        # not allowed by default
    ann_id = _add(client, "Ann", features=["chat", "tools"])["id"]
    ann = _device(client, ann_id)
    sid = ann.post("/kokpit/api/tools", json={"text": "Unzip this"}).json()["sid"]
    meta = store.read(sid)
    assert meta["chat_member"] == ann_id and meta["chat_tools"] and meta["permission_mode"] == "sandbox"
    bob = _device(client, _add(client, "Bob", features=["tools"])["id"])
    assert bob.get(f"/kokpit/api/tools/{sid}/files/x").status_code == 404
    assert bob.get(f"/kokpit/api/tools/{sid}").status_code == 404                      # another member's
    assert client.get(f"/api/kokpit/talk-tools/{sid}").status_code == 404             # not the owner's either
    assert set(ann.get(f"/kokpit/api/tools/{sid}").json()) == {"state", "answer", "error", "files"}
    assert ann.delete(f"/kokpit/api/tools/{sid}").json() == {"ok": True} and store.read(sid) is None
    assert client.post("/api/kokpit/talk", json={"mode": "tools"}).status_code == 422   # never a kept chat



def test_a_sandbox_keeps_its_walls_in_another_project_and_never_goes_to_a_computer(client, topic, mx):
    runner, service, store = _sessions()
    s = client.post("/api/sessions", json={"path": "", "temp_box": True}).json()
    moved = client.patch(f"/api/sessions/{s['id']}", json={"path": topic}).json()
    meta = store.read(s["id"])
    assert moved["path"] == topic and moved["temp_box"] and meta["permission_mode"] == "sandbox"
    assert runner.effective_mode(meta, config.load_config()) == "sandbox"
    assert client.patch(f"/api/sessions/{s['id']}", json={"on": "pc"}).status_code == 409
    assert client.post("/api/sessions", json={"path": topic, "temp_box": True, "on": "pc"}).status_code == 400


def test_the_files_of_a_sandbox_are_downloaded_then_go_with_time(client, topic, mx):
    import time
    from maxxing import feed
    runner, service, store = _sessions()
    sid = client.post("/api/sessions", json={"path": topic, "title": "Budget", "temp_box": True}).json()["id"]
    box = Path(store.read(sid)["temp_box"])
    (box / "sheet.csv").write_text("a,b")
    (box / "out").symlink_to("/etc")
    r = client.get(f"/api/kokpit/box/{sid}").json()
    assert r["files"] == [{"path": "sheet.csv", "size": 3}] and r["expires"] > time.time() + 13 * 86400
    assert client.get(f"/api/kokpit/box/{sid}/files/sheet.csv").content == b"a,b"
    assert client.get(f"/api/kokpit/box/{sid}/files/out/passwd").status_code == 404
    plain = client.post("/api/sessions", json={"path": topic}).json()["id"]
    assert client.get(f"/api/kokpit/box/{plain}").status_code == 404                  # not a sandbox
    assert service.expire_boxes(time.time() + 13 * 86400) == 0 and box.is_dir()       # told first
    assert any("Budget" in e["title"] for e in feed.list_events(source="sandbox")["events"])
    client.patch(f"/api/sessions/{sid}", json={"favorite": True})
    assert service.expire_boxes(time.time() + 99 * 86400) == 0                       # a favorite is kept
    client.patch(f"/api/sessions/{sid}", json={"favorite": False})
    late = time.time() + 99 * 86400
    assert service.expire_boxes(late) == 0 and box.is_dir()                          # never without telling first
    assert service.expire_boxes(late + 86400) == 0 and box.is_dir()                  # and two days to answer
    assert service.expire_boxes(late + 2 * 86400) == 1 and not box.exists()
    assert store.read(sid) is not None                                               # the conversation stays
    assert runner.Runner._cwd(config.load_config(), store.read(sid)) == str(box)     # and goes on, in an empty folder
    assert client.put("/api/settings", json={"box_keep_days": 0}).json()["box_keep_days"] == 0
    assert client.get(f"/api/kokpit/box/{sid}").json()["expires"] is None
    assert client.put("/api/settings", json={"box_keep_days": -1}).status_code == 400


def test_a_conversation_leaves_its_sandbox_with_its_files(client, topic, mx):
    runner, service, store = _sessions()
    sid = client.post("/api/sessions", json={"path": topic, "title": "My site", "temp_box": True}).json()["id"]
    box = Path(store.read(sid)["temp_box"])
    (box / "src").mkdir()
    (box / "src" / "index.html").write_text("hi")
    (box / "trap").symlink_to("/etc/passwd")
    with store.edit(sid) as m:
        m["state"] = "running"
    assert client.post(f"/api/kokpit/box/{sid}/leave", json={}).status_code == 409   # a turn works in it
    with store.edit(sid) as m:
        m["state"] = "idle"
    r = client.post(f"/api/kokpit/box/{sid}/leave", json={}).json()
    folder = Path(r["folder"])
    assert folder.parent == mx["ws"] / topic and (folder / "src" / "index.html").read_text() == "hi"
    assert not (folder / "trap").is_symlink() and not (folder / "trap").exists()     # no link out of the walls
    meta = store.read(sid)
    assert "temp_box" not in meta and "permission_mode" not in meta and not box.exists()
    assert r["session"]["temp_box"] is None
    assert client.post(f"/api/kokpit/box/{sid}/leave", json={}).status_code == 409   # already out


def test_using_a_sandbox_again_after_the_warning_starts_the_delay_again(client, topic, mx):
    import time
    runner, service, store = _sessions()
    sid = service.create_session(topic, title="x", temp_box=True)["id"]
    box = Path(store.read(sid)["temp_box"])
    (box / "f").write_text("x")
    old = time.time() - 40 * 86400                    # a sandbox of the version before, long unused
    store.update(sid, updated=old, created=old)
    assert service.box_expires(store.read(sid)) > time.time() + 86400
    assert service.expire_boxes() == 0 and store.read(sid)["box_warned_at"]
    store.update(sid, updated=time.time() + 60)
    assert service.expire_boxes(time.time() + 3 * 86400) == 0 and box.is_dir()


def test_archiving_keeps_the_files_of_a_sandbox(client, topic, mx):
    runner, service, store = _sessions()
    sid = service.create_session(topic, title="x", temp_box=True)["id"]
    box = Path(store.read(sid)["temp_box"])
    (box / "f").write_text("x")
    service.update_session(sid, archived=True)
    assert service.sweep_boxes() == 0
    service.update_session(sid, archived=False)
    assert (box / "f").read_text() == "x"


def test_a_file_can_be_sent_once_the_sandbox_has_expired(client, topic, mx, tmp_path):
    runner, service, store = _sessions()
    meta = store.read(service.create_session(topic, title="x", temp_box=True)["id"])
    service.drop_box(meta)
    (tmp_path / "a.txt").write_text("x")
    assert Path(service._into_box(meta, [str(tmp_path / "a.txt")])[0]).read_text() == "x"


def test_leaving_a_sandbox_can_be_tried_again_after_a_failed_copy(client, topic, mx, monkeypatch):
    runner, service, store = _sessions()
    sid = service.create_session(topic, title="site", temp_box=True)["id"]
    box = Path(store.read(sid)["temp_box"])
    (box / "f").write_text("x")
    real = service.shutil.copytree
    def half(src, dst, **kw):
        real(src, dst, **kw)
        raise OSError("disk full")
    monkeypatch.setattr(service.shutil, "copytree", half)
    with pytest.raises(service.SessionError):
        service.leave_box(sid)
    assert (box / "f").exists() and not list((mx["ws"] / topic).glob("sandbox-*"))
    monkeypatch.setattr(service.shutil, "copytree", real)
    taken = mx["ws"] / topic / f"sandbox-site-{sid[:6]}"
    taken.mkdir()
    folder = Path(service.leave_box(sid)["folder"])
    assert folder != taken and (folder / "f").read_text() == "x"


def test_a_continuation_keeps_the_walls_and_the_files_of_a_sandbox(client, topic, mx, monkeypatch):
    runner, service, store = _sessions()
    sid = service.create_session(topic, title="x", temp_box=True)["id"]
    box = Path(store.read(sid)["temp_box"])
    (box / "f").write_text("x")
    monkeypatch.setattr(service, "_idle_with_history", lambda sid: service.public(store.read(sid)))
    monkeypatch.setattr(service, "_enqueue", lambda *a, **k: False)
    new = store.read(service.handoff(sid)["id"])
    assert new["temp_box"] != str(box) and runner.effective_mode(new, config.load_config()) == "sandbox"
    r = runner.Runner.__new__(runner.Runner)
    r.sid = sid
    (box / "g").write_text("old")
    (Path(new["temp_box"]) / "g").write_text("already there")
    r._carry_box(new["id"])
    assert (Path(new["temp_box"]) / "f").read_text() == "x" and (box / "f").exists()
    assert (Path(new["temp_box"]) / "g").read_text() == "already there"
    store.update(sid, chat_tools=True)
    with pytest.raises(service.SessionError):
        service.handoff(sid)


def test_an_archived_conversation_waits_for_its_sandbox_before_the_trash(client, topic, mx):
    import time
    runner, service, store = _sessions()
    sid = service.create_session(topic, title="x", temp_box=True)["id"]
    box = Path(store.read(sid)["temp_box"])
    (box / "f").write_text("x")
    service.update_session(sid, archived=True)
    late = time.time() + 400 * 86400
    assert service.purge_archived(90, late) == [] and box.is_dir()
    service.drop_box(store.read(sid))
    assert service.purge_archived(90, late) == [sid]


def test_a_side_question_stays_in_the_sandbox_of_its_conversation(client, topic, mx, monkeypatch):
    runner, service, store = _sessions()
    from maxxing.sessions import aside
    m = store.read(service.create_session("", title="x", temp_box=True)["id"])
    seen = []
    monkeypatch.setattr(agent_guard, "available", lambda: {"ok": True})
    monkeypatch.setattr(aside.engines, "driver", lambda e: SimpleNamespace(fork_ask=lambda *a, **k: seen.append(k["policy"]) or {
        "text": "ok", "ok": True, "cost": 0, "duration_ms": 1}))
    aside._run(m, "c", m["temp_box"], config.load_config(), "?")
    assert seen[0].write == [m["temp_box"]] and set(agent_guard.temp_policy(m["temp_box"]).hidden) <= set(seen[0].hidden)
