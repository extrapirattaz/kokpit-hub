"""Members: what they may reach, what they are refused, and that their token is worth nothing on Harness's own routes."""
from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient

from maxxing import kokpit_access as access

from test_local_models import SEEN, ollama  # noqa: F401  (the fake model server, a fixture)

MODEL = "llama3.2:3b"
H = {"X-Kokpit": "1"}


@pytest.fixture(autouse=True)
def _fresh_limiter(mx):
    from maxxing import config
    from maxxing.api import kokpit
    kokpit._bad_codes.clear()
    config.save_config({**config.load_config(), "local_models_feature": True})


def _add(owner, name="Sam", **changes) -> dict:
    m = owner.post("/api/kokpit/members", json={"name": name}).json()
    if changes:
        r = owner.patch(f"/api/kokpit/members/{m['id']}", json=changes)
        assert r.status_code == 200, r.text
        m = r.json()
    return m


def _device(owner, mid) -> TestClient:
    code = owner.post(f"/api/kokpit/members/{mid}/code").json()["code"]
    c = TestClient(owner.app)
    r = c.post("/kokpit/api/pair", json={"code": code, "name": "Phone"}, headers=H)
    assert r.status_code == 200, r.text
    c.headers.update(H)
    return c


def _ask(c, cid, text="Hi", model=MODEL, **more) -> list[dict]:
    r = c.post(f"/kokpit/api/chats/{cid}/messages", json={"text": text, "model": model, **more})
    assert r.status_code == 200, r.text
    return [json.loads(line) for line in r.text.splitlines()]


def test_a_member_token_is_worth_nothing_on_harness(client, mx, ollama):
    token = _device(client, _add(client)["id"]).cookies.get("kk_device")
    anonymous, member = TestClient(client.app), TestClient(client.app)
    member.cookies.set("kk_device", token)
    member.cookies.set("mx_session", token)
    member.headers.update({"X-Maxxing": "1", **H})
    anonymous.headers.update({"X-Maxxing": "1"})
    checked = 0
    for path, item in client.app.openapi()["paths"].items():          # every route Harness declares
        if not path.startswith("/api/") or path == "/api/stream":
            continue
        url = re.sub(r"\{[^}]+\}", "x", path)
        for method in sorted(set(item) & {"get", "post", "put", "patch", "delete"}):
            a, b = anonymous.request(method, url), member.request(method, url)
            assert b.status_code == a.status_code, f"{method} {path}: {a.status_code} -> {b.status_code}"
            checked += 1
    assert checked > 100
    assert member.get("/api/kokpit").status_code == 401
    assert member.get("/api/sessions").status_code == 401
    assert member.get("/api/stream").status_code == 401


def test_pairing_codes(client, mx):
    mid = _add(client)["id"]
    code = client.post(f"/api/kokpit/members/{mid}/code").json()["code"]
    c = TestClient(client.app)
    assert c.post("/kokpit/api/pair", json={"code": code}).status_code == 403          # no CSRF header
    assert c.post("/kokpit/api/pair", json={"code": "AAAAA-AAAAA"}, headers=H).status_code == 401
    assert c.post("/kokpit/api/pair", json={"code": code.lower()}, headers=H).status_code == 200
    assert TestClient(client.app).post("/kokpit/api/pair", json={"code": code}, headers=H).status_code == 401
    for _ in range(8):
        c.post("/kokpit/api/pair", json={"code": "AAAAA-AAAAA"}, headers=H)
    good = client.post(f"/api/kokpit/members/{mid}/code").json()["code"]
    assert c.post("/kokpit/api/pair", json={"code": good}, headers=H).status_code == 429


def test_a_code_expires(client, mx, monkeypatch):
    mid = _add(client)["id"]
    monkeypatch.setattr(access, "CODE_TTL", -1)
    code = client.post(f"/api/kokpit/members/{mid}/code").json()["code"]
    assert TestClient(client.app).post("/kokpit/api/pair", json={"code": code}, headers=H).status_code == 401


