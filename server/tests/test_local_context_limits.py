"""A local model's context window reaches the harness: its own defaults overflow a local server."""
from maxxing import providers
from maxxing.engines import claude_code

DELTA = {"id": "delta", "local": True, "anthropic": "http://127.0.0.1:9940"}


def test_claude_code_gets_the_local_window(monkeypatch):
    monkeypatch.setattr(providers, "local_context_window", lambda pid, name: 65536)
    env = claude_code.through_provider(DELTA, "k", "llamacpp/mistral5-nano-q4")
    assert env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "65536"
    assert env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "16384"


def test_claude_code_keeps_its_defaults_for_a_remote_provider():
    env = claude_code.through_provider({"id": "openrouter", "anthropic": "https://openrouter.ai/api"}, "k", "m")
    assert "CLAUDE_CODE_MAX_CONTEXT_TOKENS" not in env
