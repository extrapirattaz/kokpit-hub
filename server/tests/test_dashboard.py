import json
import sys
import time
import types

import pytest

from _org_helpers import client, org  # noqa: F401
from maxxing import config, crons, health, widgets


@pytest.fixture
def fakes(monkeypatch):
    """Fake sessions service + Telegram gateway (owned by other modules)."""
    config.update_config(tasks_page=True)                  # the Tasks widget comes with the Tasks page (off when new)
    now = time.time()
    svc = types.ModuleType("maxxing.sessions.service")
    svc.list_sessions = lambda path=None, archived=None: [
        {"id": "a" * 36, "title": "Blog post", "path": "projects/acme/topics/blog", "state": "running",
         "unread": False, "updated": now, "archived": False},
        {"id": "b" * 36, "title": "Old", "path": "", "state": "idle", "unread": True, "updated": now - 3 * 86400,
         "archived": False},
        {"id": "c" * 36, "title": "Archived", "path": "", "state": "idle", "unread": True, "updated": now,
         "archived": True}]
    monkeypatch.setitem(sys.modules, "maxxing.sessions.service", svc)
    import maxxing.sessions as pkg
    monkeypatch.setattr(pkg, "service", svc, raising=False)
    gw = types.ModuleType("maxxing.telegram.gateway")
    gw.status = lambda: {"configured": True, "running": True, "bot": {"username": "acme_bot"}, "last_error": None}
    monkeypatch.setitem(sys.modules, "maxxing.telegram.gateway", gw)
    import maxxing.telegram as tpkg
    monkeypatch.setattr(tpkg, "gateway", gw, raising=False)
    monkeypatch.setattr(health, "_systemctl_show_all", lambda names: {})


def _show_all():
    """Every built-in visible (the default layout hides some)."""
    from maxxing import widgets
    config.update_config(dashboard={"order": [b.id for b in widgets.BUILTINS], "hidden": []}, tasks_page=True)


def _by_id(client, q=""):
    return {w["id"]: w for w in client.get("/api/dashboard" + q).json()["widgets"]}


def test_builtins(client, org, fakes):
    client.post("/api/tasks", json={"title": "Late", "due": "2000-01-01"})
    j = crons.create_job({"name": "Nightly", "command": "false"})
    crons.run_job(j["id"])
    ws = _by_id(client)
    # default layout (Kokpit: no Telegram, no "Make it yours"); duplicates and modules not set up hidden
    assert list(ws) == ["activity", "server", "day", "tasks", "crons", "backup"]
    assert {w for w, v in ws.items() if v["hidden"]} == {"crons", "backup"}
    assert ws["crons"]["card"] is None
    client.put("/api/dashboard/layout", json={"order": list(ws), "hidden": []})
    ws = _by_id(client)
    for w in ws.values():
        assert w["error"] is None, (w["id"], w["error"])
        assert w["source"] == "builtin" and w["hidden"] is False and w["card"]["blocks"]
        assert "updated" in w["card"]
    act = ws["activity"]["card"]
    stats = {s["label"]: s["value"] for s in act["blocks"][0]["items"]}
    assert {k: v for k, v in stats.items() if k != "Tokens today"} == {"Running": 1, "Unread": 1, "Today": 1}
    assert all(s.get("icon") for s in act["blocks"][0]["items"])             # drawn as tiles
    items = act["blocks"][1]["items"]
    assert [i["title"] for i in items] == ["Blog post", "Old"]
    assert items[0]["href"] == "/sessions/" + "a" * 36
    assert items[0]["crumbs"] and items[0]["avatar"]["text"] == items[0]["crumbs"][0]
    assert "tone" not in act["blocks"][0]["items"][2]                       # None values stripped
    t = ws["tasks"]["card"]
    assert [b["type"] for b in t["blocks"]] == ["rings", "stats", "list"]
    ring = t["blocks"][0]["items"][0]
    assert ring["value"] == 0 and len(ring["spark"]) == 7
    late = t["blocks"][2]["items"][0]
    assert t["status"] == "warn" and late["title"] == "Late" and late["badge"]["tone"] == "error"
    c = ws["crons"]["card"]
    assert c["status"] == "error" and c["blocks"][1]["items"][0]["title"] == "Nightly"
    assert c["blocks"][2]["type"] == "chart" and len(c["blocks"][2]["series"][0]["points"]) == 14
    assert [b["type"] for b in ws["server"]["card"]["blocks"]][:3] == ["progress"] * 3      # no usage seen: server only
    cpu, mem, disk = ws["server"]["card"]["blocks"][:3]
    assert cpu["format"] == disk["format"] == "percent" and mem["unit"] == "GB" and "format" not in mem
    assert ws["backup"]["card"]["blocks"][0]["items"][0]["title"] == "Not configured"


