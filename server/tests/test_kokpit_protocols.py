"""Any local engine works with every harness that can speak to it: the protocol is asked to the engine itself, and a model
that cannot be used is said instead of being replaced (providers.speaks, providers.unserved, engines.mismatch)."""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import wait_for

from maxxing import engines, providers

ROUTES = {"messages": "/v1/messages", "responses": "/v1/responses"}


class Engine(BaseHTTPRequestHandler):
    """A model server with the manners of a real one: `style`, and the routes it has."""
    def log_message(self, *a):
        pass

    def _say(self, code: int, body: str):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if self.server.style == "stranger":
            return self.wfile.write(b"SSH-2.0-OpenSSH\r\n")
        self._say(200, json.dumps({"data": [{"id": "qwen", "aliases": ["q"]}]}))

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        has = self.path in self.server.has
        if self.server.style == "loading":      # llama.cpp while it loads its model
            return self._say(503, '{"error":{"code":503,"message":"Loading model"}}')
        if self.server.style == "stranger":     # something else than a web server on that port
            return self.wfile.write(b"SSH-2.0-OpenSSH\r\n")
        style = self.server.style
        if style == "lmstudio":                 # 200 everywhere
            return self._say(200, '{"error":"model is required"}' if has else json.dumps({"error": f"Unexpected endpoint or method. (POST {self.path})"}))
        if style == "llama-swap":               # 404 for a request without a model too
            return self._say(404, '{"src":"llama-swap","error":{"message":"no model id could be identified"}}' if has else "404 page not found")
        self._say(422 if has else 404, '{"detail":"model: field required"}' if has else '{"detail":"Not Found"}')


@pytest.fixture
def engine(monkeypatch):
    s = HTTPServer(("127.0.0.1", 0), Engine)
    s.style, s.has = "vllm", set(ROUTES.values())
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_port}"
    monkeypatch.setitem(providers.LOCAL_ENGINE_ENDPOINTS, "vllm", ("vLLM", url))
    monkeypatch.setenv("MAXXING_ENGINE_URLS", json.dumps({**json.loads(os.environ["MAXXING_ENGINE_URLS"]), "vllm": url}))
    monkeypatch.setattr(providers, "_spoken", {})
    yield s
    s.shutdown()


@pytest.mark.parametrize("style", ["vllm", "lmstudio", "llama-swap"])
@pytest.mark.parametrize("has, claude, codex", [(("messages", "responses"), True, True), (("messages",), True, False), ((), False, False)])
def test_the_engine_itself_says_which_harness_can_use_it(engine, style, has, claude, codex):
    engine.style, engine.has = style, {ROUTES[x] for x in has}
    assert engines.model_fits("claude-code", "vllm/qwen") is claude
    assert engines.model_fits("codex", "vllm/qwen") is codex
    assert engines.model_fits("opencode", "vllm/qwen") and engines.model_fits("pi", "vllm/qwen")       # chat: every engine has it
    assert bool(engines.mismatch("codex", "vllm/qwen")) is not codex


def test_an_engine_that_is_off_keeps_its_models_and_the_turn_says_it(engine, monkeypatch):
    monkeypatch.setenv("MAXXING_MODEL_CHECK", "1")
    assert providers.unserved("vllm/qwen") == providers.unserved("vllm/q") == ""
    assert providers.unserved("vllm/gone") == "vLLM has no model of that name"
    engine.shutdown()
    engine.server_close()
    assert engines.model_fits("claude-code", "vllm/qwen") and providers.unserved("vllm/qwen") == "vLLM is not running on this server"


def test_every_harness_is_given_the_address_of_the_engine(engine):
    from maxxing.engines import claude_code
    env = claude_code.through_provider(providers.get("vllm"), "k", "qwen")
    assert env["ANTHROPIC_BASE_URL"] == providers.LOCAL_ENGINE_ENDPOINTS["vllm"][1] and env["ANTHROPIC_SMALL_FAST_MODEL"] == "qwen"


@pytest.mark.parametrize("model, said", [("dwarfstar/x", "DwarfStar is not running on this server"), ("", "No local model is chosen yet")])
def test_a_model_that_does_not_answer_is_said_and_never_replaced(mx, client, topic, monkeypatch, model, said):
    monkeypatch.setenv("MAXXING_MODEL_CHECK", "1")
    monkeypatch.setenv("MAXXING_OLLAMA_URL", "http://127.0.0.1:9")
    s = client.post("/api/sessions", json={"path": topic, "message": "hello", "model": model}).json()
    done = wait_for(lambda: (x := client.get(f"/api/sessions/{s['id']}").json())["state"] in ("idle", "error") and x)
    text = json.dumps(client.get(f"/api/sessions/{s['id']}/events?tail=20").json())
    assert done["state"] == "error" and said in text and "qwen3:8b" not in text


