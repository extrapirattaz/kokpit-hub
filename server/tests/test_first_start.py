"""The first start: what a machine is for, the home network, the AI of the machine without any AI to help."""
from __future__ import annotations

import asyncio
import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from ipaddress import IPv4Interface

import pytest
from conftest import wait_for

from maxxing import config, deps, kokpit_first as first, kokpit_lan as lan, kokpit_machines as machines
from maxxing import local_models as lm

GPU = [{"name": "RTX", "total_mb": 24564, "used_mb": 0, "busy": 0}]


def test_each_machine_is_given_a_role_with_its_reason():
    role = lambda **m: machines.advise(m)["role"]                                   # noqa: E731
    assert role(os="linux", gpus=GPU, ram_gb=64) == "server"
    assert role(os="Windows 11", gpus=GPU, ram_gb=64) == "main"                     # a desktop stays one's desktop
    assert role(os="linux", virtual="kvm", ram_gb=8, home=[]) == "vps"
    assert role(os="linux", virtual="kvm", ram_gb=8, home=["192.168.1.5"]) == "center"      # a VM at home is no VPS
    assert role(os="linux", ram_gb=64) == "server" and role(os="linux", nas=True) == "storage"
    assert role(os="Android 16") == "phone" and role(os="linux", ram_gb=4) == "center"
    assert all(machines.advise(m)["role"] in machines.ROLES for m in ({}, {"servers": [1]}))


def test_open_ports_tell_a_nas_from_a_pc_and_a_printer_is_left_out():
    assert lan.kind({22, 80, 445, 5000}) == "storage" and lan.kind({2049, 22}) == "storage"
    assert lan.kind({135, 445}) == "main" and lan.kind({135, 445, 80}) == "main"
    assert lan.kind({22, 11434}) == "server" and lan.kind({22}) == "other"
    assert lan.kind({9100, 80}) == "" and lan.kind({80}) == "" and lan.kind(set()) == ""


def test_the_scan_asks_the_home_network_only_and_leaves_this_machine_out(monkeypatch):
    monkeypatch.setattr(lan, "interfaces", lambda: [IPv4Interface("192.168.7.1/29"), IPv4Interface("10.0.0.1/8")])
    asked = set()

    async def fake(host, port, gate):
        asked.add(host)
        return port if (host, port) in {("192.168.7.3", 2049), ("192.168.7.4", 22)} else None
    monkeypatch.setattr(lan, "_open", fake)
    monkeypatch.setattr(lan, "_name", lambda h: "nas" if h.endswith(".3") else "")
    got = asyncio.run(lan.scan())
    assert got == [{"host": "192.168.7.3", "role": "storage", "name": "nas"},
                   {"host": "192.168.7.4", "role": "other", "name": "192.168.7.4"}]
    assert asked == {f"192.168.7.{n}" for n in range(2, 7)} | {f"10.0.0.{n}" for n in range(2, 255)}    # a huge network: its neighbours only


def test_the_address_follows_the_router(mx, monkeypatch):
    monkeypatch.setattr(lan, "interfaces", lambda: [IPv4Interface("192.168.1.30/24")])
    config.update_config(bind="192.168.1.20", port=8787, public_url="http://192.168.1.20:8787")
    assert lan.follow(config.load_config()) == "192.168.1.30"
    assert config.load_config()["public_url"] == "http://192.168.1.30:8787"
    for kept in ("127.0.0.1", "192.168.1.30", "0.0.0.0", "8.8.8.8"):
        assert lan.follow({"bind": kept}) == kept


def test_the_hub_answers_the_app_on_the_home_network_only():
    a = lan._Answer("http://192.168.1.30:8787")
    sent = []
    a.connection_made(type("T", (), {"sendto": lambda self, d, to: sent.append((json.loads(d), to))})())
    a.datagram_received(lan.ASK, ("192.168.1.9", 5555))
    a.datagram_received(lan.ASK, ("8.8.8.8", 5555))
    a.datagram_received(b"hello", ("192.168.1.9", 5555))
    assert len(sent) == 1 and sent[0][0]["url"] == "http://192.168.1.30:8787" and sent[0][1] == ("192.168.1.9", 5555)


def test_the_model_advised_and_its_context_fit_the_machine():
    assert first.advised({"gpus": GPU, "ram_gb": 64}) == "qwen3.5:27b"
    assert first.advised({"gpus": GPU * 2, "ram_gb": 64}) == "qwen4:35b-a3b"
    assert first.advised({"gpus": [], "ram_gb": 128}) == "qwen3.5:4b"            # a processor alone: small, or too slow
    assert first.advised({"gpus": [], "ram_gb": 2}) == first.MODELS[0]["name"]
    assert first.context_for({"gpus": GPU}) == 65536 and first.context_for({"ram_gb": 8}) == 32768


