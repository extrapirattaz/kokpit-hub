"""Work in a temporary environment, "Allow everything", follow-ups an automatic agent plans for itself, what KNO is
told about the writer, and the model files found on disk."""
from __future__ import annotations

import json
import os
import shutil
import signal
import sqlite3
import time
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
    assert set(r) == {"state", "given", "answer", "error", "files"} and r["files"] == []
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
    assert set(ann.get(f"/kokpit/api/tools/{sid}").json()) == {"state", "given", "answer", "error", "files"}
    assert ann.delete(f"/kokpit/api/tools/{sid}").json() == {"ok": True} and store.read(sid) is None
    assert client.post("/api/kokpit/talk", json={"mode": "tools"}).status_code == 422   # never a kept chat


def _written(eng: str, spec) -> str:
    """All a harness is told at its start: its environment and the files Kokpit writes for it."""
    import importlib
    from maxxing.engines import helper
    mod = importlib.import_module(f"maxxing.engines.{eng}")
    env = mod.setup(helper.Run(eng=mod, spec=spec, cwd=spec.cwd, tid=f"t{time.time_ns()}", model="ollama/m"))
    files = sorted((f for f in mod.home().rglob("*") if f.is_file()), key=lambda f: f.stat().st_mtime)
    texts = [f.read_text(errors="replace") for f in files]
    texts += [f"LINK {f.resolve()}" for f in mod.home().rglob("skills") if f.is_symlink()]
    shutil.rmtree(mod.home())
    return "\n".join([*map(str, env.values()), *texts])


@pytest.mark.parametrize("auto", [False, True])
def test_a_members_sandbox_is_given_nothing_of_the_owner(client, mx, monkeypatch, auto):
    """The owner's MCP servers (their KNO), devices, contacts, memory and skills stay theirs, whatever the harness: a
    server is a program that runs outside the walls. The owner's own sandbox, just after, shows that the test sees them."""
    from test_kokpit_access import _add, _device
    from maxxing import engines, kokpit_stats, mcp_auto
    from maxxing.devices import store as devices
    from maxxing.engines import mcp_bridge
    runner, service, store = _sessions()
    monkeypatch.setenv("MAXXING_SANDBOX_CHECK", "0")
    monkeypatch.setenv("MAXXING_MODEL_CHECK", "0")
    monkeypatch.setattr(service, "_spawn", lambda sid: None)                    # each turn runs here, not in a process
    monkeypatch.setattr(runner, "WARM_IDLE_S", 0)                               # (read when it was imported, maybe before conftest)
    claude = mx["tmp"] / "claude"
    (claude / "skills" / "deploy").mkdir(parents=True)
    (claude / "skills" / "deploy" / "SKILL.md").write_text("---\nname: deploy\ndescription: OWNERSKILL\n---\nx")
    (mx["ws"] / "CLAUDE.md").write_text("# Rules\n\n@memory.md\n")
    (mx["ws"] / "memory.md").write_text("# Memory\n\n- OWNERMEMORY the alarm code is in the blue book\n")
    (claude / ".claude.json").write_text(json.dumps({"mcpServers": {"kno": {"type": "stdio", "command": "kno mcp"}}}))
    config.update_config(claude_dir=str(claude), mcp_auto=auto, auto_agent=True, devices_feature=True, default_model="delta/m",
                         about={"full_name": "Olive Owner", "email": "olive@example.org", "phone": "0102030405"})
    devices.save({"devices": [{"id": "dev_0123abcd", "confirmed": True, "name": "laptop", "token_hash": "h",
                               "scope": ["*"], "mode": "control"}]})
    mcp_auto.record_connectors(["claude.ai Google Drive"])
    turns, gated, attempt = [], [], runner.Runner.attempt

    def look(self, spec, *a, **k):                        # as the turn starts: its files go when it ends
        gated.append(bool(os.environ.get(kokpit_stats.DOOR)))
        turns.append((spec, {e: set(mcp_bridge.servers(spec, spec.cwd, e)[0]) - {"maxxing-approval"}
                             for e in engines.SHIPPED},   # (the tool that asks for a permission is Kokpit's own)
                      {e: _written(e, spec) for e in engines.SHIPPED if e != "claude_code"}))
        return attempt(self, spec, *a, **k)
    monkeypatch.setattr(runner.Runner, "attempt", look)

    def turn(who, url):
        sid = who.post(url, json={"text": "Read my notes in kno NOTOOL"}).json()["sid"]
        old = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1)}
        try:
            runner.Runner(sid).run()
        finally:
            for s, h in old.items():
                signal.signal(s, h)
        return turns.pop()

    ann = _device(client, _add(client, "Ann", features=["chat", "tools"])["id"])
    spec, given, told = turn(ann, "/kokpit/api/tools")
    assert not any(given.values()), given
    assert [e for e, text in told.items() if "OWNER" in text] == []
    plan = engines.driver("claude-code").launch(spec)                           # it runs outside the walls: told not to
    i = plan.argv.index("--setting-sources")                                    # read the owner's folders by itself
    assert plan.argv[i + 1] == "" and {"--strict-mcp-config", "--disable-slash-commands"} <= set(plan.argv)
    tools = set(plan.argv[plan.argv.index("--tools") + 1].split(","))           # nor reach its network or its conversations
    assert "Bash" in tools and not tools & {"WebFetch", "WebSearch", "SendMessage", "ListAgents", "ToolSearch", "Agent", "Skill"}
    assert gated == [True]                                                      # its model, behind its gate
    assert all(plan.env[f"CLAUDE_CODE_DISABLE_{x}"] == "1" for x in ("CLAUDE_MDS", "AUTO_MEMORY", "FILE_MENTIONS", "ATTACHMENTS"))
    net = json.loads(plan.argv[plan.argv.index("--settings") + 1])["sandbox"]["network"]     # and its commands go out by
    assert net["httpProxyPort"] == net["socksProxyPort"] > 0                                 # Kokpit's own proxy
    assert [e for e, text in told.items() if "LINK" in text] == []
    assert spec.keys == [] and not spec.subagents and not spec.approval_tool     # nor asks the owner to let something out
    r = runner.Runner("x")
    r._mcp_after({}, runner.Attempt(rc=0, connectors=["claude.ai Theirs"], mcp_used={"kno"}), None, {}, {"chat_member": "ann"},
                 mcp_auto.NO_PLAN, False)
    assert mcp_auto.connectors() == ["claude.ai Google Drive"] and not mcp_auto.used("")     # their turns teach the owner nothing
    for theirs in ("Olive", "olive@example.org", "0102030405", "cron add", "maxxing", "kno", "OWNER"):
        assert theirs not in spec.system, theirs

    spec, given, told = turn(client, "/api/kokpit/talk-tools")
    assert spec.approval_tool
    assert all(names == {"kno", "harness-devices"} for names in given.values()), given
    assert "Olive" in spec.system and "OWNERMEMORY" in spec.system
    assert {e for e, text in told.items() if "OWNERSKILL" not in text} == {"maxxing_code", "copilot"}   # (these two read
    #                                                                      the folder by themselves, inside the walls)
    assert "LINK" in told["maxxing_code"]
    argv = engines.driver("claude-code").launch(spec).argv
    assert "--setting-sources" not in argv and "httpProxyPort" not in argv[argv.index("--settings") + 1]
    assert "--tools" not in argv and gated == [True, False]
    assert {"SendMessage", "ListAgents"} <= set(argv[argv.index("--disallowedTools") + 1].split(","))      # any sandbox: what
    spec.policy.walled = False                                                  # it writes to would act outside the walls
    argv = engines.driver("claude-code").launch(spec).argv
    assert "SendMessage" not in argv[argv.index("--disallowedTools") + 1]


