"""A harness on a computer of the owner (pc_run.py, devices/runs.py): what goes there, and the turn's process here,
against a stand-in for the computer (link/run.go does it for real: link/run_test.go)."""
import base64
import http.server
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from maxxing import kokpit_projects, pc_run
from maxxing.devices import render, runs, store
from maxxing.engines import contract as C
from maxxing.engines import helper

PC = {"device": "dev_1", "name": "Desk", "dir": "D:/Work/Site", "argv": ["C:/node.exe", "C:/cli.js"]}


class Computer:
    """The other end of run.sock: reads the frames of the server, answers as the test says."""

    def __init__(self, path: Path) -> None:
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.bind(str(path))
        self.s.listen(1)

    def accept(self, error: str = "") -> dict:
        self.s.settimeout(10)
        self.c, _ = self.s.accept()
        self.c.settimeout(10)
        self.r = self.c.makefile("rb")
        head = json.loads(self.r.readline())
        self.c.sendall(json.dumps({"error": error}).encode() + b"\n")
        return head

    def send(self, kind: int, data: bytes = b"") -> None:
        self.c.sendall(struct.pack(">BI", kind, len(data)) + data)

    def read(self) -> tuple[int, bytes]:
        kind, n = struct.unpack(">BI", self.r.read(5))
        return kind, self.r.read(n)


@pytest.fixture
def trip(mx, tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "sock", lambda: tmp_path / "run.sock")
    cwd = tmp_path / "site"
    cwd.mkdir()
    return pc_run.Trip(PC, "fake-1", str(cwd))