def test_missing_modules_are_isolated(client, org, monkeypatch):
    _show_all()
    monkeypatch.setitem(sys.modules, "maxxing.sessions.service", None)        # import -> ImportError
    monkeypatch.setitem(sys.modules, "maxxing.telegram.gateway", None)
    import maxxing.sessions as spkg
    import maxxing.telegram as tpkg
    monkeypatch.delattr(spkg, "service", raising=False)            # `from .x import y` uses the attribute
    monkeypatch.delattr(tpkg, "gateway", raising=False)
    monkeypatch.setattr(health, "_systemctl_show_all", lambda names: {})
    ws = _by_id(client)
    assert ws["activity"]["card"] is None and "not available" in ws["activity"]["error"]
    assert "telegram" not in ws
    assert ws["tasks"]["error"] is None


def test_slow_widget_does_not_hold_the_page(client, org, fakes, monkeypatch):
    from maxxing.api import dashboard
    from maxxing import widgets
    monkeypatch.setattr(dashboard, "SOFT_S", 0.2)
    real = widgets.card
    calls = []

    def card(wid, force=False):
        if wid == "server":
            calls.append(wid)
            time.sleep(0.6)
        return real(wid, force)
    monkeypatch.setattr(widgets, "card", card)
    t0 = time.time()
    ws = _by_id(client)
    assert time.time() - t0 < 0.55
    assert ws["server"]["pending"] is True and ws["server"]["card"] is None and ws["server"]["error"] is None
    assert "pending" not in ws["tasks"] and ws["tasks"]["card"]
    one = client.get("/api/dashboard/widgets/server").json()           # joins the running computation
    assert one["card"]["blocks"] and "pending" not in one and calls == ["server"]




def test_french_labels(client, org, fakes):
    config.update_config(language="fr")
    ws = _by_id(client)
    assert ws["tasks"]["title"] == "Tâches" and ws["tasks"]["card"]["title"] == "Tâches"


def test_backup_and_usage(client, org, fakes, monkeypatch):
    _show_all()
    config.update_config(backup={"repo": "acme/memory"}, usage_widget=True)
    (config.state_dir("backup") / "history.jsonl").write_text(
        json.dumps({"at": time.time() - 3600, "ok": True, "files": 12, "commit": "abc"}) + "\n")
    monkeypatch.setattr(health, "_fetch_usage", lambda: {"available": True, "five_hour": {"pct": 85.0, "resets_at": "x"},
                                                          "seven_day": {"pct": 10.0, "resets_at": None}})
    ws = _by_id(client)
    b = ws["backup"]["card"]
    assert b["status"] == "ok" and b["blocks"][0]["items"][0]["value"] == "1 h ago"
    assert b["blocks"][0]["items"][1]["value"] == 12
    assert "usage" not in ws                                                  # merged into Server and usage
    u = ws["server"]["card"]
    assert u["title"] == "Server and usage" and u["blocks"][0]["type"] == "rings"
    five, week = u["blocks"][0]["items"]
    assert u["status"] in ("warn", "error") and five["value"] == 85.0 and five["tone"] == "warn" and "hint" not in week
    assert [b["type"] for b in u["blocks"][1:4]] == ["progress"] * 3


