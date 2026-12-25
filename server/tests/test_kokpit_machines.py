"""Machines: model servers grouped by machine, names and roles, synchronisations, and the owner-only route."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from maxxing import kokpit_machines as km


def test_servers_are_grouped_by_machine():
    devices = [{"id": "dev_00000001", "name": "PC", "os_name": "Windows", "online": True}]
    servers = [
        {"source": "Ollama", "base": "http://127.0.0.1:11434", "ok": True, "count": 3, "added": False},
        {"source": "PC · Ollama", "base": "http://device-dev_00000001-11434.invalid", "ok": True, "count": 2,
         "added": False, "device": "dev_00000001"},
        {"source": "http://nas.local:11434", "base": "http://nas.local:11434", "ok": False, "count": 0, "added": True},
    ]
    out = km._group(servers, devices)
    assert set(out) == {"here", "dev_00000001", "nas.local"}
    assert out["here"]["servers"][0]["count"] == 3
    assert out["dev_00000001"]["online"] and out["dev_00000001"]["servers"][0]["count"] == 2
    assert out["nas.local"]["online"] is False


def test_labels_and_roles_are_checked(mx):
    assert km.set_label("NAS.local", "NAS", "storage") == {"label": "NAS", "role": "storage"}
    assert km.labels()["nas.local"]["role"] == "storage"
    with pytest.raises(ValueError):
        km.set_label("nas.local", None, "root")
    with pytest.raises(ValueError):
        km.set_label("  ", "x", None)


def test_a_named_machine_without_models_is_shown_with_its_state(monkeypatch):
    async def up(host):
        return host == "192.168.1.20"
    monkeypatch.setattr(km, "_reachable", up)
    machines = {"here": {"key": "here"}}
    named = {"192.168.1.20": {"label": "NAS", "role": "storage"}, "vps.example.org": {"label": "VPS"},
             "dev_00000001": {"label": "PC"}, "here": {"label": "Ubuntu"}}
    import asyncio
    asyncio.run(km._declared(machines, named))
    assert set(machines) == {"here", "192.168.1.20", "vps.example.org"}      # a device id is not a host
    assert machines["192.168.1.20"]["online"] and not machines["vps.example.org"]["online"]


def test_sync_units_refuse_odd_names(mx):
    assert km.sync_units() == ["kno-sync"]
    assert km.set_sync_units(["kno-sync", "syncthing"]) == ["kno-sync", "syncthing"]
    with pytest.raises(ValueError):
        km.set_sync_units(["a; rm -rf ~"])
    with pytest.raises(ValueError):
        km.set_sync_units(["--user"])


def test_a_new_hub_watches_no_service_of_somebody_else(mx, monkeypatch):
    monkeypatch.setattr(km.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr(km.platform, "system", lambda: "Linux")
    monkeypatch.setattr(km, "_run", lambda args: "" if "cat" in args else "inactive")
    assert km.sync_state() == []
    km.set_sync_units(["syncthing"])
    assert km.sync_state() == [{"unit": "syncthing", "state": "inactive"}]


def test_unconfirmed_device_servers_are_not_this_servers():
    servers = [{"source": "X", "base": "http://device-dev_00000009-1.invalid", "ok": True, "count": 4,
                "added": False, "device": "dev_00000009"}]
    assert km._group(servers, [])["here"]["servers"] == []


def test_machines_route_is_owner_only(client):
    assert TestClient(client.app).get("/api/kokpit/machines").status_code == 401
    r = client.get("/api/kokpit/machines")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["machines"][0]["key"] == "here" and data["machines"][0]["role"] == "server"
    assert isinstance(data["sync"], list)


def test_a_machine_keeps_what_it_is_for(mx):
    km.set_label("nas.local", "NAS", "storage", "  Photos  and\nbackups ")
    assert km.labels()["nas.local"]["note"] == "Photos and backups"
    km.set_label("nas.local", "NAS", None)                   # no note given: the old one stays
    assert km.labels()["nas.local"]["note"] == "Photos and backups"


def test_this_servers_load_is_measured(tmp_path):
    s = km.stats(str(tmp_path))
    assert s["disk_total_gb"] >= s["disk_used_gb"] >= 0
    if Path("/proc/meminfo").exists():
        assert 0 < s["ram_used_gb"] <= s["ram_total_gb"] and 0 <= s["cpu"] <= 100 and s["up_s"] > 0


def test_an_engine_of_this_server_added_by_hand_is_not_another_machine():
    from maxxing import kokpit_machines as km
    got = km._group([{"added": True, "base": "http://127.0.0.1:30000", "ok": False}, {"added": True, "base": "http://192.168.1.9:8000", "ok": True}], [])
    assert set(got) == {km.HERE, "192.168.1.9"} and len(got[km.HERE]["servers"]) == 1
