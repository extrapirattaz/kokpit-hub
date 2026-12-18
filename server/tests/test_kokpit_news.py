"""GET /api/kokpit/news: what reached the owner since his last look, for the system notifications of the apps."""
from __future__ import annotations

import time

from maxxing import agents, feed

A = "projects/acme/topics/blog/agents/writer"


def test_the_first_look_only_gives_the_date(client):
    feed.post("Old", "before", "info", "custom")
    r = client.get("/api/kokpit/news").json()
    assert r["items"] == [] and r["now"] > 0


def test_unread_notifications_and_agent_answers_since_the_last_look(client, topic):
    assert client.put("/api/settings", json={"agents_page": True}).status_code == 200
    body = {"topic_path": topic, "name": "writer", "display_name": "Writer", "description": "Writes."}
    assert client.post("/api/agents", json=body).status_code == 200
    first = client.get("/api/kokpit/news").json()["now"]
    time.sleep(0.01)
    seen = feed.post("Read already", "", "info", "custom")
    feed.mark_read([seen["id"]])
    feed.post("Disk almost full", "92 %", "warning", "custom", "https://elsewhere.example/x")
    agents.post(A, "result", "The post is ready.", ok=True)
    agents.post(A, "result", "It failed.", ok=False)        # a failure reaches the owner through its alert
    r = client.get(f"/api/kokpit/news?since={first}").json()
    got = [(i["title"], i["body"], i["url"]) for i in r["items"]]
    # an address outside the Hub never opens from a notification: its page of notifications does
    assert got == [("Disk almost full", "92 %", "/feed"), ("Writer", "The post is ready.", "/agents/acme/blog/writer")]
    assert len({i["key"] for i in r["items"]}) == 2
    # the next look starts where this one ended; a silent agent never rings
    assert client.get(f"/api/kokpit/news?since={r['now']}").json()["items"] == []
    assert client.patch("/api/agents/acme/blog/writer", json={"silent": True}).status_code == 200
    agents.post(A, "result", "Quiet work.", ok=True)
    assert client.get(f"/api/kokpit/news?since={r['now']}").json()["items"] == []


def test_only_the_owner_reads_the_news(client):
    client.cookies.clear()
    assert client.get("/api/kokpit/news?since=1").status_code == 401
