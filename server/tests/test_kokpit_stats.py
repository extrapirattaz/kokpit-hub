"""Stats mode: the relay that times a local model (meter.py), and what the pages are told of it (kokpit_stats.py)."""
from __future__ import annotations

import http.client
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from maxxing import config, kokpit_stats, meter, providers

ASK = {"model": "m", "stream": True, "max_tokens": 9, "temperature": 0.5, "messages": [{"role": "user", "content": "secret words"}],
       "tools": [{}]}


def _sse(*events: dict) -> list[bytes]:
    return [*(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events), b"data: [DONE]\n\n"]


def _say(text: str, **more) -> dict:
    return {"choices": [{"delta": {"content": text}, **more}]}


@pytest.fixture
def engine():
    """A model server that answers `.chunks`, chunked, and says when its client left before the end."""
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        chunks: list[bytes] = []
        kind, pause, status = "text/event-stream", 0.02, 200
        asked: list[tuple] = []
        left = threading.Event()

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            H.asked.append((self.path, dict(self.headers), body))
            self.send_response(H.status)
            self.send_header("Content-Type", H.kind)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                for c in H.chunks:
                    time.sleep(H.pause)
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(c), c))
                self.wfile.write(b"0\r\n\r\n")
            except OSError:
                H.left.set()

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass
    H.asked, H.left = [], threading.Event()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    H.base = f"http://127.0.0.1:{srv.server_port}"
    yield H
    srv.shutdown()


@pytest.fixture
def on(mx, monkeypatch):
    monkeypatch.setattr(kokpit_stats, "_relays", {})
    monkeypatch.setattr(kokpit_stats, "_kept", {})
    for k in (kokpit_stats.ENV, kokpit_stats.LAST):
        monkeypatch.delenv(k, raising=False)
    config.update_config(stats_mode=True)
    yield
    for _, p in kokpit_stats._relays.values():
        p.kill()
        p.wait()


def _post(at: str, path: str, body: dict) -> tuple[int, bytes]:
    host, _, prefix = at.removeprefix("http://").partition("/")
    c = http.client.HTTPConnection(host, timeout=10)
    c.request("POST", f"/{prefix}{path}", json.dumps(body), {"Content-Type": "application/json", "Accept-Encoding": "gzip"})
    r = c.getresponse()
    return r.status, r.read()


def _figures(key: str, ready=lambda d: d.get("calls") and not d["live"]) -> dict:
    for _ in range(60):
        d = config.read_json(kokpit_stats._file(key), None) or {}
        if d and ready(d):
            return d
        time.sleep(0.1)
    raise AssertionError(d)


def test_a_call_is_relayed_as_it_is_and_timed(on, engine):
    engine.chunks = _sse(_say("Hel"), _say("lo"), _say("", finish_reason="stop"),
                         {"choices": [], "usage": {"prompt_tokens": 40, "completion_tokens": 30,
                                                   "prompt_tokens_details": {"cached_tokens": 32}}})
    at = kokpit_stats.through(engine.base, "s1")
    assert at != engine.base
    status, body = _post(at, "/v1/chat/completions", ASK)
    assert status == 200 and body == b"".join(engine.chunks)
    path, headers, asked = engine.asked[0]
    assert path == "/v1/chat/completions" and json.loads(asked) == ASK and headers["Accept-Encoding"] == "identity"
    d = _figures("s1")
    call = d["calls"][0]
    assert (call["model"], call["in"], call["out"], call["cached"], call["exact"], call["stop"]) == ("m", 40, 30, 32, True, "stop")
    assert (call["messages"], call["tools"], call["max_tokens"], call["temperature"]) == (1, 1, 9, 0.5)
    assert call["ttft_ms"] >= 15 and call["gen_ms"] >= 10 and call["ms"] >= call["ttft_ms"] + call["gen_ms"]
    assert d["total"]["calls"] == 1 and d["total"]["out"] == 30
    raw = kokpit_stats._file("s1").read_text()
    assert "secret" not in raw and "Hel" not in raw                      # figures only
    assert kokpit_stats._file("s1").stat().st_mode & 0o777 == 0o600


def test_the_answer_being_written_is_seen_live(on, engine):
    engine.chunks, engine.pause = _sse(*[_say("word ") for _ in range(12)]), 0.15
    at = kokpit_stats.through(engine.base, "s1")
    t = threading.Thread(target=_post, args=(at, "/v1/chat/completions", ASK))
    t.start()
    live = _figures("s1", lambda d: d["live"] and d["live"][0]["out"] > 2)["live"][0]
    assert not live["exact"] and live["end"] is None and live["gen_ms"] > 0
    assert kokpit_stats.view("s1")["live"]
    t.join()


def test_a_client_that_leaves_stops_the_model(on, engine):
    engine.chunks, engine.pause = _sse(*[_say("word " * 50) for _ in range(200)]), 0.02
    host, _, key = kokpit_stats.through(engine.base, "s1").removeprefix("http://").partition("/")
    c = http.client.HTTPConnection(host, timeout=10)
    c.request("POST", f"/{key}/v1/chat/completions", json.dumps(ASK))
    c.getresponse().read(20)
    c.sock.close() if c.sock else None
    c.close()
    assert engine.left.wait(5)
    assert _figures("s1")["calls"][0]["stop"] == ""


def test_another_request_passes_without_figures(on, engine):
    host, _, key = kokpit_stats.through(engine.base, "s1").removeprefix("http://").partition("/")
    c = http.client.HTTPConnection(host, timeout=10)
    c.request("GET", f"/{key}/v1/models")
    assert c.getresponse().read() == b"ok"
    c.request("GET", "/../x/v1/models")                                    # a key that is no name: refused
    with pytest.raises((http.client.HTTPException, OSError)):
        c.getresponse()
    assert not kokpit_stats._file("s1").exists()