def start(argv):
    return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def test_a_turn_runs_there_with_the_model_and_the_mcp_servers_of_this_server(trip, tmp_path):
    class Model(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Qwen")

        def log_message(self, *a):
            pass
    model = http.server.HTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    url = trip.url(f"http://127.0.0.1:{model.server_port}/v1")
    assert url == "http://127.0.0.1:{{kokpit:port:0}}/v1"
    mcp = trip.command([sys.executable, "-c", "import os,sys; print(os.environ['WHO'], sys.stdin.readline())"], {"WHO": "kno"})
    assert mcp == [pc_run.LINK, "connect", "{{kokpit:port:1}}"]
    note = tmp_path / "note é.txt"
    note.write_text("hello")
    secret = tmp_path / "id_key"                                # named in a pasted text, attached by nobody
    secret.write_text("private")
    trip.pc = {**PC, "log": str(tmp_path / "log.jsonl")}
    (tmp_path / "log.jsonl").write_text(json.dumps({"type": "mx_user", "text": f"- {secret}", "attachments": [str(note)]}) + "\n")
    trip.add("conf.json", json.dumps({"url": url, "in": str(tmp_path / "site")}))
    argv = trip.write(["node", pc_run.PROGRAM, "--dir", str(tmp_path / "site" / "a")], {"KEY": "k"})
    there = Computer(tmp_path / "run.sock")
    p = start(argv)
    assert there.accept() == {"token": render.local_token(), "device": "dev_1"}
    assert not Path(argv[-1]).exists()                          # its orders are not left on the disk
    kind, data = there.read()
    spec = json.loads(data)
    assert kind == 0 and spec["argv"] == ["C:/node.exe", "C:/cli.js", "--dir", "{{kokpit:cwd}}/a"]
    assert spec["env"] == {"NO_PROXY": "127.0.0.1,localhost", "KEY": "k"} and spec["ports"] == 2
    assert json.loads(base64.b64decode(spec["files"]["conf.json"]))["in"] == "{{kokpit:cwd}}"

    line = json.dumps({"text": f"Attached files:\n- {note}\n- {secret}"}) + "\n"
    p.stdin.write(line.encode())
    p.stdin.flush()
    kind, data = there.read()
    (rel, content), = json.loads(data).items()
    assert kind == 7 and base64.b64decode(content) == b"hello"
    kind, data = there.read()
    assert kind == 1 and json.loads(data)["text"] == f"Attached files:\n- {pc_run.HOME}/{rel}\n- {secret}"

    there.send(10, struct.pack(">IH", 1, 0))                    # the harness there calls the model
    there.send(11, struct.pack(">I", 1) + b"GET / HTTP/1.0\r\n\r\n")
    there.send(10, struct.pack(">IH", 2, 1))                    # and an MCP server
    there.send(11, struct.pack(">I", 2) + b"tools/list\n")
    got = {1: b"", 2: b""}
    ended = set()
    while ended != {1, 2}:
        kind, data = there.read()
        n = struct.unpack(">I", data[:4])[0]
        if kind == 11:
            got[n] += data[4:]
        elif kind == 12:
            ended.add(n)
    assert got[1].endswith(b"Qwen") and got[2].strip() == b"kno tools/list"

    p.send_signal(signal.SIGTERM)                               # Stop: Ctrl+C there, its end is waited for
    assert there.read()[0] == 3
    there.send(1, b"out\n")
    there.send(2, b"err\n")
    there.send(3, b'{"code": 7}')
    out, err = p.communicate(timeout=10)
    assert (p.returncode, out, err) == (7, b"out\n", b"err\n")


def test_why_it_could_not_run_is_said(trip, tmp_path):
    there = Computer(tmp_path / "run.sock")
    p = start(trip.write([pc_run.PROGRAM], {}))
    there.accept("this computer is not connected (open Kokpit Hub on it)")
    _, err = p.communicate(timeout=10)
    assert p.returncode == 1 and b"Desk: this computer is not connected" in err

    p = start(trip.write([pc_run.PROGRAM], {}))
    there.accept()
    there.c.shutdown(socket.SHUT_RDWR)                          # the computer goes to sleep
    _, err = p.communicate(timeout=10)
    assert p.returncode == 1 and b"connection with this computer was lost" in err


def test_the_skills_go_once(trip, tmp_path, monkeypatch):
    d = tmp_path / "skills" / "pdf"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: pdf\ndescription: x\n---\n")
    from maxxing.engines import skills
    monkeypatch.setattr(skills, "folders", lambda cwd: [tmp_path / "skills"])
    trip.with_skills(str(tmp_path))
    assert trip.text(f"In {tmp_path}/skills:") == "In {{kokpit:skills}}:"
    there = Computer(tmp_path / "run.sock")
    p = start(trip.write([pc_run.PROGRAM], {}))
    there.accept()
    wanted = json.loads(there.read()[1])["skills"]
    there.send(4, b'["pdf"]')
    kind, data = there.read()
    sent = json.loads(data)
    assert kind == 5 and sent["digest"] == wanted["pdf"] and list(sent["files"]) == ["SKILL.md"]
    assert there.read()[0] == 6
    there.send(3, b'{"code": 0}')
    assert p.wait(10) == 0


@pytest.mark.parametrize("url,goes", [("http://192.168.1.6:9940/v1", True), ("http://delta:9940", True),
                                      ("https://api.example.com/v1", False), ("http://example.com/x", False)])
def test_only_this_network_goes_through_the_connection(trip, url, goes):
    assert (trip.url(url) != url) is goes


def test_claude_codes_launch_there(monkeypatch, tmp_path):
    asked = {}
    monkeypatch.setattr(pc_run.Trip, "write", lambda self, argv, env: asked.update(argv=argv, env=env, trip=self) or ["x"])
    conf = tmp_path / "mcp.json"
    conf.write_text(json.dumps({"mcpServers": {"kno": {"command": "kno", "args": ["mcp"], "env": {"A": "1"}},
                                               "web": {"type": "http", "url": "https://mcp.example.com"}}}))
    spec = C.TurnSpec(session="s", cwd=str(tmp_path), thread="t1", mcp_configs=[str(conf)], mcp_strict=True, pc=PC)
    plan = C.LaunchPlan(argv=["/usr/bin/claude", "-p", "--append-system-prompt", "x" * 9000, "--model", "m",
                              "--strict-mcp-config", "--mcp-config", str(conf), "--add-dir", "/srv/x"],
                        env={"ANTHROPIC_BASE_URL": "http://127.0.0.1:11434", "CLAUDE_CODE_OAUTH_TOKEN": "secret",
                             "MY_KEY": "secret", "PATH": "/bin"}, cwd=str(tmp_path))
    assert pc_run.claude(plan, spec).argv == ["x"]
    assert asked["env"] == {"ANTHROPIC_BASE_URL": "http://127.0.0.1:{{kokpit:port:0}}", "CLAUDE_CONFIG_DIR": pc_run.HOME}
    assert asked["argv"] == [pc_run.PROGRAM, "-p", "--append-system-prompt-file", pc_run.HOME + "/runs/t1/system.md",
                             "--model", "m", "--mcp-config", pc_run.HOME + "/runs/t1/mcp.json", "--strict-mcp-config"]
    own = json.loads(asked["trip"].files["runs/t1/mcp.json"])["mcpServers"]
    assert own["kno"] == {"command": pc_run.LINK, "args": ["connect", "{{kokpit:port:1}}"]}
    assert own["web"]["url"] == "https://mcp.example.com"
    assert asked["trip"].targets[1] == {"cmd": ["kno", "mcp"], "env": {"A": "1"}}


def test_only_the_harnesss_own_environment_goes(monkeypatch):
    monkeypatch.setenv("VAULT_KEY", "secret")
    monkeypatch.setenv("LOCAL_KEY", "k")
    run = helper.Run(eng=None, spec=C.TurnSpec(session="s", cwd="/", pc={**PC, "env": ["LOCAL_KEY"]}), cwd="/", tid="t",
                     model="m")
    assert helper.pc_env(run, {**os.environ, "PI_CODING_AGENT_DIR": "/h", "PATH": "/x"}) \
        == {"LOCAL_KEY": "k", "PI_CODING_AGENT_DIR": "/h"}


def test_where_a_conversation_runs(mx, monkeypatch):
    assert pc_run.target({"path": "projects/site/topics/main"}, "codex") is None
    dev = {"id": "dev_1", "name": "Desk", "confirmed": True}
    monkeypatch.setattr(store, "get", lambda i: dev if i == "dev_1" else None)
    meta = {"path": "projects/site/topics/main", "on": "pc"}
    kokpit_projects.create("Site", kno_id=kokpit_projects.NO_KNO)
    with pytest.raises(pc_run.PcError, match="no folder on a computer"):
        pc_run.target(meta, "codex")
    with pytest.raises(kokpit_projects.ProjectError):
        kokpit_projects.update("site", pc={"device": "dev_1", "dir": "../x"})
    assert kokpit_projects.update("site", pc={"device": "dev_1", "dir": "D:\\Work\\Site\\"})["pc"]["dir"] == "D:/Work/Site"
    with pytest.raises(pc_run.PcError, match="not installed on Desk"):
        pc_run.target(meta, "codex")
    f = runs._file("dev_1")
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"harnesses": {"codex": {"argv": ["C:/codex.exe"], "version": "1"}}}))
    assert pc_run.target(meta, "codex") == {"device": "dev_1", "name": "Desk", "dir": "D:/Work/Site", "argv": ["C:/codex.exe"]}
    with pytest.raises(ValueError):
        runs._file("../x")


