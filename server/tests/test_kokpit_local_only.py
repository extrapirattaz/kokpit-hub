"""Kokpit Hub is 100 % local: no turn nor internal call of a harness reaches a cloud model; agents never get a sandbox."""
from __future__ import annotations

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