@pytest.mark.parametrize("style", ["loading", "stranger"])
def test_an_engine_that_is_starting_is_not_judged_yet(engine, style):
    engine.style = style
    assert engines.model_fits("codex", "vllm/qwen")
    engine.style = "vllm"
    providers._spoken[("vllm", "responses")] = (providers._spoken[("vllm", "responses")][0] - 60, True)      # a minute later
    engine.has = set()
    assert not engines.model_fits("codex", "vllm/qwen")


def test_a_busy_engine_keeps_its_models_and_one_that_is_off_loses_them(engine):
    assert [m["id"] for m in providers.catalog("vllm")] == ["vllm/qwen"]
    engine.style = "stranger"           # no valid answer this time
    assert [m["id"] for m in providers.catalog("vllm")] == ["vllm/qwen"]
    engine.shutdown()
    engine.server_close()
    assert providers.catalog("vllm") == []


@pytest.mark.parametrize("pid", providers.LOCAL_PROVIDER_IDS)
def test_codex_and_claude_code_go_to_the_local_engine_and_nowhere_else(mx, tmp_path, pid):
    import tomllib
    from maxxing.engines import codex, contract as C, helper
    spec = C.TurnSpec(session="s", cwd=str(tmp_path), thread="t")
    text, _ = codex.profile(helper.Run(eng=codex, spec=spec, cwd=str(tmp_path), tid="t", model=""), f"{pid}/qwen")
    told = tomllib.loads(text)
    assert told["model_providers"][told["model_provider"]]["base_url"] == providers.get(pid)["openai"]
    for eng in ("claude-code", "codex"):
        assert pid in [p["id"] for p in providers.for_engine(eng)] and pid in engines.caps(eng)["via"]


def test_a_name_no_engine_has_is_said_and_a_cloud_one_becomes_local():
    assert "laptop" in engines.mismatch("opencode", "laptop/qwen")
    assert engines.mismatch("claude-code", "opus") == engines.mismatch("codex", "openrouter/x/y") == ""
    assert engines.resolve_model("claude-code", "opus", {"default_model": "ollama/a"}) == "ollama/a"
    with pytest.raises(ValueError):
        engines.resolve_model("opencode", "laptop/qwen", {})
    assert engines.quick("hi", model="laptop/qwen")["error"]


def test_the_model_a_fallback_names_is_kept(engine, monkeypatch):
    from maxxing import fallback
    engine.has = set()
    item = {"fallback": {"engine": "codex", "model": "vllm/qwen"}}
    monkeypatch.setattr(engines, "usable", lambda e: True)
    assert fallback.pick(item, "opencode", "ollama/a", "", "", {}) == ("codex", "vllm/qwen")


@pytest.mark.parametrize("wanted, runs, said", [("dwarfstar/x", "x", ""), ("laptop/x", None, "laptop")])
def test_the_model_of_an_agent_is_never_swapped_for_the_default_one(mx, client, topic, wanted, runs, said):
    from maxxing import config
    config.update_config(default_model="ollama/other", engine="opencode", agents_page=True)          # the conversation runs on another harness
    made = client.post("/api/agents", json={"topic_path": topic, "name": "writer", "sandbox": False})
    assert made.status_code < 300, made.text
    path = f"{topic}/agents/writer"
    f = mx["ws"] / path / "agent.json"
    f.write_text(json.dumps({**json.loads(f.read_text()), "model": wanted}))
    s = client.post("/api/sessions", json={"path": path, "message": "hello", "harness": "claude-code"}).json()
    wait_for(lambda: client.get(f"/api/sessions/{s['id']}").json()["state"] in ("idle", "error"))
    calls = mx["fake_dir"] / "calls.jsonl"
    argv = [c["argv"] for c in map(json.loads, calls.read_text().splitlines()) if "--session-id" in c["argv"]] if calls.exists() else []
    assert [a[a.index("--model") + 1] for a in argv] == ([runs] if runs else [])
    assert said in json.dumps(client.get(f"/api/sessions/{s['id']}/events?tail=20").json())


def _turn(client, mx, topic, **body):
    """(what the harness was given as a model, or None; everything the conversation shows) of one turn."""
    s = client.post("/api/sessions", json={"path": topic, "message": "hello", **body}).json()
    wait_for(lambda: client.get(f"/api/sessions/{s['id']}").json()["state"] in ("idle", "error"))
    calls = mx["fake_dir"] / "calls.jsonl"
    argv = [c["argv"] for c in map(json.loads, calls.read_text().splitlines()) if "--session-id" in c["argv"]] if calls.exists() else []
    return argv[-1][argv[-1].index("--model") + 1] if argv else None, json.dumps(client.get(f"/api/sessions/{s['id']}/events?tail=20").json())