def test_codex_plan_windows_on_the_server_card(client, org, fakes, monkeypatch):
    """Codex on a ChatGPT plan: the windows its rollout prints (token_count.rate_limits) become the usage rings."""
    from maxxing import providers
    from maxxing.engines import codex
    monkeypatch.setattr(health, "engine_usage", lambda: {"id": "codex", "label": "Codex", "model": "gpt-5",
                                                         "provider": "chatgpt", "provider_label": "ChatGPT", "quota": None})
    monkeypatch.setattr(providers, "get", lambda pid: {"id": pid, "quota": "chatgpt"})
    assert widgets.server()["title"] == "Server"                                # nothing seen yet: the server alone
    now = time.time()
    codex.record_rate_limits({"primary": {"used_percent": 42.0, "window_minutes": 300, "resets_at": now + 3600},
                              "secondary": {"used_percent": 97, "window_minutes": 10080, "resets_at": now - 1},
                              "plan_type": "plus"})
    codex.record_rate_limits({"primary": {"used_percent": "x"}})               # junk: the last good reading stays
    card = widgets.server()
    ring = card["blocks"][0]
    assert ring["title"] == "Codex · Plus" and [r["value"] for r in ring["items"]] == [42.0, 0.0]   # past reset: 0
    assert [r["label"] for r in ring["items"]] == ["5-hour window", "7-day window"]
    codex.account_clear()                                                       # signed out: not the old account's
    assert codex.limits() is None and widgets.server()["title"] == "Server"
    codex.record_rate_limits({"primary": {"used_percent": 5, "window_minutes": 300}})
    codex.account_apply({"tokens": {"refresh_token": "r"}})                     # another account
    assert codex.limits() is None


def test_codex_limits_damaged_file_keeps_the_server_card(client, org, fakes, monkeypatch):
    """A damaged limits.json (plan not a text, minutes not a number) neither breaks the card nor hides CPU/disk."""
    import json
    from maxxing import providers
    from maxxing.engines import codex
    monkeypatch.setattr(health, "engine_usage", lambda: {"id": "codex", "label": "Codex", "model": "gpt-5",
                                                         "provider": "chatgpt", "provider_label": "ChatGPT", "quota": None})
    monkeypatch.setattr(providers, "get", lambda pid: {"id": pid, "quota": "chatgpt"})
    f = codex.limits_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"at": 1, "windows": [{"pct": 50, "minutes": "abc"}, {"pct": 10, "minutes": True}],
                             "plan": 5}))
    lim = codex.limits()
    assert lim["plan"] == "" and [w["minutes"] for w in lim["windows"]] == [None, None]
    ring = widgets.server()["blocks"][0]
    assert ring["title"] == "Codex" and [r["value"] for r in ring["items"]] == [50.0, 10.0]
    monkeypatch.setattr(widgets, "_usage_blocks", lambda force: 1 / 0)          # any other failure: the server alone
    card = widgets.server()
    assert card["title"] == "Server" and [b["label"] for b in card["blocks"][:3]] == ["CPU", "Memory", "Disk"]



def test_codex_limits_nan_or_huge_pct_is_skipped(client, org):
    """limits.json with pct NaN, Infinity or an integer past the float range: that window is dropped, the JSON stays
    strict and the other windows still show."""
    import json
    from maxxing.engines import codex
    f = codex.limits_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text('{"at": 1, "windows": [{"pct": NaN}, {"pct": Infinity}, {"pct": 1' + "0" * 400 + '},'
                 ' {"pct": 20, "resets_at": NaN}, {"pct": 30, "resets_at": 1' + "0" * 400 + '}]}')
    lim = codex.limits(now=100.0)
    assert [w["pct"] for w in lim["windows"]] == [20.0, 30.0]
    assert [w["resets_at"] for w in lim["windows"]] == [None, None]
    json.dumps(lim, allow_nan=False)



