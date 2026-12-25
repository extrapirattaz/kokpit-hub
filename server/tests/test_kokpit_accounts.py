"""Accounts with a password (admins sign in to the whole app, users to the member page), the owner's advisers and
what each person may use of them."""
from __future__ import annotations

from fastapi.testclient import TestClient

from maxxing import config, security

from test_kokpit_access import H, _add, _fresh_limiter  # noqa: F401  (autouse fixture)
from test_local_models import ollama  # noqa: F401

PW_ADMIN, PW_USER = "a-long-admin-pass", "maman123"


def _signed_out(client) -> TestClient:
    c = TestClient(client.app)
    c.headers.update({"X-Maxxing": "1", **H})
    return c


def test_accounts_by_name_and_password(client, mx):
    assert client.post("/api/kokpit/members", json={"name": "Papa", "role": "admin"}).status_code == 422
    assert client.post("/api/kokpit/members", json={"name": "Papa", "role": "admin", "password": "short"}).status_code == 422
    papa = client.post("/api/kokpit/members", json={"name": "Papa", "role": "admin", "password": PW_ADMIN}).json()
    maman = client.post("/api/kokpit/members", json={"name": "Maman", "password": PW_USER}).json()
    assert papa["role"] == "admin" and papa["has_password"] and maman["role"] == "user"
    assert "password" not in papa
    assert client.post("/api/kokpit/members", json={"name": "papa"}).json()["error"] == "name_taken"

    # an admin gets the owner's own sign-in; a user does not
    c = _signed_out(client)
    assert c.post("/api/auth/login", json={"name": "Papa", "password": "wrong-password!"}).status_code == 401
    r = c.post("/api/auth/login", json={"name": "papa", "password": PW_ADMIN})
    assert r.status_code == 200 and r.json()["ok"] and c.get("/api/kokpit").status_code == 200
    u = _signed_out(client)
    assert u.post("/api/auth/login", json={"name": "Maman", "password": PW_USER}).status_code == 401
    assert u.post("/api/auth/login", json={"password": "correct horse battery"}).status_code == 200   # the owner

    # a user signs in on the member page by name
    m = _signed_out(client)
    assert m.post("/kokpit/api/login", json={"name": "Maman", "password": "nope-nope"}).status_code == 401
    assert m.post("/kokpit/api/login", json={"name": "Maman", "password": PW_USER, "device": "iPad"}).status_code == 200
    assert m.get("/kokpit/api/me").json()["name"] == "Maman"

    # a new password signs every device out; a paused admin cannot sign in
    client.patch(f"/api/kokpit/members/{maman['id']}", json={"password": "another-one"})
    assert m.get("/kokpit/api/me").status_code == 401
    client.patch(f"/api/kokpit/members/{papa['id']}", json={"paused": True})
    assert _signed_out(client).post("/api/auth/login", json={"name": "Papa", "password": PW_ADMIN}).status_code == 401
    # an admin turned into a user keeps its password, loses the whole app
    assert client.patch(f"/api/kokpit/members/{papa['id']}", json={"role": "user", "paused": False}).json()["role"] == "user"
    assert _signed_out(client).post("/api/auth/login", json={"name": "Papa", "password": PW_ADMIN}).status_code == 401


def test_first_account_keeps_pseudo_and_email(mx):
    from maxxing.app import create_app
    tok = security.ensure_setup_token()
    with TestClient(create_app()) as c:
        c.headers["X-Maxxing"] = "1"
        r = c.post("/api/auth/setup", json={"token": tok, "password": "correct horse battery", "name": "Alex",
                                            "email": "alex@example.com"})
        assert r.status_code == 200, r.text
    cfg = config.load_config()
    assert cfg["profile"]["name"] == "Alex" and cfg["about"]["email"] == "alex@example.com"


def test_owner_advisers_and_who_may_ask_them(client, mx, ollama):
    r = client.put("/api/kokpit/advisers/coach", json={"name": "Coach", "prompt": "Help the person train every day."})
    assert r.status_code == 200, r.text
    assert client.put("/api/kokpit/advisers/Bad Id", json={"name": "x", "prompt": "long enough text"}).status_code == 422
    assert client.delete("/api/kokpit/advisers/ideas").status_code == 200          # a built-in one, hidden
    ids = [a["id"] for a in client.get("/api/kokpit/advisers").json()["advisers"]]
    assert "coach" in ids and "ideas" not in ids and "reading" in ids

    m = _add(client, "Sam", password=PW_USER, advisers=["coach"], models=None, features=["chat", "advisers"])
    c = _signed_out(client)
    c.post("/kokpit/api/login", json={"name": "Sam", "password": PW_USER})
    me = c.get("/kokpit/api/me").json()
    assert [a["id"] for a in me["advisers"]] == ["coach"] and me["advisers"][0]["prompt"] == ""
    assert c.post("/kokpit/api/chats", json={"mode": "advisers", "adviser": "reading"}).status_code == 403
    assert c.post("/kokpit/api/chats", json={"mode": "advisers", "adviser": "ideas"}).status_code == 422
    assert c.post("/kokpit/api/chats", json={"mode": "advisers", "adviser": "coach"}).status_code == 200
    from maxxing import kokpit_chat
    assert kokpit_chat.system_prompt("advisers", "coach").startswith("Help the person train")
    client.patch(f"/api/kokpit/members/{m['id']}", json={"advisers": None, "voice_models": ["small"]})
    me = c.get("/kokpit/api/me").json()
    assert {a["id"] for a in me["advisers"]} == set(ids) and me["voice_models"] == []   # nothing downloaded here
