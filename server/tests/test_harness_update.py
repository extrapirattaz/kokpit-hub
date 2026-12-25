"""New versions of the harnesses (harness_update.py), judged by a whole turn (harness_check.py): never a real download."""
import stat
import sys
import time
from pathlib import Path

import pytest

from maxxing import config, feed, harness_check, harness_update as hu
from maxxing.sessions import store


@pytest.fixture
def pi(mx, monkeypatch):
    """Pi 1.0.0 in use; the publisher gives `latest`; a version in `broken` fails its turn."""
    home = config.STATE / "engines" / "pi"
    (home / "npm").mkdir(parents=True)
    (home / "npm" / "v").write_text("1.0.0")
    st = {"latest": "1.1.0", "broken": set(), "asked": [], "turns": []}

    def beside(eid, version):
        st["asked"].append(version)
        d = hu.builds(eid) / version / "engines" / eid
        (d / "npm").mkdir(parents=True)
        (d / "npm" / "v").write_text(version)
        return d

    def works(eid, programs=None):
        v = ((programs or home) / "npm" / "v").read_text()
        st["turns"].append(v)
        return "no end of turn" if v in st["broken"] else ""
    monkeypatch.setattr(hu, "installed_version", lambda e: (home / "npm" / "v").read_text() if e == "pi" else None)
    monkeypatch.setattr(hu, "latest_version", lambda e: st["latest"])
    monkeypatch.setattr(hu, "install_beside", beside)
    monkeypatch.setattr(hu, "works", works)
    st["version"] = lambda: hu.installed_version("pi")
    return st


def test_a_version_that_works_takes_the_place_of_the_old_one(pi):
    assert hu.update("pi", "1.1.0") == "" and pi["version"]() == "1.1.0"
    assert hu.wanted("pi", "1.0.5") == "1.1.0" and hu.wanted("pi", "2.0.0") == "2.0.0"
    assert hu.update("pi", "1.2.0") == "" and pi["version"]() == "1.2.0"
    assert [d.name for d in hu.builds("pi").iterdir()] == ["1.2.0"]             # nothing left behind


def test_a_version_that_does_not_work_never_touches_the_one_in_use(pi):
    pi["broken"].add("1.1.0")
    assert hu.update("pi", "1.1.0") == "no end of turn"
    assert pi["version"]() == "1.0.0" and not (hu.builds("pi") / "1.1.0").exists()
    p = hu.public("pi", "1.0.0", "1.0.0")
    assert p["refused"]["version"] == "1.1.0" and p["available"] is None and p["install"] is False


def test_an_installation_that_fails_changes_nothing(pi, monkeypatch):
    def no(eid, version):
        raise hu.UpdateError("npm: no space left")
    monkeypatch.setattr(hu, "install_beside", no)
    assert hu.update("pi", "1.1.0") == "npm: no space left" and pi["version"]() == "1.0.0"
    with pytest.raises(hu.UpdateError):
        hu.update("pi", "1.1.0/../x")
    with pytest.raises(hu.UpdateError):
        hu.update("claude-code", "2.0.0")


def test_the_version_in_use_is_never_built_again_over_itself(pi, monkeypatch):
    now = hu.installed_version("pi")
    monkeypatch.setattr(hu, "install_beside", lambda *a: pytest.fail("built over the one in use"))
    assert hu.update("pi", now) == "" and hu.update("pi", "0.0.1") == "" and hu.installed_version("pi") == now


def test_vibe_is_installed_again_over_the_link_of_an_update(mx, monkeypatch):
    from maxxing.engines import vibe
    monkeypatch.setattr(vibe, "_build", lambda venv, v: (venv.mkdir(), (venv / v).touch(), (True, ""))[-1])
    built = vibe.home() / "builds" / "3" / "venv"
    built.mkdir(parents=True)
    (vibe.home() / "venv").symlink_to(built)
    for v in ("1", "2"):
        assert vibe.install(v)[0] and [f.name for f in (vibe.home() / "venv").iterdir()] == [v]
    assert built.is_dir() and not (vibe.home() / "venv.old").exists()