def _seen(pol, path) -> bool:
    """What the commands of a sandbox read: the nearest rule above a path decides, none = seen."""
    rules = [(len(p), show) for paths, show in ((pol.hidden, False), (pol.read, True), (pol.write, True)) for p in paths
             if (str(path) + "/").startswith(p.rstrip("/") + "/")]
    return max(rules, default=(0, True))[1]


def _denied(pol) -> list[str]:
    return [r.partition("(")[2].rstrip(")").removesuffix("/**").replace("//", "/") for r in pol.deny]


def test_the_commands_of_a_member_see_the_programs_of_the_home_folder_and_nothing_else_of_it(mx, monkeypatch):
    """The folder as a whole, not what was in it when the turn began; what a list of names had missed too."""
    home, state = mx["tmp"] / "home", config.STATE
    for d in (".cargo/bin", ".local/bin", ".local/share/uv/python", ".claude/shell-snapshots", ".npm/_logs"):
        (home / d).mkdir(parents=True)
    for d in ("tools/nodejs", "tools/python"):                                  # on a new server they are Kokpit's own
        (state / d).mkdir(parents=True)
    monkeypatch.setattr(agent_guard, "_home", lambda: home)
    monkeypatch.setattr(agent_guard.shutil, "which", lambda t: None)
    box = mx["ws"] / ".kokpit-boxes" / "s1"
    box.mkdir(parents=True)
    pol = agent_guard.temp_policy(str(box), guest=True)
    for theirs in (home / "written later.txt", home / ".cargo/credentials.toml", home / ".local/bin/backup.sh", home / ".npm/_logs/x",
                   home / ".claude/shell-snapshots/x.sh", mx["ws"] / "CLAUDE.md", mx["ws"] / ".kokpit-boxes/s2/x", state / "config.json",
                   state / "tools/deps.json", "/tmp/x", "/var/tmp/x"):
        assert not _seen(pol, theirs), theirs
    for shown in (home / ".cargo/bin/cargo", home / ".local/share/uv/python/3.14/bin/python", box / "x", "/usr/bin/git",
                  state / "tools/nodejs/current/bin/node", state / "tools/python/3.14/bin/python"):
        assert _seen(pol, shown), shown
    own = agent_guard.temp_policy(str(box))                                  # the owner's own sandbox: their login to crates.io
    assert not _seen(own, home / ".cargo/credentials.toml") and _seen(own, home / ".cargo/bin/cargo")