def test_the_way_there_needs_this_servers_token(mx):
    import asyncio

    async def go():
        await runs.startup()
        try:
            out = []
            for token in ("wrong", render.local_token()):
                r, w = await asyncio.open_unix_connection(str(runs.sock()))
                w.write(json.dumps({"token": token, "device": "dev_none"}).encode() + b"\n")
                out.append(await asyncio.wait_for(r.read(), 5))
                w.close()
            return out, oct(runs.sock().stat().st_mode & 0o777)
        finally:
            await runs.shutdown()
    (refused, offline), mode = asyncio.run(go())
    assert refused == b"" and "not connected" in json.loads(offline)["error"] and mode == "0o600"


def test_its_own_interface_opens_there_on_a_terminal(trip, tmp_path, monkeypatch):
    """The drawer's terminal: what `kokpit launch` prepares here goes there, the keys and the size too."""
    import fcntl
    import pty
    import termios
    launcher = tmp_path / "kokpit"
    launcher.write_text("""#!/usr/bin/env python3
import json, pathlib, sys
a = sys.argv
own = a[a.index("--own") + 1]
pathlib.Path(own, "models.json").write_text(json.dumps({"baseUrl": "http://127.0.0.1:11434/v1"}))
print(json.dumps({"program": "", "args": ["--ext", own + "/models.json", *a[a.index("--") + 1:]], "server": "http://127.0.0.1:11434",
                  "env": {"PI_CODING_AGENT_DIR": own}, "dir": "/", "model": "ollama/x", "context": 1}))
""")
    launcher.chmod(0o755)
    monkeypatch.setattr(pc_run, "target", lambda meta, engine: PC)
    argv = pc_run.screen({"id": "s1"}, "pi", "ollama/x", str(tmp_path), launcher, ["--yolo"])
    computer, (master, slave) = Computer(tmp_path / "run.sock"), pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
    p = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
    computer.accept()
    kind, data = computer.read()
    spec = json.loads(data)
    assert kind == 0 and spec["pty"] and spec["home"] == "screen-pi" and spec["ports"] == 1
    assert spec["argv"] == [*PC["argv"], "--ext", "{{kokpit:home}}/models.json", "--yolo"]
    assert spec["env"]["PI_CODING_AGENT_DIR"] == "{{kokpit:home}}" and spec["env"]["TERM"] == "xterm-256color"
    assert b"http://127.0.0.1:{{kokpit:port:0}}/v1" in base64.b64decode(spec["files"]["models.json"])
    assert computer.read() == (8, struct.pack(">HH", 120, 40))
    os.write(master, b"\x03")                                      # Ctrl+C is the harness's, not this process's
    assert computer.read() == (1, b"\x03")
    computer.send(1, b"\x1b[2Jhello")
    assert os.read(master, 100) == b"\x1b[2Jhello"
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 200, 0, 0))
    os.kill(p.pid, signal.SIGWINCH)
    assert computer.read() == (8, struct.pack(">HH", 200, 50))
    computer.send(3, b'{"code": 5}')
    assert p.wait(10) == 5