def test_a_harness_at_work_is_not_replaced(pi):
    m = store.new_meta("p/t", "x")
    m.update(state="running", spawned_at=time.time(), engine_choice="pi")
    store.create(m)
    with pytest.raises(hu.UpdateError, match="using it"):
        hu.update("pi", "1.1.0")
    assert pi["version"]() == "1.0.0"


def test_the_pass_waits_some_days_then_updates_once(pi):
    now = time.time()
    assert hu.tick(now) == {"pi": "checked"} and pi["turns"] == ["1.0.0"]
    assert hu.tick(now + 60) == {} and pi["asked"] == []                         # just out: not yet
    later = now + hu.MIN_AGE_S + 60
    assert hu.tick(later) == {"pi": "updated"} and pi["version"]() == "1.1.0"
    assert hu.tick(later + 60) == {}
    pi["latest"] = "1.2.0"
    pi["broken"].add("1.2.0")
    hu.tick(later + hu.CHECK_EVERY_S + 60)
    end = later + hu.CHECK_EVERY_S + hu.MIN_AGE_S + 120
    assert hu.tick(end) == {"pi": "refused"} and hu.tick(end + 60) == {} and pi["version"]() == "1.1.0"
    assert any("1.2.0 was not installed" in e["title"] for e in feed.list_events("system")["events"])


def test_turned_off_nothing_is_installed(pi):
    config.update_config(harness_auto_update=False)
    hu.tick(1000.0)
    assert hu.tick(1000.0 + 30 * 86400) == {} and pi["asked"] == []


def test_a_version_changed_by_someone_else_is_checked_and_said(pi):
    now = time.time()
    hu.tick(now)
    (config.STATE / "engines" / "pi" / "npm" / "v").write_text("9.0.0")
    pi["broken"].add("9.0.0")
    assert hu.tick(now + 60) == {"pi": "broken"} and hu.tick(now + 120) == {}
    assert hu.public("pi", "9.0.0", "1.0.0")["install"] is True                  # Kokpit's own version is offered back
    assert any("9.0.0 does not work" in e["title"] for e in feed.list_events("system")["events"])


@pytest.mark.parametrize("a,b,want", [("1.10.0", "1.9.9", True), ("1.0.0", "1.0.0", False), ("1.0.0", "1.0.0-rc.4", True),
                                      ("0.3.0-rc.10", "0.3.0-rc.4", True), ("2.0.0-beta", "1.0.0", False), (None, "1.0.0", False)])
def test_which_version_is_newer(a, b, want):
    assert hu.newer(a, b) is want


# ---- the turn that judges ----------------------------------------------------------------------------------------
def _claude(folder: Path, body: str) -> Path:
    f = folder / "claude"
    f.write_text(f"#!{sys.executable}\nimport json, os, subprocess, sys, urllib.request\n{body}")
    f.chmod(f.stat().st_mode | stat.S_IXUSR)
    return f


TURN = '''
sys.stdin.readline()
def ask(messages):
    r = urllib.request.Request(os.environ["ANTHROPIC_BASE_URL"] + "/v1/messages", json.dumps({"model": "m", "messages": messages,
        "tools": [{"name": "Monitor", "input_schema": {"properties": {"command": {"type": "string"}}}},
                  {"name": "Bash", "input_schema": {"properties": {"command": {"type": "string"}}, "required": ["command"]}}]}).encode())
    return json.load(urllib.request.urlopen(r))["content"][0]
say = lambda d: print(json.dumps(d), flush=True)
say({"type": "system", "subtype": "init", "model": "m", "cwd": os.getcwd(), "session_id": "s"})
c = ask([{"role": "user", "content": "go"}])
assert c["name"] == "Bash"
say({"type": "assistant", "message": {"id": "a", "role": "assistant", "content": [c]}})
out = subprocess.run(c["input"]["command"], shell=True, capture_output=True, text=True).stdout
say({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": c["id"], "content": RESULT}]}})
t = ask([{"role": "user", "content": out}])
say({"type": "assistant", "message": {"id": "b", "role": "assistant", "content": [t]}})
say({"type": "result", "subtype": "success", "is_error": False, "result": t["text"], "usage": {}, "session_id": "s"})
'''


def _run(monkeypatch, tmp_path, body) -> tuple[bool, str]:
    monkeypatch.setenv("MAXXING_CLAUDE_BIN", str(_claude(tmp_path, body)))
    return harness_check.run("claude-code")


