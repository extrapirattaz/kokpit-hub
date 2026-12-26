"""The Debug page: what runs, what failed, and no secret in what can be copied."""
from __future__ import annotations

import json
import time

from maxxing import config, crons, kokpit_debug, kokpit_services, logsearch
from maxxing.sessions import store

KEY = "sk-ant-api03-" + "a1B2" * 12


def _session(state: str, updated: float, error: str = "") -> str:
    m = store.create(store.new_meta("projects/general/topics/inbox", f"a {state} one"))
    store.update(m["id"], state=state, error=error or None, updated=updated)
    return m["id"]


def test_the_page_gathers_what_runs_and_what_failed_without_a_secret(client, monkeypatch):
    now = time.time()
    monkeypatch.setattr(kokpit_services, "overview", lambda: {"services": [
        {"key": "ollama", "name": "Ollama", "port": 1, "up": False, "state": "failed", "unit": True}]})
    entry = {"_SYSTEMD_UNIT": "claude-maxxing.service", "__REALTIME_TIMESTAMP": str(int(now * 1e6)), "PRIORITY": "6",
             "MESSAGE": f"ERROR maxxing.x: refused with {KEY}"}
    monkeypatch.setattr(logsearch, "_run", lambda args: json.dumps(entry))
    failed = _session("error", now, f"401 for {KEY}")
    _session("error", now - 3 * 86400, "an old one")
    crons.append_run({"id": "r1", "cron_id": "c1", "at": now, "ok": False, "code": 1, "name": "nightly", "output_tail": f"key {KEY} refused"})
    crons.append_run({"id": "r2", "cron_id": "c1", "at": now, "ok": True, "code": 0})
    (config.state_dir("logs") / "runner.log").write_text(f"turn started\nboom {KEY}\n")
    config.replace_config(stats_mode=True)
    call = {"at": now, "model": "m", "status": 200, "out": 12}
    config.write_json(config.state_dir("meter") / "s1.json", {"at": now, "live": [call], "calls": [{**call, "status": 500}, call]})

    r = client.get("/api/kokpit/debug")
    d = r.json()
    assert r.status_code == 200 and KEY not in r.text
    assert [x["id"] for x in d["failed"]] == [failed] and len(d["lines"]) == 1 and len(d["runner"]) == 2
    assert [(j["name"], "refused" in j["error"]) for j in d["jobs"]] == [("nightly", True)]
    assert [c["key"] for c in d["live"]] == ["s1"] and [c["status"] for c in d["refused"]] == [500]
    assert d["services"] == [{"key": "ollama", "name": "Ollama", "up": False, "state": "failed"}]
    assert client.get("/api/kokpit/debug?since=1y").status_code == 400


def test_a_part_that_cannot_be_read_does_not_hide_the_others(mx, monkeypatch):
    def broken():
        raise OSError("no bus")
    monkeypatch.setattr(kokpit_services, "overview", broken)
    monkeypatch.setattr(logsearch, "_run", lambda args: "")
    d = kokpit_debug.overview()
    assert d["services"] == [] and d["failed"] == [] and d["stats"] is False


def test_it_is_the_owners_only(client):
    client.cookies.clear()
    assert client.get("/api/kokpit/debug").status_code == 401
