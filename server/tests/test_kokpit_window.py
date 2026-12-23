"""How far a conversation goes with a model before it is summarized, chosen model by model (kokpit_window.py)."""
import pytest

from maxxing import config, kokpit_context, kokpit_window as kw, providers
from maxxing.engines import claude_code


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(providers, "served_window", lambda pid, name: 262144)


def test_one_name_per_model():
    assert kw.ref_of("gemma4:e4b") == kw.ref_of("ollama/gemma4:e4b") == "ollama/gemma4:e4b"
    assert kw.ref_of("sglang/qwen4") == kw.ref_of("delta/sglang/qwen4") == "delta/sglang/qwen4"


def test_without_a_choice_nothing_changes(window):
    assert kw.threshold("ollama/m") is None
    assert providers.local_context_window("ollama", "m") == 262144


def test_a_number_of_tokens_reaches_the_harness_and_chat(window):
    kw.choose("m", 64_000)
    assert kw.threshold("ollama/m") == 64_000
    assert providers.local_context_window("ollama", "m") == 64_000 + kw.ANSWER
    assert kokpit_context.window("m") == 64_000 + kw.ANSWER
    assert kokpit_context.window("m", served=True) == 262144
    assert providers.local_context_window("ollama", "other") == 262144
    kw.choose("ollama/m", None)
    assert kw.threshold("m") is None


@pytest.mark.parametrize("n", [16_000, 32_000, 64_000, 200_000])
def test_a_harness_summarizes_at_the_chosen_number(window, n):
    kw.choose("m", n)
    told = providers.local_context_window("ollama", "m")
    assert abs(told - min(16_384, told // 4) - n) <= 2                   # OpenCode, Vibe, Copilot
    env = claude_code.through_provider({"id": "ollama", "local": True, "anthropic": "http://127.0.0.1:1"}, "k", "m")
    at = int(env["CLAUDE_CODE_MAX_CONTEXT_TOKENS"]) - int(env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"]) - claude_code.LOCAL_MARGIN
    assert abs(at - n) <= 2


def test_the_maximum_keeps_room_for_the_answer(window):
    kw.choose("m", "max")
    assert kw.threshold("m") == 262144 - kw.ANSWER
    assert providers.local_context_window("ollama", "m") == 262144


def test_more_than_the_model_takes_is_its_maximum(window):
    kw.choose("m", 1_000_000)
    assert kw.threshold("m") == 262144 - kw.ANSWER
    assert providers.local_context_window("ollama", "m") == 262144


@pytest.mark.parametrize("bad", [0, -5, 1000, 10**9, True, "all", 64000.5])
def test_a_wrong_value_is_refused(bad):
    with pytest.raises(ValueError):
        kw.choose("m", bad)


@pytest.mark.parametrize("kept", ["x", [1], {"ollama/m": "x"}, {"ollama/m": True}])
def test_a_hand_edited_setting_never_stops_a_turn(window, kept):
    config.replace_config(model_context=kept)
    assert kw.threshold("m") is None


def test_the_chosen_ceiling_replaces_the_general_one():
    assert kokpit_context.room(1_000_000, 8192, 0) == kokpit_context.MOST_CHARS
    assert kokpit_context.room(1_000_000, 8192, 0, chosen=True) > kokpit_context.MOST_CHARS


def test_the_page_reads_and_writes_it(client, window):
    r = client.put("/api/kokpit/context", json={"model": "m", "at": 64000})
    assert r.status_code == 200 and r.json()["at"] == 64000 and r.json()["window"] == 262144
    assert client.get("/api/kokpit/context", params={"model": "ollama/m"}).json()["choice"] == 64000
    assert client.put("/api/kokpit/context", json={"model": "m", "at": 5}).status_code == 422
    assert client.put("/api/kokpit/context", json={"model": "m", "at": None}).json()["choice"] is None