def test_a_harness_that_does_its_turn_passes(mx, monkeypatch, tmp_path):
    before = sorted(p.name for p in config.STATE.iterdir())
    assert _run(monkeypatch, tmp_path, TURN.replace("RESULT", "out")) == (True, "")
    assert sorted(p.name for p in config.STATE.iterdir()) == before              # the user's state is not used


@pytest.mark.parametrize("body,why", [
    (TURN.replace("RESULT", "'renamed'"), "did not run"), ("print('hello')", "no end of turn"),
    ("sys.stderr.write('unknown option --verbose'); sys.exit(2)", "unknown option --verbose"),
    ("sys.stdin.readline(); print(json.dumps({'type': 'result', 'subtype': 'error', 'is_error': True, 'result': 'boom', "
     "'usage': {}, 'session_id': 's'}))", "boom")])
def test_what_a_new_version_may_break_is_said(mx, monkeypatch, tmp_path, body, why):
    ok, said = _run(monkeypatch, tmp_path, body)
    assert not ok and why in said


def test_the_shell_tool_is_found_whatever_its_name():
    tools = [{"type": "function", "function": {"name": "monitor", "parameters": {"properties": {"command": {"type": "string"}}}}},
             {"type": "function", "name": "exec_command", "parameters": {"properties": {"cmd": {"type": "array"}, "n": {"type": "number"},
                                                                                       "how": {"enum": ["a"]}}, "required": ["cmd", "n", "how"]}}]
    name, args = harness_check.call_for(tools)
    assert name == "exec_command" and args == {"cmd": ["sh", "-c", harness_check.COMMAND], "n": 10000, "how": "a"}
    assert harness_check.call_for([{"name": "read", "input_schema": {"properties": {"path": {}}}}]) is None


def test_the_routes(client, pi, monkeypatch):
    e = {x["id"]: x for x in client.get("/api/engines").json()["engines"]}["pi"]
    assert e["update"]["tested"] is None and e["update"]["auto"] is True
    assert client.post("/api/engines/pi/check").status_code == 200 and hu.tested("pi") == "1.0.0"
    assert client.post("/api/engines/pi/update").status_code == 200 and pi["version"]() == "1.1.0"
    pi["latest"] = "1.2.0"
    pi["broken"].add("1.2.0")
    r = client.post("/api/engines/pi/update")
    assert r.status_code == 502 and "not_compatible" in r.text
    assert client.post("/api/engines/claude-code/update").status_code == 400
    assert client.put("/api/engines", json={"auto_update": False}).status_code == 200
    assert config.load_config()["harness_auto_update"] is False


def test_a_harness_written_for_node_is_seen_on_a_server_without_it(mx, monkeypatch, tmp_path):
    from maxxing.engines import helper
    node = config.STATE / "tools" / "nodejs" / "current" / "bin" / "node"
    node.parent.mkdir(parents=True)
    node.write_text("#!/bin/sh\necho 1.11.0\n")
    node.chmod(0o755)
    f = tmp_path / "pi"
    f.write_text("#!/usr/bin/env node\n")
    f.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))                      # the server's own: no node, not even `env`'s folder
    monkeypatch.setattr("shutil.which", lambda name, path=None: None)
    assert helper.version_of(str(f)) == "1.11.0"


def test_closing_the_page_does_not_let_a_second_installation_start(mx, monkeypatch):
    """The browser goes away in the middle of a download: the download goes on, and a new click waits for it."""
    import asyncio
    import threading

    from fastapi import HTTPException

    from maxxing.api import engines as api
    go_on, runs = threading.Event(), []

    def install(eid):
        runs.append(eid)
        go_on.wait(10)
        return True, "1.0"
    monkeypatch.setattr(api.engines, "install", install)
    monkeypatch.setattr(api.harness_update, "check", lambda e: None)

    async def scene():
        first = asyncio.create_task(api.install("vibe"))
        while not runs:
            await asyncio.sleep(0.01)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        with pytest.raises(HTTPException) as e:
            await api.install("vibe")
        assert e.value.status_code == 409 and runs == ["vibe"]
        go_on.set()
        while "vibe" in api._installing:
            await asyncio.sleep(0.01)
    asyncio.run(scene())