def test_the_model_of_the_settings_is_never_swapped_either(mx, client, topic, engine):
    """The harness's own model (Settings -> Engine) stopped fitting: said, not the server's default instead."""
    from maxxing import config
    cfg = {"engines": {"codex": {"model": "vllm/qwen", "small_model": "ollama/s"}}, "default_model": "ollama/a"}
    assert engines.resolve_model("codex", "", cfg) == "vllm/qwen"
    engine.has, providers._spoken = set(), {}
    with pytest.raises(ValueError, match="vllm/qwen"):
        engines.resolve_model("codex", "", cfg)
    assert engines.resolve_model("codex", "", cfg, small=True) == "ollama/s"            # the small model is one that was chosen
    assert engines.resolve_model("codex", "ollama/b", cfg) == "ollama/b"
    config.update_config(default_model="vllm/qwen", engines={"claude-code": {"small_model": "ollama/s"}})
    given, shown = _turn(client, mx, topic)
    assert given is None and "cannot use vllm/qwen" in shown


def test_the_model_of_the_settings_goes_before_the_default_one(mx, client, topic, engine):
    from maxxing import config
    config.update_config(engine="opencode", default_model="ollama/a", engines={"claude-code": {"small_model": "ollama/s"}})
    assert _turn(client, mx, topic, harness="claude-code", model="vllm/qwen")[0] == "qwen"
    assert _turn(client, mx, topic, harness="claude-code")[0] == "a"


def test_changing_the_harness_keeps_the_model_that_was_chosen(client, topic, engine):
    engine.has = set()
    s = client.post("/api/sessions", json={"path": topic, "message": "hello", "model": "vllm/qwen"}).json()
    wait_for(lambda: client.get(f"/api/sessions/{s['id']}").json()["state"] in ("idle", "error"))
    from maxxing.sessions import service
    for harness in ("codex", "opencode"):                             # (whether it is installed is the page's question)
        assert service.update_session(s["id"], engine=harness)["model"] == "vllm/qwen"


def test_a_topic_of_another_server_is_not_judged_by_the_engines_of_this_one(engine, monkeypatch):
    monkeypatch.setenv("MAXXING_MODEL_CHECK", "1")
    engine.has = set()
    assert not engines.model_fits("codex", "vllm/qwen") and providers.unserved("vllm/gone")
    monkeypatch.setattr(providers, "elsewhere", True)
    assert engines.model_fits("codex", "vllm/qwen") and not providers.unserved("vllm/gone")


def test_a_router_is_asked_about_a_model_nobody_tested(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("MAXXING_MODEL_CHECK", "1")
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    monkeypatch.setitem(providers.LOCAL_ENGINE_ENDPOINTS, "delta", providers.LOCAL_ENGINE_ENDPOINTS["vllm"])
    f = tmp_path / ".local/share/kokpit/inference/model-protocols.json"
    f.parent.mkdir(parents=True)
    f.write_text('{"old": {"chat": true, "messages": false}}')
    engine.style = "llama-swap"
    assert not engines.model_fits("claude-code", "delta/old") and engines.model_fits("opencode", "delta/old")
    assert engines.model_fits("claude-code", "delta/new") and engines.model_fits("opencode", "delta/new")
    assert providers.unserved("delta/an-alias") == ""                 # a router may not list its aliases


def test_the_reason_is_the_right_one(engine, monkeypatch):
    engine.has = set()
    assert "protocol" in engines.mismatch("codex", "vllm/qwen")
    monkeypatch.setattr(engines, "caps", lambda e, real=engines.caps: {**real(e), "via": []})
    assert "does not work with the server" in engines.mismatch("codex", "ollama/a")


def test_a_fallback_names_the_model_it_goes_on_with(engine, monkeypatch):
    from maxxing import fallback
    from maxxing.sessions import store
    engine.has = set()
    monkeypatch.setattr(engines, "usable", lambda e: True)
    monkeypatch.setattr(store, "unattended", lambda m: True)
    monkeypatch.setattr(fallback, "chain_for", lambda *a: ["codex"])
    monkeypatch.setattr(fallback, "next_entry", lambda *a: ("codex", ""))
    cfg = {"engines": {"codex": {"model": "ollama/a"}}}
    item = fallback.plan({"model": "vllm/qwen"}, cfg, None, {"text": "x"}, "opencode", "vllm/qwen", "", "", refused=True)
    assert "ollama/a" in item["fallback"]["note"] and item["fallback"]["model"] == ""


def test_the_model_menu_calls_a_model_by_the_name_its_engine_gives(client, monkeypatch):
    named = {"id": "delta/sglang/qwen-max", "name": "Qwen · maximum context", "inference": "sglang"}
    monkeypatch.setattr(providers, "catalog", lambda pid, *a, **k: [named] if pid == "delta" else [])
    client.put("/api/engines", json={"settings": {"opencode": {"model": named["id"]}}})
    models = client.get("/api/engines/models", params={"engine": "opencode"}).json()["models"]
    assert [(m["label"], m["inference"], m["base"]) for m in models] == [(named["name"], "sglang", True)]
