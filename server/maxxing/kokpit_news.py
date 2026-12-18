"""What reached the owner since his last look (GET /api/kokpit/news): his unread notifications and the new answers
of his agents, oldest first. The page, the Windows app and the Android app turn them into system notifications;
nothing leaves the server for it (no push service)."""
from __future__ import annotations

import time

from . import agents, feed

LIMIT = 20       # one look never brings more than the last 20
TEXT = 300       # characters of a body


def _path(url: str) -> str:
    """Only a page of the Hub opens from a notification: anything else opens the notifications page."""
    return url if url.startswith("/") and not url.startswith("//") else "/feed"


def since(after: float) -> dict:
    """`now` is the next look's `after`. The first look (after <= 0) only gives `now`: old news never ring."""
    now = time.time()
    if not after > 0:
        return {"now": now, "items": []}
    new = lambda at: isinstance(at, (int, float)) and after < at <= now  # noqa: E731 - later ones: the next look
    items = [{"key": f"feed:{e['id']}:{e['count']}", "at": e["at"], "title": e["title"],
              "body": (e["body"] or "")[:TEXT], "url": _path(e["url"] or "")}
             for e in feed.list_events(unread=True, limit=LIMIT)["events"] if new(e["at"])]
    if agents.feature_on():
        for a in agents.list_agents(counts=False):
            if a["silent"]:
                continue
            items += [{"key": f"agent:{a['path']}:{m['at']}", "at": m["at"], "title": a["display_name"],
                       "body": (m.get("text") or "")[:TEXT], "url": agents._page(a["path"])}
                      for m in agents.thread(a["path"], LIMIT)
                      if m.get("kind") == "result" and m.get("ok") is not False and new(m.get("at"))]
    items.sort(key=lambda i: i["at"])
    return {"now": now, "items": items[-LIMIT:]}