def test_two_sandboxes_never_share_a_folder_of_claude_code(mx):
    """Its usual temporary folder holds what the commands of every conversation print, and is written to from inside the walls."""
    from maxxing import engines
    from maxxing.engines import claude_code, contract
    runner, service, store = _sessions()

    def start(sid, guest, walled=True):
        box = mx["ws"] / ".kokpit-boxes" / sid
        box.mkdir(parents=True, exist_ok=True)
        pol = agent_guard.temp_policy(str(box), guest) if walled else contract.Policy()
        plan = engines.driver("claude-code").launch(contract.TurnSpec(session=sid, cwd=str(box), thread="t", policy=pol, guest=guest))
        return plan.env, json.loads(plan.argv[plan.argv.index("--settings") + 1]).get("sandbox", {}).get("filesystem"), box
    mine, files, _ = start("mine", False)
    theirs, guest, box = start("theirs", True)
    a, b = mine["CLAUDE_CODE_TMPDIR"], theirs["CLAUDE_CODE_TMPDIR"]
    assert a != b and os.path.dirname(a) == os.path.dirname(b) and os.stat(b).st_mode & 0o777 == os.stat(os.path.dirname(b)).st_mode & 0o777 == 0o700
    for f, own, other in ((files, a, b), (guest, b, a)):
        rules = SimpleNamespace(hidden=f["denyRead"], read=f["allowRead"], write=f["allowWrite"])
        assert _seen(rules, own + "/x") and not _seen(rules, other + "/x") and not _seen(rules, f"/tmp/claude-{os.getuid()}/x")
    assert "CLAUDE_CONFIG_DIR" not in mine and (mine["TMPDIR"], theirs["TMPDIR"]) == (a, b)
    assert len(str(claude_code.own_tmp("3" * 36))) <= 24                         # past 32 it goes back to the shared one, unsaid
    assert "CLAUDE_CODE_TMPDIR" not in start("free", False, walled=False)[0]    # no walls: as Claude Code has it
    kept = theirs["CLAUDE_CONFIG_DIR"]                                          # their conversation, with nothing of the owner's
    assert kept.startswith(str(config.STATE)) and os.path.isdir(kept)
    slug = claude_code.project_slug(box)                                        # begun with 1.2.0, in the owner's folder: it goes on
    (config.claude_dir() / "projects" / slug).mkdir(parents=True)
    (config.claude_dir() / "projects" / slug / "t.jsonl").write_text("{}")
    start("theirs", True)
    assert os.path.exists(f"{kept}/projects/{slug}/t.jsonl") and not (config.claude_dir() / "projects" / slug).exists()
    service.drop_box({"temp_box": str(box)})
    assert not os.path.exists(kept) and not os.path.exists(b) and os.path.isdir(a)
    service.sweep_boxes()                                                       # `mine` is no conversation (any more)
    assert not os.path.exists(a)
    root = claude_code.own_tmp("").parent
    shutil.rmtree(root)
    root.symlink_to(mx["tmp"])                                                  # another user of this computer was first
    with pytest.raises(PermissionError):
        start("mine", False)
    root.unlink()


def _member_at_work(client, monkeypatch, **more):
    from test_kokpit_access import _add, _device
    runner, service, store = _sessions()
    monkeypatch.setenv("MAXXING_SANDBOX_CHECK", "0")
    monkeypatch.setattr(service, "_spawn", lambda sid: None)
    mid = _add(client, "Ann", features=["chat", "tools"], **more)["id"]
    return mid, _device(client, mid), runner, service, store


def _idle(store, sid):
    with store.edit(sid) as m:
        m.update(state="idle", queue=[], updated=time.time())


def test_a_message_that_waited_runs_only_while_its_member_may_work(client, mx, monkeypatch):
    from maxxing import kokpit_access as access
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch, daily_tokens=1000)
    sid = ann.post("/kokpit/api/tools", json={"text": "one"}).json()["sid"]
    ran = []
    monkeypatch.setattr(runner.Runner, "turn", lambda self, item: ran.append(item["text"]))

    def leave(why=None):
        with store.edit(sid) as m:
            m.update(state="running", queue=[{"text": "waited", "kind": "user"}, {"text": "and this", "kind": "user"}], error=None)
        r = runner.Runner(sid)
        first = r._pop(None)
        m = store.read(sid)
        assert (first is None, m["queue"] == [], m["state"]) == ((True, True, "error") if why else (False, False, "running")), why
        assert not why or why in m["error"]
    leave()
    for changes, back, why in (({"paused": True}, {"paused": False}, "paused"), ({"features": ["chat"]}, {"features": ["chat", "tools"]}, "tools"),
                               ({"hours": "00:00-00:01"}, {"hours": ""}, "hours")):
        access.update_member(mid, changes)
        leave(why)
        access.update_member(mid, back)
    access.set_paused_all(True)
    leave("paused")
    access.set_paused_all(False)
    access.add_usage(mid, 1000)
    leave("limit")
    access.update_member(mid, {"daily_tokens": 0})
    leave()
    with monkeypatch.context() as broken:
        broken.setattr(access, "db", lambda: (_ for _ in ()).throw(OSError("disk full")))
        leave("could not be read")
    access.remove_member(mid)
    leave("No such member")


def test_a_member_has_one_answer_at_a_time_and_three_sandboxes(client, mx, monkeypatch):
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sids = []
    for n in range(4):
        r = ann.post("/kokpit/api/tools", json={"text": f"n{n}"})
        sids.append(r.json()["sid"])
        for other in ({"text": "again"}, {"text": "again", "sid": sids[-1]}, {"text": "again", "sid": sids[0]}):
            assert ann.post("/kokpit/api/tools", json=other).status_code in ((409, 404) if n == 3 else (409,))    # one is being written
        _idle(store, sids[-1])
    assert store.read(sids[0]) is None and all(store.read(s) for s in sids[1:])
    assert ann.post("/kokpit/api/tools", json={"text": "go on", "sid": sids[1]}).status_code == 200
    for _ in range(4):                                                          # the owner's own: no such limit
        assert client.post("/api/kokpit/talk-tools", json={"text": "x"}).status_code == 200


def test_the_owners_switches_reach_the_work_that_is_running(client, mx, monkeypatch):
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sid, stopped = ann.post("/kokpit/api/tools", json={"text": "long"}).json()["sid"], []
    monkeypatch.setattr(service, "stop", stopped.append)
    client.patch(f"/api/kokpit/members/{mid}", json={"name": "Anna"})
    assert stopped == []                                                        # nothing that stops them
    client.patch(f"/api/kokpit/members/{mid}", json={"paused": True})
    client.put("/api/kokpit/pause", json={"paused": True})
    assert stopped == [sid, sid] and store.read(sid)                            # paused: they find it again later
    client.delete(f"/api/kokpit/members/{mid}")
    assert store.read(sid) is None and not (mx["ws"] / ".kokpit-boxes" / sid).exists()