def test_a_terminal_opens_there_as_the_person_s_own(mx, monkeypatch):
    dev = {"id": "dev_1", "name": "Desk", "confirmed": True, "os": "windows"}
    monkeypatch.setattr(store, "get", lambda i: dev if i == "dev_1" else {**dev, "os": "darwin"} if i == "dev_mac" else None)

    def spec(folder: str) -> dict:
        argv = pc_run.shell("dev_1", folder)
        return json.loads(Path(argv[-1]).read_text())["spec"]
    there = spec("D:/Work/Site")
    assert there["argv"] == [pc_run.POWERSHELL, "-NoLogo"] and there["cwd"] == "D:/Work/Site" and there["pty"]
    assert there["unset"] == [] and there["env"] == {} and there["ports"] == 0
    assert spec("")["argv"][-1] == "Set-Location ~"
    for other in ("dev_mac", "dev_none"):
        with pytest.raises(pc_run.PcError):
            pc_run.shell(other, "")
    from maxxing import terminal
    monkeypatch.setattr(terminal, "enabled", lambda: True)
    monkeypatch.setattr(terminal, "_start", lambda p, cols, rows, native, title: (str(p), native, title))
    monkeypatch.setattr(pc_run, "shell", lambda device, folder: [device, folder])
    assert terminal.open_term("D:\\Work\\Site\\", pc="dev_1")[1:] == (["dev_1", "D:\\Work\\Site\\"], "Windows · Site")
    assert terminal.open_term("", pc="dev_1")[2] == "Windows · ~"


def test_a_harness_of_the_computer_does_not_need_one_on_the_server(client, topic, mx, monkeypatch):
    monkeypatch.setattr(pc_run, "place", lambda path: {"device": "dev_1", "dir": "D:/x"})
    monkeypatch.setattr(store, "get", lambda d: {"id": d, "name": "Desk", "confirmed": True, "os": "windows"})
    monkeypatch.setattr(runs, "known", lambda d: {"codex": {"argv": ["codex.exe"], "version": "1"}})
    assert client.post("/api/sessions", json={"path": topic, "engine": "codex"}).status_code == 409          # (here)
    s = client.post("/api/sessions", json={"path": topic, "engine": "codex", "on": "pc"})
    assert s.status_code == 200 and s.json()["engine_choice"] == "codex"
    r = client.patch(f"/api/sessions/{s.json()['id']}", json={"engine": "qwen"})
    assert r.status_code == 409 and "not installed on Desk" in r.text


def test_the_search_goes_through_the_harnesses_one_by_one():
    """Windows' own PowerShell (5.1) gives a JSON list as ONE item when `foreach` reads ConvertFrom-Json directly: every
    harness installed from the Hub was "not found on this computer"."""
    assert "in ConvertFrom-Json" not in runs._FIND and "ConvertFrom-Json '%s'; foreach" in runs._FIND


def test_an_ai_installs_a_harness_on_the_computer(mx, monkeypatch, capsys):
    """`maxxing engines install <id> --pc` goes through the server; without an allowed computer it says what to do."""
    import asyncio
    import threading

    from maxxing import cli
    from maxxing.devices import store
    assert cli.main(["engines", "install", "copilot", "--pc"]) == 2 and "Allow" in capsys.readouterr().err
    monkeypatch.setattr(store, "devices", lambda: [{"id": "dev_1", "name": "Desk", "confirmed": True, "caps": ["run"]},
                                                   {"id": "dev_2", "name": "Phone", "confirmed": True, "caps": []}])
    asked = []

    async def install(device, engine):
        asked.append((device, engine))
        if engine == "vibe":
            raise runs.DeviceError("unsupported", "this harness does not run on a Windows computer")
        return {engine: {"argv": ["x"], "version": "1.2.3"}}
    monkeypatch.setattr(runs, "install", install)
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    asyncio.run_coroutine_threadsafe(runs.startup(), loop).result(5)
    try:
        assert cli.main(["engines", "install", "copilot", "--pc", "desk"]) == 0
        assert "copilot 1.2.3" in capsys.readouterr().out
        assert cli.main(["engines", "install", "vibe", "--pc"]) == 1
        assert "does not run on a Windows" in capsys.readouterr().err
        assert cli.main(["engines", "install", "copilot", "--pc", "Phone"]) == 2
    finally:
        asyncio.run_coroutine_threadsafe(runs.shutdown(), loop).result(5)
        loop.call_soon_threadsafe(loop.stop)
    assert asked == [("dev_1", "copilot"), ("dev_1", "vibe")]
