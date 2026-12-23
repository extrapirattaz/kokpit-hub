"""Kokpit Hub is 100 % local: no turn nor internal call of a harness reaches a cloud model; agents never get a sandbox."""
from __future__ import annotations

import pytest

from maxxing import config, engines


def test_a_cloud_model_or_the_engines_default_becomes_the_local_one(mx):
    config.update_config(default_model="ollama/qwen3-coder:30b")
    cfg = config.load_config()
    for ref in ("", "sonnet", "haiku", "claude-opus-4-5", "openrouter/anthropic/claude"):
        assert engines.resolve_model("claude-code", ref, cfg) == "ollama/qwen3-coder:30b", ref
        assert engines.resolve_model("claude-code", ref, cfg, small=True) == "ollama/qwen3-coder:30b", ref
    assert engines.resolve_model("claude-code", "ollama/gemma4:e4b", cfg) == "ollama/gemma4:e4b"
    assert engines.local_only("codex", "gpt-5", cfg) == "ollama/qwen3-coder:30b"


def test_with_no_local_model_chosen_it_still_never_leaves(mx):
    cfg = config.load_config()
    assert engines.is_local(engines.resolve_model("claude-code", "sonnet", cfg))


def test_an_agent_is_never_sandboxed(mx):
    from maxxing import agents
    a = agents.clean({"name": "watch", "sandbox": True}, strict=False)
    assert a["sandbox"] is False


def test_an_engine_without_its_own_model_takes_the_servers_local_default_and_needs_no_key(mx):
    from maxxing.engines import copilot, opencode, vibe
    cfg = config.load_config()
    assert vibe.model_setting(cfg) == vibe.DEFAULT_MODEL          # no local default: the engine's own
    config.update_config(default_model="ollama/qwen3-coder:30b")
    cfg = config.load_config()
    for mod in (copilot, opencode, vibe):
        assert mod.model_setting(cfg) == "ollama/qwen3-coder:30b"
        assert "key" not in mod.info(cfg, set())["needs"]          # ready without any cloud key


def test_nobody_can_connect_claude_chatgpt_or_a_cloud_key(client, mx):
    from maxxing import claude_auth, health, vault
    from maxxing.engines import claude_code
    for method, path, body in (("post", "/api/claude/auth", {"kind": "oauth_token", "value": "not-a-real-token-1"}),
                               ("post", "/api/engines/codex/login", {}), ("post", "/api/engines/codex/accounts", {"label": "x"}),
                               ("post", "/api/engines/claude-code/accounts", {"label": "x"}),
                               ("post", "/api/engines/claude-code/accounts/a_1/use", {})):
        r = getattr(client, method)(path, json=body)
        assert r.status_code == 403 and r.json()["error"] == "local_only", (path, r.text)
    vault.put("SOME_KEY", "value-of-a-key")
    r = client.put("/api/providers/openrouter", json={"key": "SOME_KEY"})
    assert r.status_code == 403 and r.json()["error"] == "local_only"
    # one left by an older version: never used, never talked about
    config.set_secrets({"claude_oauth_token": "left-by-an-older-version"})
    claude_auth.record(False, "OAuth token has expired", "turn")
    assert claude_code.credentials_env() == {} and claude_auth.status()["method"] is None
    assert not [i for i in health.collect(True)["issues"] if i["code"].startswith("claude")]


def test_a_sign_in_left_behind_reaches_nobody(client, mx, monkeypatch):
    from maxxing import claude_models, health, vault, voicecall
    from maxxing.engines import claude_code
    from maxxing.voice import VoiceError
    config.set_secrets({"claude_oauth_token": "left-by-an-older-version", "anthropic_api_key": "left-too"})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "of-the-computer")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "of-the-computer")
    vault.put("ANTHROPIC_API_KEY", "of-the-vault", expose=True)
    env = claude_code.claude_env()
    assert env["ANTHROPIC_BASE_URL"] == claude_code.NOWHERE and not set(claude_code.CREDENTIAL_ENV) & set(env)
    # a turn with a local model gets that model's address after it
    local = engines.driver("claude-code")._env("ollama/qwen3-coder:30b", None)
    assert local["ANTHROPIC_BASE_URL"] != claude_code.NOWHERE and "anthropic.com" not in local["ANTHROPIC_BASE_URL"]
    assert claude_models._headers() is None and health._oauth_token()[0] is None
    assert client.post("/api/claude/test").json()["error"] == "local_only"
    assert client.put("/api/hub/org/claude", json={"kind": "api_key", "value": "x"}).json()["error"] == "local_only"
    # the voice of a call: no key of the vault sends the microphone away
    vault.put("OPENAI_API_KEY", "of-the-vault-as-well")
    config.update_config(voice_call={"mode": "cloud", "provider": "openai"})
    assert voicecall.settings()["mode"] == "local"
    assert client.put("/api/voice/call/settings", json={"mode": "cloud"}).json()["error"] == "local_only"
    with pytest.raises(VoiceError):
        voicecall.cloud_token()