def test_chat_with_an_allowed_model_only(client, mx, ollama):
    m = _add(client)
    c = _device(client, m["id"])
    cid = c.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    r = c.post(f"/kokpit/api/chats/{cid}/messages", json={"text": "Hi", "model": MODEL})
    assert r.status_code == 403 and not SEEN                       # no model is allowed to a new member
    client.patch(f"/api/kokpit/members/{m['id']}", json={"models": [MODEL]})
    assert [x["id"] for x in c.get("/kokpit/api/me").json()["models"]] == [MODEL]
    lines = _ask(c, cid, "Summarise this", documents=[{"name": "a.txt", "text": "DOC-TEXT"}])
    assert "".join(x.get("delta", "") for x in lines) == "Hello" and lines[-1]["done"]
    sent = SEEN[-1]["body"]
    assert sent["model"] == MODEL and "tools" not in sent and "DOC-TEXT" in sent["messages"][-1]["content"]
    assert sent["messages"][0]["role"] == "system"
    stored = c.get(f"/kokpit/api/chats/{cid}").json()
    assert [x["role"] for x in stored["messages"]] == ["user", "assistant"] and stored["title"] == "Summarise this"
    assert client.get("/api/kokpit").json()["members"][0]["used_today"] == lines[-1]["tokens"] > 0
    assert c.post(f"/kokpit/api/chats/{cid}/messages", json={"text": "Hi", "model": "other"}).status_code == 403


def test_daily_limit(client, mx, ollama):
    m = _add(client, models=None, daily_tokens=10)
    c = _device(client, m["id"])
    cid = c.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    assert _ask(c, cid)[-1]["done"]
    assert SEEN[-1]["body"]["max_tokens"] == 10
    r = c.post(f"/kokpit/api/chats/{cid}/messages", json={"text": "Again", "model": MODEL})
    assert r.status_code == 429 and r.json()["error"] == "limit"


def test_features_can_be_switched_off(client, mx, ollama):
    m = _add(client, models=None)
    c = _device(client, m["id"])
    assert c.post("/kokpit/api/chats", json={"mode": "code"}).status_code == 403
    assert c.post("/kokpit/api/chats", json={"mode": "advisers"}).status_code == 422
    assert c.post("/kokpit/api/chats", json={"mode": "advisers", "adviser": ["ideas"]}).status_code == 422
    client.patch(f"/api/kokpit/members/{m['id']}", json={"features": ["code", "advisers"]})
    code = c.post("/kokpit/api/chats", json={"mode": "code"}).json()["id"]
    adviser = c.post("/kokpit/api/chats", json={"mode": "advisers", "adviser": "writing"}).json()["id"]
    assert _ask(c, adviser)[-1]["done"] and "grade out of 10" in SEEN[-1]["body"]["messages"][0]["content"]
    client.patch(f"/api/kokpit/members/{m['id']}", json={"features": ["advisers"]})
    assert c.get(f"/kokpit/api/chats/{code}").status_code == 403
    assert [x["id"] for x in c.get("/kokpit/api/chats").json()] == [adviser]
    assert c.post(f"/kokpit/api/chats/{code}/messages", json={"text": "Hi", "model": MODEL}).status_code == 403


def test_pause_revoke_remove(client, mx):
    m = _add(client)
    c = _device(client, m["id"])
    client.patch(f"/api/kokpit/members/{m['id']}", json={"paused": True})
    assert c.get("/kokpit/api/me").json()["error"] == "paused"
    client.patch(f"/api/kokpit/members/{m['id']}", json={"paused": False})
    client.put("/api/kokpit/pause", json={"paused": True})
    assert c.get("/kokpit/api/me").status_code == 403
    client.put("/api/kokpit/pause", json={"paused": False})
    assert c.get("/kokpit/api/me").status_code == 200
    did = client.get("/api/kokpit").json()["members"][0]["devices"][0]["id"]
    assert client.delete(f"/api/kokpit/devices/{did}").status_code == 200
    assert c.get("/kokpit/api/me").status_code == 401
    other = _device(client, m["id"])
    client.delete(f"/api/kokpit/members/{m['id']}")
    assert other.get("/kokpit/api/me").status_code == 401
    assert client.get("/api/kokpit").json()["members"] == []


def test_members_do_not_see_each_other(client, mx, ollama):
    a, b = _add(client, "A", models=None), _add(client, "B", models=None)
    ca, cb = _device(client, a["id"]), _device(client, b["id"])
    cid = ca.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    assert cb.get("/kokpit/api/chats").json() == []
    assert cb.get(f"/kokpit/api/chats/{cid}").status_code == 404
    assert cb.delete(f"/kokpit/api/chats/{cid}").status_code == 404
    assert cb.post(f"/kokpit/api/chats/{cid}/messages", json={"text": "x", "model": MODEL}).status_code == 404
    assert ca.delete(f"/kokpit/api/chats/{cid}").status_code == 200 and ca.get("/kokpit/api/chats").json() == []


