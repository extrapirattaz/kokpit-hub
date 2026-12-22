"""Kokpit's conversations: long threads, the advisers' tools, the actions they prepare, a person's folder."""
from __future__ import annotations

import asyncio
import json
import socket

import pytest

from maxxing import kokpit_access as access
from maxxing import kokpit_chat as chat
from maxxing import kokpit_context as context
from maxxing import kokpit_internet as net
from maxxing import kokpit_tools as tools

from test_kokpit_access import MODEL, _add, _ask, _device, _fresh_limiter  # noqa: F401
from test_local_models import SEEN, ollama  # noqa: F401


def _call(name: str, **args) -> dict:
    return {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {
        "name": name, "arguments": json.dumps(args)}}]}}]}


def _say(text: str) -> dict:
    return {"choices": [{"delta": {"content": text}}]}


@pytest.fixture
def model(monkeypatch):
    """A model that gives these answers, one per request; what it was asked is in `.asked`."""
    class Scripted:
        answers: list = []
        asked: list[dict] = []

    Scripted.answers, Scripted.asked = [], []

    async def events(client, base, body):
        Scripted.asked.append(json.loads(json.dumps(body)))
        answer = Scripted.answers.pop(0) if Scripted.answers else [_say("ok")]
        if isinstance(answer, int):
            raise chat._Refusal(answer)
        for event in answer:
            yield event
    monkeypatch.setattr(chat, "_events", events)
    monkeypatch.setattr(context, "window", lambda model: 0)
    return Scripted


def _fill(cid: str, turns: int, size: int) -> None:
    for n in range(turns):
        access.add_message(cid, "user", f"question {n} " + "q" * size, "", "Long")
        access.add_message(cid, "assistant", f"answer {n} " + "a" * size, MODEL)


def _owner_ask(client, cid, **more) -> list[dict]:
    r = client.post(f"/api/kokpit/talk/{cid}/messages", json={"text": "Hi", "model": MODEL, **more})
    assert r.status_code == 200, r.text
    return [json.loads(x) for x in r.text.splitlines()]


# ---- the thread ---------------------------------------------------------------------------------
def test_a_thread_that_fits_is_sent_whole(client, mx, ollama, model):
    m = _add(client, models=[MODEL], daily_tokens=0)
    c = _device(client, m["id"])
    cid = c.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    _fill(cid, 5, 1000)
    assert _ask(c, cid)[-1]["done"]
    body = model.asked[0]
    assert len(body["messages"]) == 12 and "tools" not in body           # system, 10 messages, the question


def test_a_long_thread_is_noted_once_and_nothing_is_lost(client, mx, ollama, model, monkeypatch):
    monkeypatch.setattr(context, "UNKNOWN_CHARS", 20_000)
    m = _add(client, models=[MODEL], daily_tokens=0)
    c = _device(client, m["id"])
    cid = c.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    _fill(cid, 20, 1000)
    model.answers = [[_say(f"NOTES-{n}")] for n in range(20)]
    lines = _ask(c, cid)
    assert lines[-1]["done"] and any("converting" in x for x in lines)
    last = model.asked[-1]
    assert "NOTES-0" in last["messages"][0]["content"] and "question 0" not in json.dumps(last["messages"][1:])
    assert last["messages"][1]["role"] == "user" and last["messages"][-1]["content"] == "Hi"
    assert {t["function"]["name"] for t in last["tools"]} == {"search_conversation", "read_conversation"}
    read = json.dumps([a["messages"] for a in model.asked[:-1]])
    kept = json.dumps(last["messages"][1:])
    assert all(f"question {n} " in read + kept for n in range(20))         # every message was read once
    assert len(access.thread(cid)) == 42                                    # and the thread itself is whole
    before = len(model.asked)
    model.answers = [[_say("again")]]
    assert not any("converting" in x for x in _ask(c, cid))
    assert len(model.asked) == before + 1                                   # the notes are used again


def test_the_room_left_by_the_notes_is_filled_word_for_word():
    thread = [{"id": n + 1, "role": "assistant" if n % 2 else "user", "content": f"{n} " + "x" * 1000} for n in range(101)]
    for upto in (100, 80, 70):                                              # everything noted, or all but the latest
        notes, older, kept = context.split(thread, {"text": "N" * 5000, "upto": upto}, 60_000)
        assert notes and not older and kept[-1] is thread[-1] and kept[0]["role"] == "user"
        assert len(kept) >= 20
        assert len(notes) + sum(len(m["content"]) for m in kept) <= 60_000
        assert all(m in kept for m in thread[upto:])
    starts = {context.split(thread[:n], {"text": "N", "upto": 80}, 60_000)[2][0]["id"] for n in range(81, 102, 2)}
    assert len(starts) <= 3                                                 # it moves by steps, not at every question