def test_day_timeline(client, org, fakes, monkeypatch):
    import datetime as dt
    from maxxing import widgets
    hourly = crons.create_job({"name": "Hourly", "command": "true", "schedule": "0 * * * *"})
    crons.create_job({"name": "Every minute", "command": "true", "schedule": "* * * * *"})
    crons.create_job({"name": "Off", "command": "true", "schedule": "0 3 * * *", "enabled": False})
    crons.run_job(hourly["id"])
    # read the day at 00:05 of today: after ~21:36 fewer than MAX_PLANNED minutes are left and the
    # "Every minute" lane is no longer dense, so the test failed every evening
    zone = widgets._zone()
    today = dt.datetime.now(zone).date()
    early = dt.datetime(today.year, today.month, today.day, 0, 5, tzinfo=zone).timestamp()
    monkeypatch.setattr(widgets, "time", types.SimpleNamespace(time=lambda: early))
    card = widgets.day()
    stats = {s["label"]: s["value"] for s in card["blocks"][0]["items"]}
    assert stats["Runs today"] == 1 and stats["Failed today"] == 0
    tl = card["blocks"][1]
    assert tl["type"] == "timeline" and tl["end"] - tl["start"] == 86400 and tl["start"] <= tl["now"] < tl["end"]
    lanes = {l["name"]: l for l in tl["lanes"]}
    assert "Off" not in lanes                                         # disabled, never ran today
    h = lanes["Hourly"]
    assert h["dense"] is False and h["color"] and h["href"] == f"/settings/crons?job={hourly['id']}"
    states = [e["state"] for e in h["events"]]
    assert states[0] == "ok" and set(states[1:]) <= {"planned"}
    assert all(tl["start"] <= e["at"] < tl["end"] for e in h["events"])
    assert lanes["Every minute"]["dense"] is True                     # too many runs: drawn as a band
    assert len(lanes["Every minute"]["events"]) <= widgets.MAX_PLANNED


def test_day_timeline_on_a_dst_day(client, org, fakes, monkeypatch):
    """25 October 2026 lasts 25 h in Paris: the axis ends at the next local midnight, not 86400 s later."""
    import datetime as dt
    from zoneinfo import ZoneInfo
    from maxxing import widgets
    config.update_config(timezone="Europe/Paris")
    paris = ZoneInfo("Europe/Paris")
    noon = dt.datetime(2026, 10, 25, 12, 0, tzinfo=paris).timestamp()
    monkeypatch.setattr(widgets, "time", types.SimpleNamespace(time=lambda: noon))
    crons.create_job({"name": "Late", "command": "true", "schedule": "30 23 * * *"})
    tl = widgets.day()["blocks"][1]
    assert tl["start"] == dt.datetime(2026, 10, 25, tzinfo=paris).timestamp()
    assert tl["end"] == dt.datetime(2026, 10, 26, tzinfo=paris).timestamp() and tl["end"] - tl["start"] == 25 * 3600
    late = {l["name"]: l for l in tl["lanes"]}["Late"]
    assert [e["label"] for e in late["events"]] == ["23:30"]          # was cut off at 23:00


def test_day_timeline_empty(client, org, fakes):
    from maxxing import widgets
    card = widgets.day()
    assert card["blocks"][0]["type"] == "markdown"                    # nothing today: no zero counters
    nxt = card["blocks"][1]["items"][0]                               # the next run, or how to get one
    assert nxt.get("href")


def test_crons_cards_cached_until_their_files_change(client, org, fakes, monkeypatch):
    _show_all()
    from maxxing import widgets
    j = crons.create_job({"name": "Nightly", "command": "true"})
    calls = []
    real = widgets.crons
    monkeypatch.setattr(widgets, "BUILTINS", [widgets.Builtin(b.id, b.title, b.icon, b.span,
                        (lambda f, real=real: calls.append(1) or real(f)) if b.id == "crons" else b.fn,
                        b.available, b.sig) for b in widgets.BUILTINS])
    assert _by_id(client)["crons"]["card"]["blocks"][1]["items"] == [] and len(calls) == 1
    _by_id(client)
    assert len(calls) == 1                                         # nothing changed: cached
    crons.run_job(j["id"])                                         # runs.jsonl appended (any process)
    assert _by_id(client)["crons"]["card"]["blocks"][1]["items"][0]["title"] == "Nightly" and len(calls) == 2
    config.update_config(language="fr")                            # labels follow the language at once
    assert _by_id(client)["crons"]["card"]["title"] == "Tâches planifiées" and len(calls) == 3
    _by_id(client, "?force=1")
    assert len(calls) == 4                                         # force recomputes
    monkeypatch.setattr(widgets, "CARD_CACHE_S", 0)
    _by_id(client)
    assert len(calls) == 5                                         # at most CARD_CACHE_S old




