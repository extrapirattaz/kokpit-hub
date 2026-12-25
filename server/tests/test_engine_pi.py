"""Pi (engines/pi.py) and DeepSeek Harness on this server's local models: what each one is given."""
from __future__ import annotations

import json

from maxxing import providers
from maxxing.engines import deepseek_harness as dsh, helper, pi


def test_a_local_model_reaches_pi_with_its_address_its_window_and_no_key_in_the_file(mx, monkeypatch):
    monkeypatch.setattr(providers, "local_context_window", lambda pid, name: 589_824)
    p = pi.models_json("delta/sglang/qwen4-official-fp8-max")["providers"]["harness"]
    assert p["baseUrl"] == providers.get("delta")["openai"] and p["apiKey"] == "$KOKPIT_DELTA_KEY"
    assert p["models"] == [{"id": "sglang/qwen4-official-fp8-max", "contextWindow": 589_824, "maxTokens": 32768}]
    assert pi.models_json("nobody/x") == {"providers": {}}


def test_pi_retried_error_does_not_fail_the_turn_and_a_final_one_does(mx, monkeypatch):
    said = []
    monkeypatch.setattr(helper, "emit", said.append)
    t = pi.Turn.__new__(pi.Turn)
    t.model, t.interrupted, t.errors, t.usage, t.text = "ollama/x", False, [], helper.contract.usage(), ""
    t.budget, t.cost, t.over_budget, t.finished = None, 0.0, False, False
    bad = {"type": "message_end", "message": {"role": "assistant", "content": [], "stopReason": "error", "errorMessage": "down"}}
    t.on(bad)
    t.on({"type": "auto_retry_start"})
    assert t.errors == []
    t.on(bad)
    t.on({"type": "agent_settled", "aborted": False})
    assert t.finished and t.errors == ["down"] and said[-1]["error"] == "pi"


def test_deepseek_harness_runs_the_local_models_with_their_window(mx, monkeypatch):
    monkeypatch.setattr(providers, "local_context_window", lambda pid, name: 100_000)
    assert set(providers.LOCAL_PROVIDER_IDS) <= set(dsh.PROVIDERS)
    text = dsh.patch("delta/sglang/qwen4-official-fp8-max")
    assert json.dumps(providers.get("delta")["openai"]) in text and "apiKeyEnv: KOKPIT_DELTA_KEY" in text
    assert "contextWindow: 100000" in text
    assert "contextWindow" not in dsh.patch("openrouter/deepseek/deepseek-v4.1-flash")


def test_a_tool_that_says_no_window_shows_the_one_it_was_given(mx, monkeypatch):
    monkeypatch.setattr(providers, "local_context_window", lambda pid, name: 416_384)
    t = pi.Turn.__new__(pi.Turn)
    for model, want in (("delta/sglang/qwen4", 416_384), ("openrouter/openai/gpt-4.1-mini", None)):
        t.model = model
        assert t.told() == want


def test_the_hub_offers_pi_and_deepseek_harness():
    from maxxing.api import engines
    assert {"pi", "deepseek-harness"} <= set(engines.KOKPIT_HARNESSES)


def test_no_cloud_model_nor_key_reaches_pi_or_deepseek_harness(mx):
    from maxxing import config, engines
    config.update_config(default_model="ollama/qwen3-coder:30b")
    cfg = config.load_config()
    for eid, mod in (("pi", pi), ("deepseek-harness", dsh)):
        for ref in ("", mod.DEFAULT_MODEL, "openrouter/openai/gpt-5", "claude-opus-4-5"):
            assert engines.resolve_model(eid, ref, cfg) == "ollama/qwen3-coder:30b", (eid, ref)
        assert mod.model_setting(cfg) == "ollama/qwen3-coder:30b" and "key" not in mod.info(cfg, set())["needs"]
    assert list(pi.models_json("ollama/x")["providers"]) == ["harness"]          # the turn's own route, no other
    assert dsh.patch("ollama/x").count("apiKeyEnv") == 1 and "OLLAMA_API_KEY" in dsh.patch("ollama/x")


def test_a_turn_loads_oppi_and_only_oppi_and_a_short_call_has_no_tools(mx):
    from types import SimpleNamespace as N
    run = N(eng=pi, tid="t-9", model="ollama/x", cwd=str(mx["tmp"]))
    t = pi.Turn.__new__(pi.Turn)
    t.run, t.model, t.thread, t.spec = run, "ollama/x", "", N(only_kinds=None)
    a = t.argv("pi")
    assert "--no-extensions" in a and a.count("--extension") == 1 and a[a.index("--extension") + 1].endswith("/oppi.ts")
    t.spec = N(only_kinds=[])
    assert "--extension" not in t.argv("pi") and "--no-tools" in t.argv("pi")
    assert "You are oppi" in pi.OPPI.read_text()