def test_notes_of_a_large_model_are_shortened_for_a_smaller_one(client, mx, ollama, model, monkeypatch):
    monkeypatch.setattr(context, "UNKNOWN_CHARS", 20_000)
    m = _add(client, models=[MODEL], daily_tokens=0)
    c = _device(client, m["id"])
    cid = c.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    _fill(cid, 20, 1000)
    ids = [x["id"] for x in access.thread(cid)]
    access.save_notes(cid, ids[-3], "OLDEST " + "n" * 30_000 + " LATEST", "a-large-model")
    model.answers = [[_say(f"PART-{n} " + "s" * 5000)] for n in range(4)]
    assert _ask(c, cid)[-1]["done"]
    system = model.asked[-1]["messages"][0]["content"]
    read = json.dumps([a["messages"][1]["content"] for a in model.asked[:-1]])
    assert "OLDEST" in read and "LATEST" in read and "PART-0" in system and "PART-3" in system
    assert sum(len(x["content"]) for x in model.asked[-1]["messages"]) < 20_000
    kept = access.notes(cid)
    assert kept["upto"] == ids[-3] and len(kept["text"]) <= 5_000


def test_picking_a_model_prepares_a_long_thread_only(client, mx, ollama, model, monkeypatch):
    m = _add(client, models=[MODEL], daily_tokens=0)
    c = _device(client, m["id"])
    cid = c.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    _fill(cid, 2, 100)

    def prepare():
        r = c.post(f"/kokpit/api/chats/{cid}/prepare", json={"model": MODEL})
        assert r.status_code == 200, r.text
        return [json.loads(x) for x in r.text.splitlines()]
    assert prepare() == [{"done": True, "tokens": 0}] and not model.asked
    _fill(cid, 25, 1000)
    lines = prepare()
    assert lines[0]["converting"] == [0, 1] and lines[-1]["done"]
    assert model.asked[0]["max_tokens"] == 1
    assert len(access.thread(cid)) == 54                                    # nothing written in the conversation
    assert c.post(f"/kokpit/api/chats/{cid}/prepare", json={"model": "other"}).status_code == 403


def test_the_older_messages_can_be_found(mx):
    messages = [{"n": 1, "role": "user", "content": "Le médecin s'appelle Dr Novák", "created": 0},
                {"n": 2, "role": "assistant", "content": "Bien noté", "created": 0}]
    run = lambda name, **a: asyncio.run(tools.run(name, json.dumps(a), {"search_conversation", "read_conversation"}, messages, []))[0]
    assert "Novák" in run("search_conversation", words="medecin novak")      # accents and case do not matter
    assert "Bien noté" in run("read_conversation", first="2")
    assert run("read_conversation", first="x").startswith("Failed")
    assert run("web_search", query="x") == "Failed: Unknown tool"            # not offered here


# ---- the advisers' tools ------------------------------------------------------------------------
def test_an_adviser_searches_then_answers(client, mx, ollama, model, monkeypatch):
    monkeypatch.setattr(net, "search", lambda q: f"RESULT for {q}")
    cid = client.post("/api/kokpit/talk", json={"mode": "advisers", "adviser": "models"}).json()["id"]
    model.answers = [[_call("web_search", query="qwen4 benchmark")], [_say("Here is my advice")]]
    lines = _owner_ask(client, cid)
    assert [x["tool"] for x in lines if "tool" in x] == ["web_search"] and lines[-1]["done"]
    first, second = model.asked
    assert "never answer from memory" in first["messages"][0]["content"] and MODEL in first["messages"][0]["content"]
    assert second["messages"][-1] == {"role": "tool", "tool_call_id": "c1", "content": "RESULT for qwen4 benchmark"}
    assert access.thread(cid)[-1]["content"] == "Here is my advice"
    assert "prepare_conversation" not in json.dumps(first["tools"])           # the owner did not allow it


def test_a_model_without_tools_still_answers(client, mx, ollama, model):
    cid = client.post("/api/kokpit/talk", json={"mode": "advisers", "adviser": "ideas"}).json()["id"]
    model.answers = [400, [_say("No Internet here")]]
    lines = _owner_ask(client, cid)
    assert lines[-1]["done"] and "tools" not in model.asked[1]
    assert chat.NO_TOOLS in model.asked[1]["messages"][0]["content"]


def test_an_empty_answer_is_said(client, mx, ollama, model):
    cid = client.post("/api/kokpit/talk", json={"mode": "chat"}).json()["id"]
    model.answers = [[]]
    assert _owner_ask(client, cid)[-1]["error"] == "empty"


def test_the_tools_stop(client, mx, ollama, model, monkeypatch):
    monkeypatch.setattr(net, "search", lambda q: "x" * 50_000)
    cid = client.post("/api/kokpit/talk", json={"mode": "advisers", "adviser": "ideas"}).json()["id"]
    model.answers = [[_call("web_search", query="x")] for _ in range(30)]
    assert _owner_ask(client, cid)[-1]["error"] == "empty"
    assert len(model.asked) <= chat.ROUNDS + 1 and model.asked[-1]["tool_choice"] == "none"
    given = sum(len(x["content"]) for x in model.asked[-1]["messages"] if x["role"] == "tool")
    assert given <= context.UNKNOWN_CHARS // context.LOOKUPS + 500