def test_reduced_motion_drops_the_entrance_delays():
    # the dashboard charts fade in with `backwards` fill and delays up to ~0.7 s: with "reduce motion" the
    # delays must go too, or the dots and bars stay invisible for that long
    from pathlib import Path
    css = (Path(__file__).resolve().parents[2] / "web/src/styles/globals.css").read_text()
    # the global block (other, one-line blocks of the same media query come before it)
    block = css.split("@media (prefers-reduced-motion: reduce) {\n  *, *::before, *::after {", 1)[1].split("\n}\n", 1)[0]
    assert "animation-delay: 0ms !important" in block










def test_the_tasks_widget_follows_the_tasks_page(client, org, fakes):
    config.update_config(tasks_page=False)
    assert "tasks" not in _by_id(client)
    config.update_config(tasks_page=True)
    assert "tasks" in _by_id(client)


def test_hand_edited_dashboard_order_falls_back_to_default(client, org, fakes):
    from maxxing import widgets
    default = [w["id"] for w in client.get("/api/dashboard").json()["widgets"]]
    for bad in ({"order": 5, "hidden": []}, {"order": ["server"], "hidden": 7}, ["server"]):
        config.save_config({**config.load_config(), "dashboard": bad})       # as edited by hand, not merged
        r = client.get("/api/dashboard")
        assert r.status_code == 200
        ws = r.json()["widgets"]
        if bad == {"order": ["server"], "hidden": 7}:
            assert ws[0]["id"] == "server" and not any(w["hidden"] for w in ws)
        else:
            assert [w["id"] for w in ws] == default
            assert {w["id"] for w in ws if w["hidden"]} == widgets.default_hidden() & set(default)


def test_a_lone_surrogate_widget_id_is_dropped_from_the_layout(client, org, fakes):
    """Valid JSON that config.json cannot store: the id is dropped like any bad id, no 500."""
    r = client.put("/api/dashboard/layout", content=b'{"order": ["\\ud800", "x"], "hidden": ["\\udfff"]}',
                   headers={"content-type": "application/json"})
    assert r.status_code == 200, r.text
    assert client.get("/api/dashboard").status_code == 200
    assert config.load_config()["dashboard"] == {"order": ["x"], "hidden": []}


def test_usage_times_in_the_workspace_time_zone(client, org, monkeypatch):
    # the server clock is often UTC: reset and retry times are shown on the workspace clock (Settings timezone)
    import datetime as dt
    from zoneinfo import ZoneInfo
    from maxxing import widgets
    config.update_config(timezone="Asia/Kathmandu")                  # UTC+5:45: no server runs on it
    at = time.time() + 600
    local = dt.datetime.fromtimestamp(at, ZoneInfo("Asia/Kathmandu"))
    assert widgets._clock(at) == local.strftime("%H:%M")
    today = dt.datetime.now(ZoneInfo("Asia/Kathmandu")).date()
    assert widgets._reset(at) == local.strftime("%H:%M" if local.date() == today else "%d/%m %H:%M")
    later = at + 3 * 86400
    assert widgets._reset(later) == dt.datetime.fromtimestamp(later, ZoneInfo("Asia/Kathmandu")).strftime("%d/%m %H:%M")


