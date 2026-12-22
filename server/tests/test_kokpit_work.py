"""Work in a temporary environment, "Allow everything", follow-ups an automatic agent plans for itself, what KNO is
told about the writer, and the model files found on disk."""
from __future__ import annotations

from pathlib import Path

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
    service.update_session(s["id"], archived=True)
    assert not box.exists()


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

