"""A local model's context window reaches the harness: its own defaults overflow a local server."""
import json

from maxxing import providers
from maxxing.engines import claude_code

DELTA = {"id": "delta", "local": True, "anthropic": "http://127.0.0.1:9940"}


def test_claude_code_gets_the_local_window(monkeypatch):
    monkeypatch.setattr(providers, "local_context_window", lambda pid, name, margin=0: 65536)
    env = claude_code.through_provider(DELTA, "k", "llamacpp/mistral5-nano-q4")
    assert env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"] == "65536"
    assert env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "16384"


def test_claude_code_keeps_its_defaults_for_a_remote_provider():
    env = claude_code.through_provider({"id": "openrouter", "anthropic": "https://openrouter.ai/api"}, "k", "m")
    assert "CLAUDE_CODE_MAX_CONTEXT_TOKENS" not in env


class _Reply:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


def test_an_ollama_model_has_its_own_window_capped_by_the_server(monkeypatch):
    monkeypatch.setattr(providers, "get", lambda pid: {"openai": "http://127.0.0.1:11434/v1"})
    shown = {"model_info": {"glm.context_length": 1048576}, "parameters": "temperature 0.2"}
    monkeypatch.setattr(providers.urllib.request, "urlopen", lambda *a, **k: _Reply(json.dumps(shown).encode()))
    assert providers.local_context_window("ollama", "m") == providers.OLLAMA_CONTEXT
    shown["parameters"] = "num_ctx                        524288"
    assert providers.local_context_window("ollama", "m") == 524288
