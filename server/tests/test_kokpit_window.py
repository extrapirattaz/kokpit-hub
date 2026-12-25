"""How far a conversation goes with a model before it is summarized, chosen model by model (kokpit_window.py)."""
import pytest

from maxxing import config, kokpit_context, kokpit_window as kw, providers
from maxxing.engines import claude_code

pytestmark = pytest.mark.usefixtures("mx")        # its own settings: the tests write them


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(providers, "served_window", lambda pid, name: 262144)


def test_one_name_per_model():
    assert kw.ref_of("gemma4:e4b") == kw.ref_of("ollama/gemma4:e4b") == "ollama/gemma4:e4b"
    assert kw.ref_of("sglang/qwen4") == kw.ref_of("delta/sglang/qwen4") == "delta/sglang/qwen4"


@pytest.mark.parametrize("window, at", [(65_536, 49_152), (131_072, 104_858), (262_144, 209_716), (1_048_576, 300_000)])
def test_without_a_choice_a_fifth_of_the_window_is_kept(monkeypatch, window, at):
    monkeypatch.setattr(providers, "served_window", lambda pid, name: window)
    config.update_config(auto_compact_tokens=300_000)
    assert kw.threshold("ollama/m") == kw.view("m", config.load_config())["at"] == at
    told = providers.local_context_window("ollama", "m")
    assert at + 16_384 <= told <= window                                 # the harness has room for its answer
    assert kokpit_context.window("m") == window                          # Chat sends all that fits


def test_the_general_setting_turns_it_off_and_has_a_floor(window):
    from maxxing.sessions import runner
    assert kw.GENERAL_MIN == runner.AUTO_COMPACT_MIN
    config.update_config(auto_compact_tokens=0)
    assert kw.threshold("ollama/m") is None and providers.local_context_window("ollama", "m") == 262144


def test_a_cloud_model_never_asks_the_local_servers(monkeypatch):
    monkeypatch.setattr(providers, "served_window", lambda *a: pytest.fail("asked"))
    assert kw.threshold("claude-opus") is None and kw.threshold("openrouter/x/y") is None


def test_a_model_whose_window_is_not_known_follows_the_general_setting(monkeypatch):
    monkeypatch.setattr(providers, "served_window", lambda pid, name: None)
    assert kw.threshold("ollama/m") is None


def test_a_number_of_tokens_reaches_the_harness_and_chat(window):
    kw.choose("m", 64_000)
    assert kw.threshold("ollama/m") == 64_000
    assert providers.local_context_window("ollama", "m") == 64_000 + kw.ANSWER
    assert kokpit_context.window("m") == 64_000 + kw.ANSWER
    assert kokpit_context.window("m", served=True) == 262144
    assert kw.threshold("ollama/other") != 64_000
    kw.choose("ollama/m", None)
    assert kw.threshold("ollama/m") == kw.threshold("ollama/other")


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
    config.update_config(auto_compact_tokens=300_000)
    assert kw.choice("m") is None and kw.threshold("ollama/m") == 209_716


def test_the_chosen_ceiling_replaces_the_general_one():
    assert kokpit_context.room(1_000_000, 8192, 0) == kokpit_context.MOST_CHARS
    assert kokpit_context.room(1_000_000, 8192, 0, chosen=True) > kokpit_context.MOST_CHARS


def test_the_page_reads_and_writes_it(client, window):
    r = client.put("/api/kokpit/context", json={"model": "m", "at": 64000})
    assert r.status_code == 200 and r.json()["at"] == 64000 and r.json()["window"] == 262144
    assert client.get("/api/kokpit/context", params={"model": "ollama/m"}).json()["choice"] == 64000
    assert client.put("/api/kokpit/context", json={"model": "m", "at": 5}).status_code == 422
    assert client.put("/api/kokpit/context", json={"model": "m", "at": None}).json()["choice"] is None


@pytest.mark.parametrize("engine_window,used,summarized", [
    (258_400, 188_000, False), (258_400, 189_000, True),    # Codex caps the model: before its end, not never
    (429_384, 399_000, False), (429_384, 401_000, True), (400_000, 399_000, False)])
def test_an_engine_that_caps_the_model_is_summarized_before_its_own_end(monkeypatch, engine_window, used, summarized):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from maxxing.sessions import runner, store
    meta: dict = {}
    monkeypatch.setattr(kw, "threshold", lambda model: 400_000)
    monkeypatch.setattr(store, "edit", lambda sid: nullcontext(meta))
    me = SimpleNamespace(sid="x", note=lambda text: None)
    a = SimpleNamespace(stopped=False, context_tokens=used, result={"context_window": engine_window}, real_model="m")
    runner.Runner._auto_compact(me, {"kind": "user"}, a, None, {"auto_compact_tokens": 400_000}, "delta/m")
    assert bool(meta.get("queue")) is summarized
