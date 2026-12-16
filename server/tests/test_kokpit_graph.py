"""Mixte plans: graph checks (cycles, review rules, Ultra waves), presets, the run brief, the owner-only routes, and
the members' dictation."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from maxxing import kokpit_graph as kg


def _plan(ultra=False, review_model="opus"):
    return {"name": "Code", "ultra": ultra, "nodes": [
        {"id": "read", "title": "Read", "model": "qwen3:8b", "kind": "local", "readonly": True},
        {"id": "docs", "title": "Docs", "model": "sonnet", "readonly": True},
        {"id": "build", "title": "Build", "model": "sonnet", "after": ["read", "docs"]},
        {"id": "check", "title": "Review", "model": review_model, "review": True, "readonly": True, "after": ["build"]},
    ]}


def test_the_planner_is_the_biggest_model_that_fits_and_its_answer_is_checked():
    models = [{"id": "small:8b", "size": 5e9}, {"id": "big:120b", "size": 65e9}, {"id": "huge:q2k", "size": 133e9}]
    assert kg.planner(models)["id"] == "big:120b" and kg.planner([]) is None
    assert "ollama/small:8b" in kg.draft_prompt("Écrire un jeu", [{**m, "kind": "text"} for m in models])
    good = ('Voici : {"name": "Jeu", "nodes": [{"id": "s1", "title": "Code", "model": "ollama/qwen3-coder:30b"}, '
            '{"id": "s2", "title": "Relire", "model": "ollama/gemma4:31b", "review": true, "after": ["s1"]}]}')
    assert [n["id"] for n in kg.from_answer(good)["nodes"]] == ["s1", "s2"]
    with pytest.raises(kg.GraphError, match="no plan"):
        kg.from_answer("je ne sais pas")
    with pytest.raises(kg.GraphError, match="review"):          # a plan without a review is refused, as typed ones are
        kg.from_answer('{"nodes": [{"id": "s1", "title": "Code", "model": "ollama/qwen3:8b"}]}')


def test_waves_follow_the_links_and_ultra_runs_readers_together():
    assert kg.waves(kg.clean(_plan())) == [["read"], ["docs"], ["build"], ["check"]]
    assert kg.waves(kg.clean(_plan(ultra=True))) == [["read", "docs"], ["build"], ["check"]]


def test_a_writer_never_runs_alongside_another_step():
    g = _plan(ultra=True)
    g["nodes"][1]["readonly"] = False
    assert kg.waves(kg.clean(g))[:2] == [["read"], ["docs"]]


@pytest.mark.parametrize("change, message", [
    (lambda g: g["nodes"][0].update(after=["check"]), "loop"),
    (lambda g: g["nodes"][3].update(review=False), "review step"),
    (lambda g: g["nodes"][3].update(model="SONNET"), "model that wrote build"),
    (lambda g: g["nodes"].append({"id": "late", "title": "Late", "model": "haiku", "after": ["check"]}), "last step"),
    (lambda g: g["nodes"][2].update(after=["nope"]), "unknown step"),
    (lambda g: g["nodes"][1].update(id="read"), "unique"),
    (lambda g: g["nodes"][0].update(model="a b"), "model is needed"),
    (lambda g: g["nodes"][0].update(kind="shell"), "kind"),
    (lambda g: g["nodes"][0].update(title=""), "required"),
    (lambda g: g["nodes"].insert(0, {"id": "lone", "title": "Lone", "model": "m"}), "no review reads lone"),
    (lambda g: g["nodes"][3].update(model="claude-sonnet-5-5"), "model that wrote"),
])
def test_bad_plans_are_refused(change, message):
    g = _plan()
    change(g)
    with pytest.raises(kg.GraphError, match=message):
        kg.clean(g)


def test_too_many_steps_are_refused():
    g = {"name": "x", "nodes": [{"id": f"s{i}", "title": "s", "model": "m"} for i in range(kg.MAX_NODES + 1)]}
    with pytest.raises(kg.GraphError, match="steps"):
        kg.clean(g)


def test_brief_names_every_step_and_the_waves():
    text = kg.brief(kg.clean(_plan(ultra=True)))
    assert "kokpit-advisor" in text and "Wave 1 (these run at the same time" in text
    assert "- [check] Review: model opus, session, after build, read-only, review" in text


def test_presets_save_conflict_replace_delete(mx):
    first = kg.save(_plan())
    assert kg.save(_plan())["conflict"] is True
    again = kg.save(_plan(review_model="haiku"), replace=True)
    assert again["id"] == first["id"] and len(kg.presets()) == 1
    assert kg.get(first["id"])["graph"]["nodes"][3]["model"] == "haiku"
    assert kg.delete(first["id"]) and kg.presets() == []


def test_mixte_routes_are_owner_only(client, mx, monkeypatch):
    anon = TestClient(client.app)
    for method, url in (("get", "/api/kokpit/mixte"), ("post", "/api/kokpit/mixte/check"),
                        ("post", "/api/kokpit/mixte/run")):
        assert getattr(anon, method)(url).status_code == 401, url
    r = client.post("/api/kokpit/mixte/check", json={"graph": _plan(ultra=True)})
    assert r.status_code == 200 and r.json()["waves"][0] == ["read", "docs"]
    bad = _plan()
    bad["nodes"][3]["review"] = False
    assert client.post("/api/kokpit/mixte/check", json={"graph": bad}).status_code == 422
    saved = client.post("/api/kokpit/mixte", json={"graph": _plan()}).json()
    assert client.get("/api/kokpit/mixte").json()["presets"][0]["id"] == saved["id"]
    assert client.get(f"/api/kokpit/mixte/{saved['id']}").status_code == 200
    assert client.delete(f"/api/kokpit/mixte/{saved['id']}").json() == {"ok": True}
    assert client.get(f"/api/kokpit/mixte/{saved['id']}").status_code == 404

    started = {}

    def create(path, **kw):
        started.update(path=path, **kw)
        return {"id": "s_1", "path": path}
    from maxxing.sessions import service
    monkeypatch.setattr(service, "create_session", create)
    r = client.post("/api/kokpit/mixte/run", json={"graph": _plan(), "topic": "general/inbox"})
    assert r.status_code == 200 and r.json()["session"] == "s_1"
    assert started["path"] == "projects/general/topics/inbox" and "Wave 4" in started["message"]
    assert client.post("/api/kokpit/mixte/run", json={"graph": _plan(), "topic": "../etc"}).status_code == 422


def test_the_old_dashboard_leads_to_the_people_page(client):
    r = client.get("/kokpit/admin", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/people"
    assert "frame-ancestors 'none'" in client.get("/kokpit/").headers["content-security-policy"]
    assert client.get("/kokpit/static/mixte.js").status_code == 200


def test_dictation_is_local_capped_and_for_members_only(client, mx, monkeypatch):
    from test_kokpit_access import H, _add, _device
    from maxxing import voice
    from maxxing.api import kokpit
    assert TestClient(client.app).post("/kokpit/api/transcribe", content=b"x", headers=H).status_code == 401
    member = _add(client)
    c = _device(client, member["id"])
    assert c.post("/kokpit/api/transcribe", content=b"x", headers={"X-Kokpit": ""}).status_code == 403   # CSRF
    seen = {}

    def heard(src, language=None, engine=None, among=(), model=None, max_seconds=0):
        with open(src, "rb") as f:
            seen.update(language=language, engine=engine, max_seconds=max_seconds, data=f.read())
        return {"text": "bonjour"}
    monkeypatch.setattr(voice, "transcribe_file", heard)
    r = c.post("/kokpit/api/transcribe?lang=cs", content=b"audio")
    assert r.status_code == 200 and r.json() == {"text": "bonjour"}
    assert seen == {"language": "cs", "engine": "local","max_seconds": kokpit.VOICE_SECONDS, "data": b"audio"}
    assert c.post("/kokpit/api/transcribe", content=b"").status_code == 422
    kokpit._hearing.add(member["id"])
    assert c.post("/kokpit/api/transcribe", content=b"audio").status_code == 429
    kokpit._hearing.discard(member["id"])
    monkeypatch.setattr(kokpit, "VOICE_CAP", 4)
    assert c.post("/kokpit/api/transcribe", content=b"audio").status_code == 413
    client.patch(f"/api/kokpit/members/{member['id']}", json={"features": []})
    assert c.post("/kokpit/api/transcribe", content=b"a").status_code == 403