def test_bad_input_and_pages(client, mx):
    m = _add(client)
    c = _device(client, m["id"])
    for change in ({"features": ["root"]}, {"models": "all"}, {"daily_tokens": -1}, {"name": "  "}):
        assert client.patch(f"/api/kokpit/members/{m['id']}", json=change).status_code == 422, change
    client.patch(f"/api/kokpit/members/{m['id']}", json={"models": None})
    cid = c.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    big = {"text": "x", "model": MODEL, "documents": [{"name": "a", "text": "y" * 200_001}]}
    assert c.post(f"/kokpit/api/chats/{cid}/messages", json=big).status_code == 413
    assert c.post(f"/kokpit/api/chats/{cid}/messages", content=b"[" * 3_000_000).status_code == 413
    assert c.post("/kokpit/api/chats", content=b"[" * 4000).status_code == 422
    r = c.get("/kokpit/")
    assert r.status_code == 200 and "default-src 'self'" in r.headers["content-security-policy"]
    for name in ("member.js", "admin.js", "style.css", "manifest.webmanifest", "icon.svg"):
        assert c.get(f"/kokpit/static/{name}").status_code == 200, name
    assert "sqlite3" not in c.get("/kokpit/static/..%2Fkokpit_access.py").text


def test_stopping_is_not_free_and_reasoning_counts(client, mx, ollama):
    """The prompt is charged once it left, even when the member stops before the first word."""
    import asyncio

    from maxxing import kokpit_chat as chat
    m = _add(client, models=[MODEL])
    cid = access.new_chat(m["id"], "chat")["id"]

    async def stop_early():
        stream = chat.answer(m["id"], cid, "x" * 4000, "t", MODEL, lambda: {**m, "used_today": 0})
        await stream.__anext__()
        await stream.aclose()
    asyncio.run(stop_early())
    assert client.get("/api/kokpit").json()["members"][0]["used_today"] >= 1000


def test_only_local_models(client, mx, ollama, monkeypatch):
    from maxxing import config
    from maxxing import kokpit_chat as chat
    from maxxing import local_models as lm
    found = {"servers": [{"base": "http://paid", "added": True}], "models": [
        {"id": "a:7b", "base": "http://x", "kind": "text", "server": "ollama"},
        {"id": "big:120b-cloud", "base": "http://x", "kind": "text", "server": "ollama"},
        {"id": "kimi:cloud", "base": "http://x", "kind": "text", "server": "ollama"},
        {"id": "paid-model", "base": "http://paid", "kind": "text", "server": "openai"}]}

    async def discover(fresh=False):
        return found
    monkeypatch.setattr(lm, "discover", discover)
    ids = lambda member: [x["id"] for x in __import__("asyncio").run(chat.models_of(member))]
    assert ids({"models": None}) == ["a:7b"]
    assert ids({"models": ["paid-model", "kimi:cloud"]}) == ["paid-model"]
    where = {m["id"]: m["machine"] for m in __import__("asyncio").run(chat.text_models())}
    assert where == {"a:7b": "here", "paid-model": "paid"}        # each model says the machine it runs on
    config.save_config({**config.load_config(), "local_models_feature": False})
    assert ids({"models": None}) == []


def test_storage_cap(client, mx, ollama, monkeypatch):
    m = _add(client, models=[MODEL])
    c = _device(client, m["id"])
    cid = c.post("/kokpit/api/chats", json={"mode": "chat"}).json()["id"]
    monkeypatch.setattr(access, "MAX_STORED", 10)
    assert _ask(c, cid, "x" * 20)[-1]["error"] == "full" and not SEEN


def test_nickname_priority_hours_and_minutes(client, mx):
    m = _add(client, priority=1, hours="20:00-07:00", daily_minutes=30, name="Petit Sam")
    assert (m["name"], m["priority"], m["hours"], m["daily_minutes"]) == ("Petit Sam", 1, "20:00-07:00", 30)
    for bad in ({"priority": 0}, {"priority": 6}, {"priority": True}, {"hours": "8:00-21:00"}, {"hours": "08:00-08:00"},
                {"hours": "24:00-07:00"}, {"hours": None}, {"daily_minutes": -1}, {"daily_minutes": 1441}):
        assert client.patch(f"/api/kokpit/members/{m['id']}", json=bad).status_code == 422, bad
    assert client.patch(f"/api/kokpit/members/{m['id']}", json={"hours": ""}).json()["hours"] == ""