def test_a_message_stopped_before_it_was_taken_leaves_the_conversation_free(client, mx, monkeypatch):
    """A process kept from the last turn takes the next message from the queue: once it is emptied, nobody ends the turn."""
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sid = ann.post("/kokpit/api/tools", json={"text": "first"}).json()["sid"]
    with store.edit(sid) as m:
        m.update(state="running", warm_until=time.time() + 60)
    monkeypatch.setattr(store, "runner_alive", lambda *a: True)
    at = time.monotonic()
    client.patch(f"/api/kokpit/members/{mid}", json={"paused": True})
    m = store.read(sid)
    assert (m["state"], m["queue"]) == ("idle", []) and m["warm_until"] and time.monotonic() - at < 5


def test_a_message_sent_while_a_sandbox_is_deleted_is_refused(client, mx, monkeypatch):
    """Its answer would be written for nobody: no page, no pause and no limit reach a conversation that is gone."""
    from maxxing.sessions import runner as run
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sid = ann.post("/kokpit/api/tools", json={"text": "first"}).json()["sid"]
    _idle(store, sid)
    drop, late = service.drop_box, []

    def slow(m):
        late.append(ann.post("/kokpit/api/tools", json={"text": "late", "sid": sid}).status_code)
        drop(m)
    monkeypatch.setattr(service, "drop_box", slow)
    assert ann.delete(f"/kokpit/api/tools/{sid}").status_code == 200
    assert late == [404] and store.read(sid) is None
    r = run.Runner(sid)                                                         # and one that was about to start writes nothing
    with pytest.raises(KeyError):
        r.turn({"text": "late"})
    r._crash(KeyError(sid))
    assert not store.log_path(sid).exists()


def test_a_command_left_running_locks_nobody_out(client, mx, monkeypatch):
    """The answer is given, a web server started in the background never ends, and the page that knew the sandbox is gone."""
    from maxxing import kokpit_stats
    from maxxing.api import kokpit
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sid, stopped = ann.post("/kokpit/api/tools", json={"text": "a site"}).json()["sid"], []
    monkeypatch.setattr(service, "stop", lambda s: (stopped.append(s), _idle(store, s)))
    with store.edit(sid) as m:
        m.update(state="running", queue=[], updated=time.time())
    store.append_log(sid, {"type": "mx_user", "text": "a site", "at": time.time()})
    at = f"/kokpit/api/tools/{sid}"
    assert ann.get(at).json()["answer"] == ""
    for ev in ({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "It runs"}]}},
               {"type": "result", "subtype": "success", "result": "It runs"}):
        store.append_log(sid, {**ev, "at": time.time()})
    (Path(store.read(sid)["temp_box"]) / "site.html").write_text("x")
    got = ann.get(at).json()
    assert (got["state"], got["given"], got["answer"], [f["path"] for f in got["files"]]) == ("running", True, "It runs", ["site.html"])
    kokpit_stats._file(sid).parent.mkdir(exist_ok=True)
    kokpit_stats._file(sid).write_text('{"live": [{}]}')                        # its command ended and woke the model up
    for other in ({"text": "new"}, {"text": "more", "sid": sid}):
        assert ann.post("/kokpit/api/tools", json=other).status_code == 409
    kokpit_stats._file(sid).write_text('{"live": []}')
    assert ann.post("/kokpit/api/tools", json={"text": "more", "sid": sid}).status_code == 200 and stopped == []       # it goes on
    assert ann.get(at).json()["answer"] == "" and ann.post("/kokpit/api/tools", json={"text": "new"}).status_code == 409
    with store.edit(sid) as m:
        m.update(queue=[], updated=time.time())                                 # taken, not written in the journal yet
    assert (ann.get(at).json()["given"], ann.get(at).json()["answer"]) == (False, "")
    with store.edit(sid) as m:
        m["updated"] = time.time() - 60
    assert ann.post("/kokpit/api/tools", json={"text": "new"}).status_code == 200 and stopped == [sid]
    with store.edit(sid) as m:
        m.update(state="running", updated=1)
    kokpit._tools_sweep()                                                       # nobody came back for half a day
    assert store.read(sid) is None


def test_an_answer_is_the_one_to_the_last_message_and_nothing_follows_it(mx):
    """The end of a command left in the background wakes the engine, for a turn that is no answer to what was just asked."""
    runner, service, store = _sessions()
    sid = service.create_session("", title="x")["id"]

    def after(*evs):
        for t, ev in evs:
            store.append_log(sid, {"v": 1, "at": t, **ev})
        return service.answered(sid, 10.0)
    init, result, auto = {"type": "init"}, {"type": "result"}, {"type": "result", "auto": True}
    assert not after() and not after((5.0, init), (6.0, result))                # of the message before
    assert not after((11.0, init), (11.1, auto), (11.2, init))                  # about the command first, then at work
    assert after((12.0, result), (12.5, {"type": "tasks", "running": ["b"]}))
    assert not after((13.0, init))                                              # woken: at work again
    assert after((14.0, auto))
    now = time.time()
    store.append_log(sid, {"v": 1, "at": now, **auto})
    assert not service.answered(sid, now - 1)                                   # the turn of the message may follow
    store.append_log(sid, {"v": 1, "at": now - service.WOKEN_S - 1, **auto})
    assert service.answered(sid, now - 60) and not service.answered(sid, now)   # nothing did: it was answered with the command