def test_a_server_that_is_off_answers_502(on):
    at = kokpit_stats.through("http://127.0.0.1:9", "s1")
    assert _post(at, "/v1/chat/completions", ASK)[0] == 502


ANTHROPIC = [{"type": "message_start", "message": {"usage": {"input_tokens": 5, "cache_read_input_tokens": 20, "output_tokens": 1}}},
             {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "hm"}},
             {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "yes"}},
             {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 7}}]
RESPONSES = [{"type": "response.output_text.delta", "delta": "yes, h"},
             {"type": "response.completed", "response": {"status": "completed", "usage": {
                 "input_tokens": 25, "output_tokens": 7, "input_tokens_details": {"cached_tokens": 20}}}}]
OLLAMA = [{"message": {"content": "yes"}, "done": False}, {"message": {"content": "hm"}, "done": False},
          {"message": {"content": ""}, "done": True, "done_reason": "stop", "prompt_eval_count": 25, "eval_count": 7}]


@pytest.mark.parametrize("route, events, cached, stop", [
    ("/v1/messages", ANTHROPIC, 20, "end_turn"), ("/v1/responses", RESPONSES, 20, "completed"), ("/api/chat", OLLAMA, 0, "stop")])
def test_every_protocol_gives_the_same_figures(route, events, cached, stop):
    c = meter.Call(route, json.dumps(ASK).encode(), {})
    c.answer(200, "application/x-ndjson" if events is OLLAMA else "text/event-stream")
    raw = b"".join(json.dumps(e).encode() + b"\n" if events is OLLAMA else b"event: x\r\ndata: " + json.dumps(e).encode() + b"\r\n\r\n"
                   for e in events)
    for i in range(0, len(raw), 7):                                      # cut anywhere
        c.feed(raw[i:i + 7])
    r = c.done()
    assert (r["in"], r["out"], r["cached"], r["exact"], r["stop"]) == (25, 7, cached, True, stop)
    assert r["chars"] >= 5


def test_an_answer_in_one_piece_has_no_first_word():
    c = meter.Call("/v1/chat/completions", b"{}", {})
    c.answer(200, "application/json")
    c.feed(json.dumps({"choices": [{"finish_reason": "stop"}], "usage": {"prompt_tokens": 3, "completion_tokens": 4}}).encode())
    r = c.done()
    assert (r["in"], r["out"], r["exact"], r["ttft_ms"], r["gen_ms"]) == (3, 4, True, None, 0)


def test_odd_input_never_breaks_a_call():
    for body in (b"", b"[]", b"\xff", b'{"messages": 3, "tools": "x", "temperature": "hot"}'):
        c = meter.Call("/v1/messages", body, {})
        c.answer(200, "text/event-stream")
        c.feed(b'data: {"choices": 3, "usage": [], "delta": 4}\n\ndata: [1]\n\ndata: {bad\n\n')
        c.feed(b"x" * (meter.LINE_MAX + 1))
        c.feed(b'data: {"choices": []}\n')
        assert c.done()["out"] == 0


def test_a_chunked_body_is_read_whatever_the_cuts():
    raw = b"5;x=1\r\nhello\r\n1\r\n!\r\n0\r\nTrailer: 1\r\n\r\n"
    for n in range(1, len(raw)):
        u = meter.Unchunk()
        assert b"".join(u.feed(raw[i:i + n]) for i in range(0, len(raw), n)) == b"hello!" and u.over


def test_off_nothing_changes(mx):
    assert kokpit_stats.through("http://127.0.0.1:1", "s1") == "http://127.0.0.1:1"
    assert kokpit_stats.measure("s1", "delta/m") == "" and kokpit_stats.ENV not in os.environ
    assert kokpit_stats.view("s1") == {"on": False}


def test_a_turn_gives_its_harness_the_relay(on):
    direct = providers.get("delta")["openai"]
    now = kokpit_stats.measure("s1", "delta/m")
    assert now.startswith("delta=http://127.0.0.1:") and now.endswith("/s1")
    assert providers.get("delta")["openai"] == now.removeprefix("delta=") + "/v1"
    kokpit_stats.direct()                                                # the next turn prepares with the server itself
    assert providers.get("delta")["openai"] == direct
    kokpit_stats._relays.clear()                                         # as after kokpit-core: only the address is left
    assert kokpit_stats.measure("s1", "delta/m") == now
    assert kokpit_stats.measure("s1", "delta/m", elsewhere=True) == ""
    assert kokpit_stats.measure("s1", "claude-opus") == "" and providers.get("delta")["openai"] == direct


def test_the_page_reads_and_forgets_the_figures(on, client):
    client.put("/api/settings", json={"stats_mode": True})
    cid = client.post("/api/kokpit/talk", json={"mode": "chat"}).json()["id"]
    assert client.get(f"/api/kokpit/talk/{cid}/stats").json()["calls"] == []
    f = kokpit_stats._file(cid)
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"at": time.time() - 60, "live": [{"out": 1}], "calls": [{"out": 2}] * 80, "total": {"calls": 80}}))
    d = client.get(f"/api/kokpit/talk/{cid}/stats").json()
    assert d["on"] and d["live"] == [] and len(d["calls"]) == kokpit_stats.SHOWN and d["total"]["calls"] == 80
    client.delete(f"/api/kokpit/talk/{cid}")
    assert not f.exists()
    assert client.get("/api/sessions/nope/stats").status_code == 404