def test_in_hours_across_midnight():
    assert access.in_hours("", "03:00")
    assert access.in_hours("08:00-21:00", "08:00") and not access.in_hours("08:00-21:00", "21:00")
    assert access.in_hours("20:00-07:00", "23:59") and access.in_hours("20:00-07:00", "06:59")
    assert not access.in_hours("20:00-07:00", "12:00")


def test_outside_hours_is_refused(client, mx, monkeypatch):
    m = _add(client, hours="08:00-09:00")
    c = _device(client, m["id"])
    monkeypatch.setattr(access, "_clock", lambda when: "08:30")
    assert c.get("/kokpit/api/me").status_code == 200
    monkeypatch.setattr(access, "_clock", lambda when: "22:00")
    r = c.get("/kokpit/api/me")
    assert r.status_code == 403 and r.json()["error"] == "outside_hours"


def test_minutes_a_day(client, mx, monkeypatch):
    m = _add(client, daily_minutes=2)
    c = _device(client, m["id"])
    now = [1_800_000_000.0]
    import time, types
    # only the members' clock moves: the owner's sign-in keeps the real one
    monkeypatch.setattr(access, "time", types.SimpleNamespace(time=lambda: now[0], strftime=time.strftime,
                                                              localtime=time.localtime))
    assert c.get("/kokpit/api/ping").json() == {"minutes_today": 1, "daily_minutes": 2}
    assert c.get("/kokpit/api/ping").json()["minutes_today"] == 1          # the same minute counts once
    now[0] += 60
    assert c.get("/kokpit/api/ping").json()["minutes_today"] == 2
    assert c.get("/kokpit/api/ping").status_code == 200                    # still inside the last minute
    now[0] += 60
    r = c.get("/kokpit/api/ping")
    assert r.status_code == 429 and r.json()["error"] == "time_limit"
    listed = client.get("/api/kokpit").json()["members"][0]
    assert listed["minutes_today"] == 2 and listed["activity"] == ""


def test_the_queue_serves_by_priority(monkeypatch):
    import asyncio
    from maxxing import kokpit_chat as chat, kokpit_queue

    async def scenario():
        line_up = kokpit_queue.Queue()
        monkeypatch.setattr(chat, "_line_up", line_up)
        writing = [line_up.enter(x, 3, "gpu", "m") for x in ("a", "b")]
        served: list[str] = []

        async def ask(mid, priority):
            turn = line_up.enter(mid, priority, "gpu", "m")
            try:
                async for line in chat._turn(turn, lambda: {}):
                    assert json.loads(line)["queued"] >= 1
                served.append(mid)
            finally:
                line_up.leave(turn)

        tasks = [asyncio.create_task(ask(mid, p)) for mid, p in (("late", 3), ("kid", 5), ("dad", 1), ("mum", 3))]
        await asyncio.sleep(0)
        assert [line_up.place(x) for x in ("dad", "late", "mum", "kid")] == [1, 2, 3, 4]
        assert chat.activity("kid") == "waiting 4" and chat.activity("a") == "writing"
        tasks[3].cancel()                                       # mum stops: she leaves the queue
        await asyncio.sleep(0)
        line_up.leave(writing[0])
        await asyncio.gather(*tasks[:3])
        assert served == ["dad", "late", "kid"] and list(line_up.writing) == ["b"] and not line_up.waiting

    asyncio.run(scenario())


def test_an_admin_accounts_browsers_are_told_apart_and_end_with_it(client):
    pw = "a long enough password"
    m = _add(client, "Alex", role="admin", password=pw)

    def sign_in() -> TestClient:
        c = TestClient(client.app, headers={"X-Maxxing": "1"})
        assert c.post("/api/auth/login", json={"name": "Alex", "password": pw}).json()["ok"]
        return c
    alex = sign_in()
    mine = lambda c: [d["who"] for d in c.get("/api/auth/devices").json()["devices"] if d["current"]]      # noqa: E731
    assert mine(alex) == [m["id"]] and mine(client) == [""]
    client.patch(f"/api/kokpit/members/{m['id']}", json={"priority": 2})
    assert mine(alex) == [m["id"]]                                                  # another setting ends nothing
    for change in ({"paused": True}, {"role": "user"}, None):
        client.patch(f"/api/kokpit/members/{m['id']}", json={"paused": False, "role": "admin"})
        alex = sign_in()
        url = f"/api/kokpit/members/{m['id']}"
        assert (client.patch(url, json=change) if change else client.delete(url)).status_code == 200
        assert alex.get("/api/auth/devices").status_code == 401, change
    assert mine(client) == [""]                                                     # the owner stays signed in