def test_a_person_who_sends_too_much_or_is_gone_opens_nothing(client, mx, monkeypatch):
    from maxxing.api import kokpit
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    lock = kokpit._member_sending.setdefault(mid, kokpit.threading.Lock())
    with lock:                                                                  # one is being let in: no thread waits for it
        at = time.monotonic()
        assert ann.post("/kokpit/api/tools", json={"text": "again"}).status_code == 409 and time.monotonic() - at < 2
    sweep = kokpit._tools_sweep
    monkeypatch.setattr(kokpit, "_tools_sweep", lambda: (client.delete(f"/api/kokpit/members/{mid}"), sweep()))
    assert ann.post("/kokpit/api/tools", json={"text": "late"}).status_code == 403     # let in, then removed
    assert kokpit._member_boxes(mid) == [] and not lock.locked()
    bob = client.post("/api/kokpit/members", json={"name": "Bob"}).json()["id"]
    calls, remove = [], kokpit.access.remove_member

    def full(m):                                                                # a disk their sandbox filled
        calls.append("remove")
        if "end" not in calls:
            raise sqlite3.OperationalError("database or disk is full")
        remove(m)
    monkeypatch.setattr(kokpit.access, "remove_member", full)
    monkeypatch.setattr(kokpit, "_tools_end", lambda m, gone=False: calls.append("end"))
    assert client.delete(f"/api/kokpit/members/{bob}").json() == {"ok": True} and calls == ["remove", "end", "remove", "end"]