def test_two_layout_saves_at_once_both_keep_their_change(client, org, monkeypatch):
    from maxxing.api import dashboard as dash
    real = config._lock

    class Late:                                    # another save gets in just before this one takes the lock
        done = False

        def __enter__(self):
            if not Late.done:
                Late.done = True
                monkeypatch.setattr(config, "_lock", real)
                dash._save(desk=[{"id": "server", "x": 1, "y": 2, "w": 300, "h": 200}])
            return real.__enter__()

        def __exit__(self, *a):
            return real.__exit__(*a)

    monkeypatch.setattr(config, "_lock", Late())
    dash._save(spans={"server": 3})
    saved = config.load_config()["dashboard"]
    assert saved["spans"] == {"server": 3} and [it["id"] for it in saved["desk"]] == ["server"]


def test_layout_keeps_widths_and_desktop_widgets(client, org):
    ids = [w["id"] for w in client.get("/api/dashboard").json()["widgets"]]
    assert client.put("/api/dashboard/layout", json={"order": ids, "hidden": ["server"],
                                                     "spans": {"server": 3, "activity": 9, "x" * 80: 2}}).json() == {"ok": True}
    assert config.load_config()["dashboard"]["spans"] == {"server": 3}
    # a client that does not know widths (order + hidden only) keeps them
    client.put("/api/dashboard/layout", json={"order": ids, "hidden": ["server"]})
    assert config.load_config()["dashboard"]["spans"] == {"server": 3}
    body = client.get("/api/dashboard").json()
    server = next(w for w in body["widgets"] if w["id"] == "server")
    assert server["span"] == 3 and server["hidden"] is True and server["card"] is None
    assert client.get("/api/dashboard/desk").json() == {"items": []}

    # on the desktop: placed once, boxes clamped; a hidden widget keeps its card there
    items = [{"id": "server", "x": 40, "y": -5, "w": 10, "h": 300}, {"id": "server", "x": 1, "y": 1, "w": 300, "h": 300},
             {"id": "ghost", "x": 0, "y": 0, "w": 300, "h": 200}, {"id": "activity", "x": "a"}]
    assert client.put("/api/dashboard/desk", json={"items": items}).json() == {"ok": True}
    assert client.get("/api/dashboard/desk").json()["items"] == [
        {"id": "server", "x": 40, "y": 0, "w": 200, "h": 300}, {"id": "ghost", "x": 0, "y": 0, "w": 300, "h": 200}]
    body = client.get("/api/dashboard").json()
    server = next(w for w in body["widgets"] if w["id"] == "server")
    assert server["hidden"] is True and server["card"]["blocks"] and "_desk" not in server
    # the layout of the home page does not touch it
    client.put("/api/dashboard/layout", json={"order": ids, "hidden": [], "spans": {}})
    saved = config.load_config()["dashboard"]
    assert "spans" not in saved and [it["id"] for it in saved["desk"]] == ["server", "ghost"]
    client.put("/api/dashboard/desk", json={"items": []})
    assert "desk" not in config.load_config()["dashboard"]


def test_layout_keeps_the_built_in_cards_only(client, org, fakes):
    """Kokpit: an extension widget (a starter pack's sales card...) never reaches the home page; the layout is kept."""
    d = org.ws / "extensions" / "sales"
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps({"name": "Sales", "type": "widget"}))
    (d / "api.py").write_text("def card(ctx):\n    return {'blocks': []}\n")
    assert client.put("/api/dashboard/layout", json={"order": ["server", "activity", "server"],
                                                     "hidden": ["backup"]}).json() == {"ok": True}
    ws = client.get("/api/dashboard").json()["widgets"]
    ids = [w["id"] for w in ws]
    assert ids[:2] == ["server", "activity"] and "sales" not in ids and "customize" not in ids
    assert all(w["source"] == "builtin" for w in ws)
    assert next(w for w in ws if w["id"] == "backup")["hidden"] is True
    assert client.get("/api/dashboard/widgets/sales").status_code == 404
    assert client.get("/api/dashboard/widgets/backup").json()["card"] is not None    # explicit fetch of hidden
