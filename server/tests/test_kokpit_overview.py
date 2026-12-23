"""The overview's services and folders, and the models made for VS Code."""
from __future__ import annotations

import json
import subprocess

import pytest

from maxxing import kokpit_chat as chat
from maxxing import kokpit_models as models
from maxxing import kokpit_services as services

from test_kokpit_access import MODEL, _add, _device, _fresh_limiter  # noqa: F401
from test_kokpit_talk import _call, _owner_ask, _say, model  # noqa: F401
from test_local_models import ollama  # noqa: F401

ROUTER = {"sglang/q": 131072, "sglang/q-max": 655360, "vllm/q-max": 1048576}


@pytest.fixture
def engine(monkeypatch):
    """Ollama's /api/show and /api/create, and the router's contexts; `made`: what was asked of Ollama."""
    made: list[dict] = []

    def post(path, body, timeout):
        if path == "/api/show":
            return {"capabilities": ["completion", "tools"], "model_info": {"llama.context_length": 131072},
                    "parameters": "stop \"x\"\nnum_ctx 8192"}
        made.append(body)
        return {"status": "success"}
    monkeypatch.setattr(models, "_ollama", post)
    monkeypatch.setattr(models, "window", lambda m, served=False: ROUTER.get(m, 0))
    return made


def test_a_copy_takes_the_widest_context_and_never_replaces_a_model(mx, engine):
    have = [MODEL, *ROUTER]
    out = models.make(MODEL, 0, "", True, have)
    assert out["copy"] and out["context"] == 131072 and out["result"] == "llama3.2-3b-128k"
    assert engine == [{"model": "llama3.2-3b-128k", "from": MODEL, "parameters": {"num_ctx": 131072}, "stream": False}]
    assert [(x["id"], x["context"], x["via"], x["tools"]) for x in models.listed()] == [("llama3.2-3b-128k", 131072, "ollama", True)]
    for context, name in ((131073, ""), (100, ""), (0, MODEL), (0, "-x"), (0, "a b"), (0, "sglang/x"), (16384, "../x")):
        with pytest.raises(models.ModelError):
            models.make(MODEL, context, name, True, have)
    with pytest.raises(models.ModelError):
        models.make("absent:1b", 0, "", True, have)
    assert len(engine) == 1
    models.unlist("llama3.2-3b-128k")
    assert models.listed() == []


def test_the_same_request_twice_uses_the_copy_made_before(mx, engine, monkeypatch):
    real = models.details
    monkeypatch.setattr(models, "details", lambda m, have: {**real(m, have), **({"context": 131072} if "128k" in m else {})})
    p = models.plan(MODEL, 0, "", [MODEL, "llama3.2-3b-128k:latest"])
    assert (p["copy"], p["result"]) == (False, "llama3.2-3b-128k")
    with pytest.raises(models.ModelError):
        models.plan(MODEL, 131072, "llama3.2-3b-128k", [MODEL, "llama3.2-3b-128k:latest"])


def test_the_router_offers_only_its_own_contexts(mx, engine):
    have = list(ROUTER)
    assert models.plan("sglang/q", 0, "", have)["result"] == "sglang/q-max"
    assert models.plan("sglang/q-max", 100_000, "", have)["result"] == "sglang/q"
    with pytest.raises(models.ModelError):
        models.plan("sglang/q", 1048576, "", have)       # another engine has it, not this one
    assert engine == []


def test_only_known_units_are_started_and_a_member_sees_nothing(client, mx, monkeypatch):
    ran = []

    def command(*args, timeout=0):
        ran.append(args)
        return subprocess.CompletedProcess(args, 0, "line Bearer abcdefghijklmnopqrstuvwxyz\n", "")
    monkeypatch.setattr(services, "_command", command)
    assert client.post("/api/kokpit/services/comfyui/restart").status_code == 200
    assert ran == [("systemctl", "restart", "hermes-comfyui.service")]
    for path in ("comfyui/stop", "ollama/restart", "ssh/restart", "claude-maxxing.service/restart"):
        assert client.post(f"/api/kokpit/services/{path}").status_code == 404
    assert client.get("/api/kokpit/services/router/journal").status_code == 200
    assert client.get("/api/kokpit/services/ollama/journal").status_code == 404
    assert len(ran) == 2
    c = _device(client, _add(client, models=None)["id"])
    for path in ("services", "vscode", "models/details?model=x"):
        assert c.get(f"/api/kokpit/{path}").status_code in (401, 403)


def test_the_overview_tells_what_answers(client, mx, monkeypatch):
    monkeypatch.setattr(services, "_answers", lambda port: port == 5678)
    monkeypatch.setattr(services, "_states", lambda units: {"kokpit-hermes.service": "failed"})
    out = client.get("/api/kokpit/services").json()
    assert {(s["key"], s["up"], s["unit"]) for s in out["services"]} == {("n8n", True, False), ("hermes", False, True)}


def test_the_guide_prepares_a_model_and_the_person_makes_it(client, mx, ollama, model, engine):  # noqa: F811
    cid = client.post("/api/kokpit/talk", json={"mode": "advisers", "adviser": "models"}).json()["id"]
    model.answers = [[_call("model_details", model=MODEL)], [_call("prepare_model", model=MODEL, vscode=True)], [_say("Press")]]
    lines = _owner_ask(client, cid, control=True)
    action = next(x["action"] for x in lines if "action" in x)
    assert action == {"do": "model", "model": MODEL, "name": "", "result": "llama3.2-3b-128k", "context": 131072, "copy": True,
                      "vscode": True}
    assert engine == [] and '"widest": 131072' in json.dumps(model.asked[1]["messages"][-1]["content"]).replace("\\", "")
    r = client.post("/api/kokpit/models", json={k: action[k] for k in ("model", "context", "name", "vscode")})
    assert r.status_code == 200 and len(engine) == 1
    assert client.get("/api/kokpit/vscode").json()["models"][0]["id"] == "llama3.2-3b-128k"
    assert client.post("/api/kokpit/models", json={"model": "nope"}).status_code == 422
    assert client.delete("/api/kokpit/vscode?model=llama3.2-3b-128k").status_code == 200