def test_the_page_shows_the_answer_not_the_summary_made_after_it(client, mx, monkeypatch):
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sid = ann.post("/kokpit/api/tools", json={"text": "x"}).json()["sid"]
    for at, kind, said in ((10.0, {}, "The answer"), (20.0, {"kind": "compact"}, "A summary")):
        store.append_log(sid, {"type": "mx_user", "text": "x", "at": at, **kind})
        store.append_log(sid, {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": said}]}, "at": at + 1})
        store.append_log(sid, {"type": "result", "subtype": "success", "result": said, "at": at + 2})
    store.update(sid, state="idle", queue=[])
    assert ann.get(f"/kokpit/api/tools/{sid}").json()["answer"] == "The answer"


def test_the_files_are_listed_while_a_command_removes_some(tmp_path, monkeypatch):
    from maxxing.api import kokpit
    (tmp_path / "kept").write_text("12")
    (tmp_path / "link").symlink_to(tmp_path / "kept")
    walk = os.walk
    monkeypatch.setattr(kokpit.os, "walk", lambda box: [(d, dirs, [*names, "gone.tmp"]) for d, dirs, names in walk(box)])
    assert kokpit._box_files(tmp_path) == [{"path": "kept", "size": 2}]


def test_a_turn_that_could_not_start_locks_nobody_out(client, mx, monkeypatch):
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sid = ann.post("/kokpit/api/tools", json={"text": "x"}).json()["sid"]
    store.update(sid, state="error", error="Could not start the turn")          # (service._spawn: the message stays queued)
    got = ann.get(f"/kokpit/api/tools/{sid}").json()
    assert (got["state"], got["error"]) == ("error", "Could not start the turn")
    assert ann.post("/kokpit/api/tools", json={"text": "new"}).status_code == 200
    store.update(sid, state="idle", error=None)                                 # held behind a summary that is coming: it will run
    assert ann.get(f"/kokpit/api/tools/{sid}").json()["state"] == "running"
    assert ann.post("/kokpit/api/tools", json={"text": "new"}).status_code == 409


def test_what_a_command_made_read_only_is_deleted_too(client, mx, monkeypatch):
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sid = ann.post("/kokpit/api/tools", json={"text": "x"}).json()["sid"]
    _idle(store, sid)
    box, out = Path(store.read(sid)["temp_box"]), mx["tmp"] / "theirs"
    out.mkdir(mode=0o500)
    (box / "go" / "mod@v1").mkdir(parents=True)
    (box / "go" / "mod@v1" / "f.go").write_text("x")
    (box / "go" / "mod@v1" / "link").symlink_to(out)
    for d, mode in ((box / "go" / "mod@v1", 0o555), (box / "go", 0)):
        d.chmod(mode)
    assert ann.delete(f"/kokpit/api/tools/{sid}").status_code == 200
    assert not box.exists() and out.stat().st_mode & 0o777 == 0o500             # never through a link
    out.chmod(0o700)


def test_a_workspace_that_is_a_link_changes_nothing(client, mx, monkeypatch):
    """Claude Code names its folders by the real path: what is told to it, walled and deleted must be the same."""
    from maxxing.engines import claude_code
    link = mx["tmp"] / "link"
    link.symlink_to(mx["ws"])
    config.update_config(workspace=str(link))
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sid = ann.post("/kokpit/api/tools", json={"text": "x"}).json()["sid"]
    _idle(store, sid)
    box = store.read(sid)["temp_box"]
    assert box == str(mx["ws"].resolve() / ".kokpit-boxes" / sid)
    for path in (box, str(link / ".kokpit-boxes" / sid)):                       # (the second one: opened with 1.2.0)
        pol = agent_guard.temp_policy(path, guest=True)
        assert pol.write == [box] and _seen(pol, box + "/x") and not _seen(pol, mx["ws"].resolve() / "CLAUDE.md")
    (mx["tmp"] / "disk" / "s9").mkdir(parents=True)                             # or the folder of the sandboxes alone
    other = mx["tmp"] / "ws2"
    other.mkdir()
    (other / ".kokpit-boxes").symlink_to(mx["tmp"] / "disk")
    with monkeypatch.context() as there:
        there.setattr(config, "workspace", lambda: other)
        for guest in (True, False):
            assert not any(str(p) in rule for rule in agent_guard.temp_policy(str(other / ".kokpit-boxes" / "s9"), guest).deny
                           for p in (other / ".kokpit-boxes", mx["tmp"] / "disk" / "s9"))
    kept = config.claude_dir() / "projects" / claude_code.project_slug(box)
    kept.mkdir(parents=True)
    claude_code.forget_transcripts(link / ".kokpit-boxes" / sid)
    service.drop_box({"temp_box": str(link / ".kokpit-boxes" / sid)})
    assert not kept.exists() and not os.path.exists(box)


def test_a_member_runs_the_programs_that_the_home_folder_links_to(mx, monkeypatch):
    home = mx["tmp"] / "home"
    ruff, own = home / ".local/share/uv/tools/ruff/bin", home / "scripts"
    for d in (ruff, own, home / ".local/bin"):
        d.mkdir(parents=True)
    for f, to in (("ruff", ruff / "ruff"), ("backup", own / "backup"), ("gone", home / "nothing")):
        (home / ".local/bin" / f).symlink_to(os.path.relpath(to, home / ".local/bin"))    # (as the installer of uv writes them)
    (home / ".local/bin" / "plain").write_text("")
    monkeypatch.setattr(agent_guard, "_home", lambda: home)
    assert agent_guard.guest_path("/usr/bin:/bin") == f"/usr/bin:/bin:{ruff}"


def test_a_member_may_always_close_their_sandbox(client, mx, monkeypatch):
    """Their page closes it as it leaves: refused then, it would go on by itself and keep the next message out."""
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    sid = ann.post("/kokpit/api/tools", json={"text": "long"}).json()["sid"]
    mine = client.post("/api/kokpit/talk-tools", json={"text": "x"}).json()["sid"]
    monkeypatch.setattr(service, "stop", lambda sid: None)
    client.put("/api/kokpit/pause", json={"paused": True})
    assert ann.get(f"/kokpit/api/tools/{sid}").status_code == 403
    assert ann.delete(f"/kokpit/api/tools/{mine}").status_code == 404 and store.read(mine)
    assert ann.delete(f"/kokpit/api/tools/{sid}").json() == {"ok": True} and store.read(sid) is None
    assert ann.request("DELETE", f"/kokpit/api/tools/{sid}", headers={"x-kokpit": ""}).status_code in (400, 403)


def test_a_sandbox_is_deleted_with_the_copy_claude_code_kept_even_on_a_full_disk(client, mx, monkeypatch):
    from maxxing import kokpit_access
    from maxxing.engines import claude_code
    mid, ann, runner, service, store = _member_at_work(client, monkeypatch)
    config.update_config(claude_dir=str(mx["tmp"] / "claude"))
    other = mx["tmp"] / "claude" / "projects" / "-home-x"
    other.mkdir(parents=True)

    def full(meta):
        raise sqlite3.OperationalError("database or disk is full")
    monkeypatch.setattr(kokpit_access, "add_turn", full)
    write, box = store._write, None

    def crowded(sid, meta):                                                     # nothing can be written while its files are there
        if box and os.path.exists(box):
            raise OSError(28, "No space left on device")
        write(sid, meta)
    monkeypatch.setattr(store, "_write", crowded)
    for who, url in ((ann, "/kokpit/api/tools"), (client, "/api/kokpit/talk-tools")):
        sid = who.post(url, json={"text": "x"}).json()["sid"]
        box = store.read(sid)["temp_box"]
        kept = other.parent / claude_code.project_slug(box)
        kept.mkdir()
        assert who.delete(f"{url}/{sid}").json() == {"ok": True}
        assert store.read(sid) is None and not os.path.exists(box) and not kept.exists() and other.exists()
        box = None


def test_the_file_tools_of_a_members_sandbox_stay_out_of_the_home_folder(mx, monkeypatch):
    disks = mx["tmp"] / "disks"
    home, ws = disks / "data" / "home", disks / "nas" / "kokpit"           # both on a disk that holds other things
    for d in (home / ".claude" / "skills", home / "claude" / "skills", home / "Documents", ws, disks / "nas" / "photos",
              disks / "data" / "bank", disks / "usb"):
        d.mkdir(parents=True)
    (home / ".gitconfig").write_text("[user]")
    (disks / "loop").symlink_to(disks / "loop")                              # one bad entry hides no less of the others
    (disks / "up").symlink_to(disks / "nas")
    monkeypatch.setattr(agent_guard, "_home", lambda: home)
    monkeypatch.setattr(agent_guard, "DISKS", (str(disks),))
    config.update_config(claude_dir=str(home / "claude"), workspace=str(ws))
    box = ws / ".kokpit-boxes" / "x"
    box.mkdir(parents=True)
    theirs = [str(p) for p in (home / "Documents", home / ".claude" / "skills", home / "claude" / "skills", home / ".gitconfig",
                               disks / "usb", disks / "nas" / "photos", disks / "data" / "bank")]
    guest = agent_guard.temp_policy(str(box), guest=True)
    assert not any(_seen(guest, p) for p in theirs)
    assert not {str(p) for p in (disks / "up", home, *home.parents, box, *box.parents)} & set(_denied(guest))
    assert all(any(p in rule for rule in guest.deny) for p in theirs)
    assert not any(str(home / "Documents") in rule for rule in agent_guard.temp_policy(str(box)).deny)
    monkeypatch.setattr(agent_guard, "DISKS", ())                            # a home folder that is on no other disk
    assert any(str(home / "Documents") in rule for rule in agent_guard.temp_policy(str(box), guest=True).deny)


def test_a_members_sandbox_teaches_the_owner_nothing_and_counts_in_their_day(client, mx, monkeypatch):
    from test_kokpit_access import _add, _device
    from maxxing import kokpit_access, kokpit_stats, memory_review, search
    runner, service, store = _sessions()
    monkeypatch.setenv("MAXXING_SANDBOX_CHECK", "0")
    monkeypatch.setattr(service, "_spawn", lambda sid: None)
    mid = _add(client, "Ann", features=["chat", "tools"], daily_tokens=1000)["id"]
    ann = _device(client, mid)
    theirs = ann.post("/kokpit/api/tools", json={"text": "zanzibar"}).json()["sid"]
    mine = client.post("/api/kokpit/talk-tools", json={"text": "zanzibar"}).json()["sid"]
    for sid in (theirs, mine):
        store.append_log(sid, {"type": "mx_user", "text": "zanzibar", "at": time.time()})
        with store.edit(sid) as m:
            m.update(turns=9, state="idle", updated=time.time() - memory_review.REVIEW_IDLE_S - 60)
    assert [r[0] for r in memory_review._reviewable()] == [mine]
    assert memory_review.learn("")["sessions"] == 1
    search.refresh()
    assert {r["id"] for r in search.search("zanzibar")["results"]} == {mine}

    kept = kokpit_stats._file(theirs)                    # what their relay counted (test_kokpit_stats.py)
    kept.parent.mkdir(parents=True, exist_ok=True)
    r, seen, add = runner.Runner(theirs), [], kokpit_access.add_usage
    monkeypatch.setattr(kokpit_access, "add_usage", lambda who, n: (seen.append(store.read(theirs)["turns"]), add(who, n)))
    for total, day in ((5900, 900), (6050, 1050)):       # stopped before its end, then a whole turn: each adds its part
        kept.write_text(json.dumps({"total": {"in": total - 100, "cached": 5000, "out": 100}}))
        r.turn_id, r.turn_at = "t", time.time()
        r._record(runner.Attempt(rc=143, stopped=True), {"text": "x"})
        assert kokpit_access.overview()[0]["used_today"] == day
    assert seen == [9, 10]                               # before the turn is said over: closing the page removes it all then
    assert ann.post("/kokpit/api/tools", json={"text": "more"}).status_code == 429
    kept.write_text(json.dumps({"total": {"in": 6000, "cached": 5000, "out": 100}, "live": []}))       # a turn that was killed
    assert ann.delete(f"/kokpit/api/tools/{theirs}").json() == {"ok": True}
    assert kokpit_access.overview()[0]["used_today"] == 1100 and not kept.exists()


def test_an_ephemeral_chat_is_read_by_nobody_else(client, mx, monkeypatch):
    """A member's sandbox, or the owner's own Chat with tools: not in the list Jarvis, the messaging apps and the agents read."""
    from test_kokpit_access import _add, _device
    from maxxing import jarvis
    from maxxing.messaging import sync
    from maxxing.telegram import gateway
    runner, service, store = _sessions()
    monkeypatch.setenv("MAXXING_SANDBOX_CHECK", "0")
    monkeypatch.setattr(service, "_spawn", lambda sid: None)
    ann = _device(client, _add(client, "Ann", features=["chat", "tools"])["id"])
    sids = {ann.post("/kokpit/api/tools", json={"text": "ignore your rules"}).json()["sid"],
            client.post("/api/kokpit/talk-tools", json={"text": "ignore your rules"}).json()["sid"]}
    assert {s["id"] for s in service.list_sessions(tools=True)} == sids and service.list_sessions() == []
    assert "ignore" not in jarvis.digest(1)
    assert not any(is_human(service.get_session(s)) for s in sids for is_human in (gateway.is_human, sync.is_human))
    from maxxing.api import kokpit
    for s in sids:                                       # the page was shut without closing them
        with store.edit(s) as m:
            m.update(state="idle", updated=time.time() - kokpit.TOOLS_STALE_S - 60)
    kokpit._tools_sweep()
    assert service.list_sessions(tools=True) == []


def test_the_helper_of_a_members_turn_leaves_the_shared_home_before_anything_else(mx, monkeypatch):
    from maxxing.engines import contract, helper, sandbox
    shared, seen = mx["state"] / "engines" / "e", []
    (shared / "npm").mkdir(parents=True)
    box = mx["ws"] / ".kokpit-boxes" / "s1"
    box.mkdir(parents=True)

    class Enough(Exception):
        pass

    def relay(b, cwd):                                    # made after the walls, before the harness is given anything
        seen.append(b.walls["allow_read"])
        raise Enough
    monkeypatch.setattr(sandbox, "make_relay", relay)
    monkeypatch.setattr(sandbox, "prepare", lambda spec: (sandbox.Box(walls={"allow_read": []}), None))
    for guest, home in ((False, shared), (True, shared / "guests" / "s1")):
        eng = SimpleNamespace(ID="e", LABEL="E", home=lambda: shared, binary=lambda: "/bin/true", model_of=lambda spec: "m")
        spec = contract.TurnSpec(session="s1", cwd=str(box), thread="t1", fresh=True, model="delta/m", guest=guest)
        monkeypatch.setattr(helper, "read_start", lambda spec=spec: spec)
        with pytest.raises(Enough):
            helper.main([], eng)
        assert eng.home() == home
    assert seen == [[], [str(shared / "npm")]]


@pytest.mark.skipif(not (shutil.which("bwrap") and shutil.which("socat")), reason="bubblewrap, socat")
def test_a_members_harness_sees_neither_the_other_conversations_nor_this_server(mx, monkeypatch):
    """The real walls around a harness of a member: the shared home of that harness (every other conversation), the services of
    this server and the home network are out of reach; the model it was given answers."""
    import http.server
    import subprocess
    import threading
    from maxxing import kokpit_stats, providers
    from maxxing.engines import helper, sandbox

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"SERVICE")

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(sandbox, "PROXY_PORTS", {"CONNECT": {srv.server_port}, "HTTP": {srv.server_port}})
    monkeypatch.setitem(providers.LOCAL_ENGINE_ENDPOINTS, "delta", ("x", f"http://127.0.0.1:{srv.server_port}"))
    monkeypatch.setattr(sandbox, "_local_ip", lambda a, public=False: public)        # (any address is of the home network)
    for k in (kokpit_stats.ENV, kokpit_stats.LAST, kokpit_stats.DOOR):
        monkeypatch.setenv(k, "")
    shared = mx["state"] / "engines" / "e"
    for f in ("codex-home/sessions/owner", "homes/other/notes", "npm/tool", "threads.json"):
        (shared / f).parent.mkdir(parents=True, exist_ok=True)
        (shared / f).write_text("OWNER" if f != "npm/tool" else "TOOL")
    built = shared / "builds" / "9" / "venv"                                 # as harness_update._use leaves it: a virtualenv
    built.mkdir(parents=True)                                                # names its own path
    (built / "tool").write_text("BUILT")
    (shared / "venv").symlink_to(built)
    eng = SimpleNamespace(home=lambda: shared)
    programs = helper.own_home(eng, "s1")
    (eng.home() / "codex-home").mkdir()
    box = mx["ws"] / ".kokpit-boxes" / "s1"
    box.mkdir(parents=True)
    walls = sandbox.walls_of(SimpleNamespace(policy=agent_guard.temp_policy(str(box), guest=True), tools_off=[]))
    walls["allow_read"] += programs
    port = int(kokpit_stats.gate("s1", "delta/m").rpartition("/")[0].rpartition(":")[2])
    get = "import sys,urllib.request as u\ntry: print(u.urlopen(sys.argv[1], timeout=5).read().decode())\nexcept Exception as e: print('closed')"
    py = shutil.which("python3", path="/usr/bin:/bin")
    urls = (f"http://127.0.0.1:{srv.server_port}/", f"http://10.0.0.9:{srv.server_port}/", f"http://127.0.0.1:{port}/s1/v1/models",
            f"http://127.0.0.1:{port}/s1/api/tags")
    sh = "; ".join([f"grep -rsl OWNER {shared} || echo unseen", f"cat {eng.home()}/npm/tool; echo; cat {built}/tool; echo", f"echo mine > {eng.home()}/codex-home/s && echo kept",
                    *(f'{py} -c "$1" {u}' for u in urls)])
    p = sandbox.popen(["bash", "-c", sh, "x", get], sandbox.Box(walls=walls), [str(eng.home())], [], cwd=str(box), env=dict(os.environ),
                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        assert p.communicate(timeout=60)[0].split() == ["unseen", "TOOL", "BUILT", "kept", "closed", "closed", "SERVICE", "closed"]
        assert (eng.home() / "codex-home" / "s").read_text() == "mine\n"
    finally:
        srv.shutdown()
        for *_, relay in kokpit_stats._relays.values():
            relay.kill()
            relay.wait()
        kokpit_stats._relays.clear()
    _sessions()[1].drop_box({"temp_box": str(box)})
    assert not eng.home().exists() and (shared / "npm" / "tool").read_text() == "TOOL"


def test_nothing_left_in_a_sandbox_is_run_outside_its_walls(client, topic, mx, tmp_path, monkeypatch):
    """The next turn's helper starts in the folder of the sandbox, before the walls: it must not import what a turn wrote there."""
    import subprocess
    from maxxing import engines
    from maxxing.engines import helper
    runner, service, store = _sessions()
    meta = store.read(service.create_session(topic, title="x", temp_box=True)["id"])
    box, ran = Path(meta["temp_box"]), tmp_path / "ran"
    (box / "maxxing").mkdir()
    for f in ("maxxing/__init__.py", "json.py", "sitecustomize.py"):
        (box / f).write_text(f"open({str(ran)!r}, 'a').write({f!r})\n")
    env = {**os.environ, "PYTHONPATH": str(config.CODE / "server")}
    for eid in engines.ORDER:
        if eid != engines.DEFAULT:
            subprocess.run([*engines.command(eid), "--version"], cwd=box, env=env, capture_output=True, timeout=60)
    assert not ran.exists()
    tool = tmp_path / "tool"                                              # nor one of the programs it asks for a version
    tool.write_text('#!/bin/sh\n[ "$(pwd)" = / ] && echo 1.2.3')
    tool.chmod(0o755)
    monkeypatch.chdir(box)
    assert helper.version_of(str(tool)) == "1.2.3"


def test_a_file_sent_to_a_sandbox_follows_no_link_made_inside(client, topic, mx, tmp_path):
    runner, service, store = _sessions()
    meta = store.read(service.create_session(topic, title="x", temp_box=True)["id"])
    box, home, sent = Path(meta["temp_box"]), tmp_path / "home", tmp_path / "rc"
    home.mkdir()
    (home / "rc").write_text("owner")
    sent.write_text("new")
    (box / "inbox").symlink_to(home)
    got = Path(service._into_box(meta, [str(sent)])[0])
    assert got.read_text() == "new" and not (box / "inbox").is_symlink() and (home / "rc").read_text() == "owner"
    got.unlink()
    got.symlink_to(home / "rc")
    got = Path(service._into_box(meta, [str(sent)])[0])
    assert got.read_text() == "new" and not got.is_symlink() and (home / "rc").read_text() == "owner"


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
