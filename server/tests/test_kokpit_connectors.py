"""Connectors page: catalogue, keys into the vault, Google sign-in, plugins' skills and the import from Claude Code."""
from __future__ import annotations

import base64
import json
import os
import stat
import urllib.parse

import pytest

from maxxing import config, kokpit_connectors as kc, kokpit_plugins as kp, vault


class FakeStore:
    """The MCP store (engines/claude_mcp.py) as the connectors use it."""

    def __init__(self):
        self.list: list[dict] = []

    def servers(self):
        return self.list

    def add(self, name, spec, where):
        self.list.append({"name": name, "id": f"user::{name}", "spec": spec, "state": "unknown"})
        return {"id": f"user::{name}", "exposed": []}

    def remove(self, sid):
        self.list = [s for s in self.list if s["id"] != sid]


@pytest.fixture(autouse=True)
def _own_claude_dir(tmp_path, monkeypatch):
    """Claude Code's folder of the test, never the real ~/.claude."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))


@pytest.fixture
def store(mx, monkeypatch):
    s = FakeStore()
    monkeypatch.setattr(kc, "_mcp", lambda: s)
    return s


def test_the_catalogue_is_well_formed():
    cat = kc.catalog()
    ids = [c["id"] for c in cat]
    assert len(ids) == len(set(ids)) and len(ids) >= 60
    for c in cat:
        assert c["kind"] in ("remote", "local", "google", "url") and c["en"] and c["fr"], c["id"]
        if c["kind"] == "remote":
            assert c["url"].startswith("https://"), c["id"]
        if c["kind"] == "google":
            assert c["tools"] in kc.GOOGLE_SCOPES, c["id"]
        named = {f["name"] for f in c.get("fields", [])}
        used = set(kc.FIELD_RE.findall(" ".join([c.get("url", ""), *c.get("args", [])])))
        assert used <= named, c["id"]


def test_a_token_goes_to_the_vault_and_only_its_reference_to_the_store(store):
    out = kc.install("github", {"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_" + "x" * 30})
    assert out["auth"] == "token"
    spec = store.list[0]["spec"]
    assert spec["headers"] == {"Authorization": "Bearer ${GITHUB_PERSONAL_ACCESS_TOKEN}"}
    assert vault.get("GITHUB_PERSONAL_ACCESS_TOKEN") == "ghp_" + "x" * 30
    with pytest.raises(kc.ConnectorError) as e:
        kc.install("github", {})
    assert e.value.status == 409


def test_fields_fill_the_command_and_a_secret_field_is_a_vault_key(store):
    kc.install("postgres", {"POSTGRES_URL": "postgresql://u:p@db/x"})
    assert store.list[0]["spec"]["args"][-1] == "${POSTGRES_URL}" and vault.get("POSTGRES_URL").startswith("postgresql")
    kc.install("home-assistant", {"URL": "http://ha.local:8123", "HOME_ASSISTANT_TOKEN": "tok-1"})
    ha = store.list[1]["spec"]
    assert ha["url"] == "http://ha.local:8123/mcp_server/sse" and ha["type"] == "sse"
    with pytest.raises(kc.ConnectorError):
        kc.install("sqlite", {})                                # its file is required
    with pytest.raises(kc.ConnectorError):
        kc.install("custom-url", {"URL": "file:///etc/passwd"})
    with pytest.raises(kc.ConnectorError):
        kc.install("filesystem", {"FOLDER": "a\nb"})


def test_google_signs_in_once_and_serves_the_services_switched_on(store, monkeypatch, tmp_path):
    monkeypatch.setenv("WORKSPACE_MCP_CREDENTIALS_DIR", str(tmp_path / "creds"))
    with pytest.raises(kc.ConnectorError):
        kc.google_start()                                       # no OAuth client yet
    client = {"installed": {"client_id": "123-abc.apps.googleusercontent.com", "client_secret": "sec-1"}}
    assert kc.google_client(json.dumps(client))["client"] is True
    start = kc.google_start(["gmail"])
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(start["url"]).query)
    assert q["redirect_uri"] == [kc.GOOGLE_REDIRECT] and q["code_challenge_method"] == ["S256"]
    assert "https://www.googleapis.com/auth/gmail.modify" in q["scope"][0] and q["access_type"] == ["offline"]
    with pytest.raises(kc.ConnectorError):                      # another sign-in's address
        kc.google_finish(start["key"], f"{kc.GOOGLE_REDIRECT}?state=other&code=c")
    sent = {}
    monkeypatch.setattr(kc, "_post_form", lambda url, data: sent.update(data) or
                        {"access_token": "at", "refresh_token": "rt", "expires_in": 3600, "scope": "openid"})
    monkeypatch.setattr(kc, "_email", lambda tok: "me@example.org")
    st = kc.google_finish(start["key"], f"{kc.GOOGLE_REDIRECT}?state={start['key']}&code=abc")
    assert sent["code"] == "abc" and sent["code_verifier"] and st["account"] == "me@example.org"
    f = tmp_path / "creds" / "me@example.org.json"
    assert json.loads(f.read_text())["refresh_token"] == "rt" and stat.S_IMODE(os.stat(f).st_mode) == 0o600
    g = next(s for s in store.list if s["name"] == "google")
    assert g["spec"]["args"][-1] == "gmail" and g["spec"]["env"]["GOOGLE_OAUTH_CLIENT_SECRET"] == "${GOOGLE_OAUTH_CLIENT_SECRET}"
    kc.install("google-drive", {})                              # a second service: the same server, one more tool
    g = next(s for s in store.list if s["name"] == "google")
    assert g["spec"]["args"][-2:] == ["gmail", "drive"]
    on = {c["id"]: c["installed"] for c in kc.overview()["connectors"]}
    assert on["google-gmail"] and on["google-drive"] and not on["google-docs"]
    kc.google_forget()
    assert not f.exists() and not any(s["name"] == "google" for s in store.list)


def _bundle(files: dict) -> dict:
    return {"files": {k: base64.b64encode(v if isinstance(v, bytes) else json.dumps(v).encode()).decode()
                      for k, v in files.items()}}


def test_a_pc_bundle_keeps_only_known_files_and_reads_its_servers():
    b = kp.check_bundle(_bundle({
        "claude.json": {"mcpServers": {
            "ctx": {"type": "http", "url": "https://mcp.context7.com/mcp"},
            "pw": {"command": "cmd", "args": ["/c", "npx", "@playwright/mcp"]},
            "win": {"command": "C:\\Python\\python.exe", "args": ["x.py"]},
            "half": {"command": "cmd", "args": ["/c"]}}},
        "skills/hello/SKILL.md": b"---\nname: hello\ndescription: Says hello\n---\nHi",
        "../../etc/passwd": b"x", "skills/../secret": b"x", "settings.json": b"{}"}))
    assert set(b["files"]) == {"claude.json", "skills/hello/SKILL.md"}
    items = kp._mcp_items(b)
    assert items["pw"]["config"]["command"] == "npx" and items["pw"]["works_here"]
    assert items["win"]["works_here"] is False
    assert kp._skill_items(b)["hello"]["description"] == "Says hello"


def test_import_writes_skills_without_overwriting_and_secrets_go_to_the_vault(mx, monkeypatch):
    added = []
    from maxxing import mcp
    monkeypatch.setattr(mcp, "add", lambda name, spec, where: added.append((name, spec)), raising=False)
    skills = config.claude_dir() / "skills"
    (skills / "hello").mkdir(parents=True)
    (skills / "hello" / "SKILL.md").write_text("mine")
    b = kp.check_bundle(_bundle({
        "claude.json": {"mcpServers": {"api": {"command": "npx", "args": ["x"], "env": {"API_KEY": "k" * 32}}}},
        "skills/hello/SKILL.md": b"---\nname: hello\n---\nimported", "skills/hello/ref/a.txt": b"A"}))
    out = kp.apply(b, {"mcp": ["api"], "skills": ["hello"]})
    assert out["skills"] == ["hello-imported"] and (skills / "hello" / "SKILL.md").read_text() == "mine"
    assert (skills / "hello-imported" / "ref" / "a.txt").read_text() == "A"
    name, spec = added[0]
    assert name == "api" and spec["env"]["API_KEY"] == "${MCP_API_API_KEY}" and vault.get("MCP_API_API_KEY") == "k" * 32


def test_plugin_ids_and_sources_are_checked(mx, monkeypatch):
    ran = []
    monkeypatch.setattr(kp, "_claude", lambda *a, **k: ran.append(a) or "")
    kp.install("ponytail@ponytail")
    kp.add_marketplace("https://github.com/DietrichGebert/ponytail.git")
    assert ran == [("install", "ponytail@ponytail", "--scope", "user"), ("marketplace", "add", "DietrichGebert/ponytail")]
    for bad in ("--help", "a b", "x;rm"):
        with pytest.raises(kp.PluginError):
            kp.install(bad)
    for bad in ("file:///etc", "--x/y", "-u/evil"):
        with pytest.raises(kp.PluginError):
            kp.add_marketplace(bad)


def test_the_skills_of_enabled_plugins_reach_the_other_harnesses(mx):
    d = config.claude_dir()
    on, off = d / "plugins" / "cache" / "on", d / "plugins" / "cache" / "off"
    for p in (on, off):
        (p / "skills").mkdir(parents=True)
    (d / "plugins" / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {"a@m": [{"installPath": str(on)}], "b@m": [{"installPath": str(off)}]}}))
    (d / "settings.json").write_text(json.dumps({"enabledPlugins": {"a@m": True, "b@m": False}}))
    assert kp.plugin_skill_dirs() == [on / "skills"]
    from maxxing.engines import skills
    assert on / "skills" in skills.folders(str(config.workspace()))