def test_the_first_model_is_one_a_harness_can_work_in_and_the_engine_holds(monkeypatch):
    rows = [{"id": "a/tiny", "context_length": 8192, "status": {"value": "loaded"}}, {"id": "b/big", "max_model_len": 131072},
            {"id": "c/held", "meta": {"n_ctx": 131072}, "status": {"value": "loaded"}}, {"id": "d/unknown"}]

    async def listed(_client, url):
        return {"data": rows} if url.endswith("/v1/models") else None

    async def discover(fresh=True):
        return {"servers": [], "models": await lm._openai(None, "http://127.0.0.1:9940", "Gateway")}
    monkeypatch.setattr(lm, "_get", listed)
    monkeypatch.setattr(lm, "discover", discover)
    monkeypatch.setattr(first, "here", lambda: {"gpus": GPU})
    assert [m["name"] for m in asyncio.run(first.found())] == ["c/held", "b/big", "d/unknown", "a/tiny"]


class Ollama(BaseHTTPRequestHandler):
    made: list = []
    fail = False

    def log_message(self, *a):
        pass

    def _say(self, body: str, code: int = 200):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        models = [{"name": n, "model": n, "size": s} for n, s in (("qwen3.5:4b", 3_300_000_000), ("bge-m3:latest", 1))]
        self._say(json.dumps({"version": "0.40.25", "models": models + [{"name": m["model"] + ("" if ":" in m["model"] else ":latest"), "size": 1} for m in self.made]}))

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path == "/api/pull":
            lines = [{"status": "pulling", "digest": "a", "total": 100, "completed": 40},
                     {"error": "no space left"} if Ollama.fail else {"status": "pulling", "digest": "a", "total": 100, "completed": 100},
                     {"status": "success"}]
            return self._say("\n".join(json.dumps(x) for x in lines))
        if self.path == "/api/show":
            own = next((m for m in self.made if m["model"].removesuffix(":latest") == d["model"].removesuffix(":latest")), None)
            return self._say(json.dumps({"model_info": {"x.context_length": 262144}, "capabilities": ["embedding"] if "bge" in d["model"] else ["tools", "completion"],
                                         "parameters": f"num_ctx {own['parameters']['num_ctx']}" if own else ""}))
        if self.path == "/api/create":
            self.made.append(d)
        self._say("{}")


@pytest.fixture
def ollama(monkeypatch):
    Ollama.made, Ollama.fail = [], False
    s = HTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("MAXXING_OLLAMA_URL", f"http://127.0.0.1:{s.server_port}")
    monkeypatch.setattr(lm, "PROBE_PORTS", {})
    monkeypatch.setattr(first, "_jobs", {})
    lm.forget()
    yield s
    s.shutdown()
    lm.forget()


def test_a_first_model_is_downloaded_then_chosen_with_a_context_a_harness_can_work_in(client, ollama, monkeypatch):
    monkeypatch.setattr(first, "here", lambda: {"gpus": GPU, "ram_gb": 64})
    assert client.post("/api/first/pull", json={"model": "qwen3.5:4b"}).json()["state"] == "running"
    job = wait_for(lambda: next((j for j in client.get("/api/first").json()["jobs"] if j["state"] != "running"), None))
    assert (job["state"], job["done"], job["total"], job["error"]) == ("done", 100, 100, "")
    cfg = config.load_config()
    assert cfg["default_model"] == "ollama/qwen3.5-4b-64k:latest" and cfg["local_models_feature"] is True
    assert Ollama.made[0]["from"] == "qwen3.5:4b" and Ollama.made[0]["parameters"] == {"num_ctx": 65536}
    s = client.get("/api/first").json()
    assert [x["name"] for x in s["suggestions"] if x["advised"]] == ["qwen3.5:27b"]
    assert next(x for x in s["suggestions"] if x["name"] == "qwen3.5:4b")["installed"]
    assert [m["id"] for m in s["models"]] == [cfg["default_model"]]               # once; bge-m3 embeds, it does not talk


def test_a_download_that_fails_says_why_and_chooses_nothing(client, ollama):
    Ollama.fail = True
    client.post("/api/first/pull", json={"model": "qwen3.5:4b"})
    job = wait_for(lambda: next((j for j in first.jobs() if j["state"] != "running"), None))
    assert job["state"] == "failed" and "no space left" in job["error"] and not config.load_config().get("default_model")
    assert client.post("/api/first/pull", json={"model": "../x y"}).status_code == 409


def test_a_model_found_with_its_own_context_is_kept_as_it_is(client, ollama):
    Ollama.made.append({"model": "mine:latest", "parameters": {"num_ctx": 100000}})
    assert client.post("/api/first/choose", json={"model": "ollama/mine:latest"}).json() == {"default_model": "ollama/mine:latest"}
    assert len(Ollama.made) == 1
    assert client.post("/api/first/choose", json={"model": "openai/gpt-5"}).status_code == 409