def test_control_prepares_and_never_sends(client, mx, ollama, model):
    cid = client.post("/api/kokpit/talk", json={"mode": "advisers", "adviser": "models"}).json()["id"]
    model.answers = [[_call("prepare_conversation", mode="chat", model="invented:1b", message="Write it")],
                     [_call("prepare_conversation", mode="chat", model=MODEL, message="Write it")], [_say("Press Send")]]
    lines = _owner_ask(client, cid, control=True)
    assert [x["action"] for x in lines if "action" in x] == [
        {"do": "conversation", "mode": "chat", "model": MODEL, "harness": "", "message": "Write it"}]
    assert "Unknown model" in model.asked[1]["messages"][-1]["content"]
    assert len(client.get("/api/kokpit/talk").json()["chats"]) == 1


def test_a_member_has_no_control(client, mx, ollama, model):
    m = _add(client, models=[MODEL], features=["advisers"])
    c = _device(client, m["id"])
    cid = c.post("/kokpit/api/chats", json={"mode": "advisers", "adviser": "models"}).json()["id"]
    model.answers = [[_call("open_screen", screen="people")], [_say("no")]]
    lines = _ask(c, cid, control=True)
    assert not any("action" in x for x in lines) and "open_screen" not in json.dumps(model.asked[0]["tools"])
    assert model.asked[1]["messages"][-1]["content"] == "Failed: Unknown tool"


@pytest.mark.parametrize("address", ["127.0.0.1", "192.168.1.10", "10.0.0.1", "169.254.169.254", "::1"])
def test_only_public_pages(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (address, 443))])
    with pytest.raises(PermissionError):
        net.fetch("https://example.com/")
    for url in ("file:///etc/passwd", "http://user:pw@example.com/", "http://example.com:11434/"):
        with pytest.raises(PermissionError):
            net.fetch(url)


def test_reading_search_results():
    page = ("<a rel=\"nofollow\" href=\"//duckduckgo.com/l/?uddg=https%3A%2F%2Fqwen.ai%2Fblog\" class='result-link'>Qwen <b>4</b></a>"
            "<td class='result-snippet'>Its scores</td><a href=\"https://duckduckgo.com/y.js?ad=1\" class='result-link'>Ad</a>")
    assert net.web_rows(page) == [("Qwen 4", "https://qwen.ai/blog", "Its scores")]
    assert net.page_text("<p>One</p><script>bad()</script><p>Two</p>") == "One\nTwo"


# ---- the models of Chat -------------------------------------------------------------------------
def test_files_nobody_serves_are_not_offered(mx, monkeypatch):
    async def discover():
        one = {"kind": "text", "loaded": False, "base": "http://127.0.0.1:1"}
        return {"servers": [], "models": [{**one, "id": "qwen", "server": "ollama"},
                                          {**one, "id": "hf/a/b", "server": chat.lm.DISK, "base": ""}]}
    monkeypatch.setattr(chat.lm, "enabled", lambda: True)
    monkeypatch.setattr(chat.lm, "discover", discover)
    assert [m["id"] for m in asyncio.run(chat.text_models())] == ["qwen"]


def test_each_model_once():
    ids = ["qwen3:8b", "vllm/q4-fp8", "sglang/q4-fp8", "sglang/q4-fp8-max", "llamacpp/nano-q4", "llamacpp/nano-q4-1m",
           "hf.co/org/model:Q4"]
    got = {m["name"]: m["id"] for m in chat.one_per_model([{"id": i} for i in ids])}
    assert got == {"qwen3:8b": "qwen3:8b", "q4-fp8": "sglang/q4-fp8-max", "nano-q4": "llamacpp/nano-q4-1m",
                   "hf.co/org/model:Q4": "hf.co/org/model:Q4"}


# ---- a person's folder --------------------------------------------------------------------------
def test_a_person_folder_keeps_everything(client, mx, ollama, model, tmp_path):
    m = _add(client, models=[MODEL], daily_tokens=0)
    c = _device(client, m["id"])
    cid = c.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    _ask(c, cid, "Sans dossier")
    folder = tmp_path / "chat papa"
    assert not folder.exists()
    access.set_folder(m["id"], str(folder))
    _ask(c, cid, "Bonjour")
    data = json.loads(next(folder.glob("*.json")).read_text())
    assert [x["content"] for x in data["messages"]] == ["Sans dossier", "ok", "Bonjour", "ok"]
    assert "Bonjour" in next(folder.glob("*.md")).read_text()
    assert folder.stat().st_mode & 0o777 == 0o700 and next(folder.glob("*.json")).stat().st_mode & 0o777 == 0o600