def test_the_engine_comes_with_the_first_model_unless_one_runs(client, ollama, monkeypatch):
    installed = []
    monkeypatch.setattr(first, "_install_ollama", lambda job: installed.append(1))
    done = lambda: next((j for j in first.jobs() if j["state"] != "running"), None)          # noqa: E731
    client.post("/api/first/pull", json={"model": "qwen3.5:4b"})
    assert wait_for(done)["state"] == "done" and not installed                              # the one that runs is kept
    monkeypatch.setattr(first, "running", lambda *a: False)
    monkeypatch.setattr(first, "can_install", lambda: "zstd")
    assert "apt install zstd" in client.post("/api/first/pull", json={"model": "qwen3.5:4b"}).json()["message"]
    monkeypatch.setattr(first, "can_install", lambda: "")
    first._jobs.clear()
    client.post("/api/first/pull", json={"model": "qwen3.5:4b"})
    assert wait_for(done)["state"] == "done" and installed == [1]


def test_the_engine_is_checked_opened_and_started_as_a_service_of_its_own(mx, monkeypatch, tmp_path):
    ran, up = [], []

    def fetch(url, sha, dest, timeout):
        assert url.endswith("/v0.40.25/ollama-linux-amd64.tar.zst") and len(sha) == 64
        dest.write_bytes(b"x")

    def run(cmd, what, timeout=600):
        ran.append(cmd)
        if cmd[0] == "tar":
            (first.Path(cmd[-1]) / "bin").mkdir()
            (first.Path(cmd[-1]) / "bin" / "ollama").write_text("")
            (first.Path(cmd[-1]) / "bin" / "ollama").chmod(0o755)
        up.append(1)
    monkeypatch.setattr(deps, "machine", lambda: "x86_64")
    monkeypatch.setattr(deps, "fetch_verified", fetch)
    monkeypatch.setattr(first, "_run", run)
    monkeypatch.setattr(first, "running", lambda *a: True)
    monkeypatch.setattr(first.shutil, "disk_usage", lambda p: type("D", (), {"free": 10**12})())
    monkeypatch.setattr(config, "user_mode", lambda: True)
    monkeypatch.setenv("HOME", str(tmp_path))
    first._install_ollama({"done": 0, "total": 0})
    unit = (tmp_path / ".config/systemd/user/kokpit-ollama.service").read_text()
    assert f"ExecStart={config.STATE}/tools/ollama/0.40.25/bin/ollama serve" in unit and "127.0.0.1:11434" in unit
    assert "DynamicUser" not in unit and "DynamicUser=yes" in first.unit_text(first.Path("/x"), True)
    assert ran[-1][-3:] == ["enable", "--now", "kokpit-ollama.service"]
    from maxxing.sessions import spawn
    assert shutil.which("ollama", path=spawn.base_env()["PATH"].split(":")[-1])         # (the agents can call it)


def test_claude_code_is_installed_from_the_interface(client, mx, monkeypatch, tmp_path):
    from maxxing import harness_update
    from maxxing.engines import claude_code as cc
    f = tmp_path / "claude"
    monkeypatch.setattr(cc, "claude_bin", lambda: str(f))
    row = lambda: next(e for e in client.get("/api/engines").json()["engines"] if e["id"] == "claude-code")
    assert not row()["installed"] and row()["update"]["install"] is True
    asked = []

    def update(names, log):
        asked.append(names)
        f.write_text("#!/bin/sh\necho '2.1.332 (Claude Code)'\n")
        f.chmod(0o755)
        return [{"name": "claude", "result": "installed", "text": "2.1.332"}]
    monkeypatch.setattr(deps, "update", update)
    monkeypatch.setattr(harness_update, "works", lambda e, p=None: "")
    assert client.post("/api/engines/claude-code/install").status_code == 200 and asked == [["claude"]]
    assert row()["installed"] == "2.1.332" and row()["update"]["install"] is False
    monkeypatch.setattr(deps, "update", lambda names, log: [{"name": "claude", "result": "failed", "text": "no network"}])
    assert client.post("/api/engines/claude-code/install").status_code == 502


def test_an_agent_downloads_a_model_with_one_command(mx, monkeypatch, capsys):
    from maxxing import cmd_local_models as cmd
    monkeypatch.setattr(cmd.time, "sleep", lambda s: None)
    monkeypatch.setattr(first, "running", lambda *a: True)
    monkeypatch.setattr(first, "_pull", lambda name, job: job.update(done=5 * 10**9, total=10**10))
    assert cmd._pull("qwen3:4b") == 0 and "Installed: ollama/qwen3:4b" in capsys.readouterr().out

    def gone(name, job):
        raise first.FirstError("no such model")
    monkeypatch.setattr(first, "_pull", gone)
    assert cmd._pull("nothing") == 1 and "no such model" in capsys.readouterr().err
    assert cmd._pull("a; rm x") == 1
