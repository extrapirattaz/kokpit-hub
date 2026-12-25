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
            "half": {"command": "cmd", "args": ["/c"]},
            "slash": {"command": "python", "args": ["D:/tools/x.py"]},
            "loop": {"type": "http", "url": "http://127.0.0.1:8000/mcp"}}},
        "codex.toml": b"""model = "x"
[mcp_servers.docs]
url = "https://docs.example.com/mcp"
bearer_token_env_var = "DOCS_TOKEN"
[mcp_servers.pw]
command = "other"
[mcp_servers.off]
command = "npx"
enabled = false
""",
        "skills/hello/SKILL.md": b"---\nname: hello\ndescription: Says hello\n---\nHi",
        "../../etc/passwd": b"x", "skills/../secret": b"x", "settings.json": b"{}"}))
    assert set(b["files"]) == {"claude.json", "codex.toml", "skills/hello/SKILL.md"}
    items = kp._mcp_items(b)
    assert items["pw"]["config"]["command"] == "npx" and items["pw"]["works_here"]
    assert not any(items[n]["works_here"] for n in ("win", "slash", "loop"))
    assert items["docs"]["origin"] == "Codex" and items["docs"]["config"]["headers"] == {"Authorization": "Bearer ${DOCS_TOKEN}"}
    assert "off" not in items
    assert kp._mcp_items({**b, "from": "server"})["loop"]["works_here"]            # read on this machine: it works here


def test_an_import_done_again_changes_nothing_and_never_takes_what_is_yours(mx, monkeypatch):
    skills = config.claude_dir() / "skills"
    (skills / "mine").mkdir(parents=True)
    (skills / "mine" / "SKILL.md").write_text("mine")

    def bring(name: str, **files: bytes) -> str:
        return kp.add_one(kp.check_bundle(_bundle({f"skills/{name}/{k.replace('_', '.')}": v for k, v in files.items()})), "skills", name)
    assert bring("mine", SKILL_md=b"theirs") == "kept" and (skills / "mine" / "SKILL.md").read_text() == "mine"
    assert bring("hello", SKILL_md=b"1", old_txt=b"x") == "added"
    (skills / "hello" / "__pycache__").mkdir()                                     # what running it leaves
    (skills / "hello" / "__pycache__" / "a.pyc").write_bytes(b"x")
    assert bring("hello", SKILL_md=b"1", old_txt=b"x") == "same"
    assert bring("hello", SKILL_md=b"2") == "updated" and not (skills / "hello" / "old.txt").exists()
    (skills / "hello" / "SKILL.md").write_text("changed here")
    assert bring("hello", SKILL_md=b"3") == "kept" and (skills / "hello" / "SKILL.md").read_text() == "changed here"
    assert bring("pdf", SKILL_md=b"x", LICENSE_txt=b"not to be kept outside the Services") == "reserved"
    with pytest.raises(kp.PluginError):
        bring("empty", readme_md=b"x")
    monkeypatch.setattr(kp, "SKILL_BYTES_MAX", 10)
    with pytest.raises(kp.PluginError):
        bring("big", SKILL_md=b"x" * 11)
    assert not (skills / "big").exists()


def test_the_largest_skill_fits_in_a_request():
    from maxxing import bodylimit
    assert bodylimit.cap_for("POST", "/api/kokpit/connectors/import/one", True) > kp.SKILL_BYTES_MAX * 4 / 3 + 1024 * 1024


def test_a_server_is_imported_without_claude_code_and_its_secret_goes_to_the_vault(mx, monkeypatch):
    from maxxing import mcp
    from maxxing.engines import claude_mcp
    monkeypatch.setattr(claude_mcp, "_bin", lambda: "/nowhere/claude")
    monkeypatch.setattr(claude_mcp, "check", lambda *a, **k: {})
    b = kp.check_bundle(_bundle({"claude.json": {"mcpServers": {
        "api": {"command": "npx", "args": ["x"], "env": {"API_KEY": "k" * 32}}, "win": {"command": "C:\\x.exe"}}}}))
    assert kp.add_one(b, "mcp", "api") == "added" and kp.add_one(b, "mcp", "api") == "same"
    server, = [s for s in mcp.servers() if s["name"] == "api"]
    saved = json.loads(claude_mcp._cfg_path().read_text())["mcpServers"]["api"]
    assert saved["env"]["API_KEY"] == "${MCP_API_API_KEY}" and vault.get("MCP_API_API_KEY") == "k" * 32
    with pytest.raises(kp.PluginError):
        kp.add_one(b, "mcp", "win")                                                # only works on that PC
    mcp.remove(server["id"])
    assert not any(s["name"] == "api" for s in mcp.servers())


def test_this_servers_own_claude_code_and_codex_are_read(mx, monkeypatch, tmp_path):
    monkeypatch.setattr(kp.Path, "home", lambda: tmp_path)
    for folder, name in ((".claude/skills", "a"), (".claude/skills/synced/me", "b"), (".codex/skills", "c"),
                         (".codex/skills", "a"), (".agents/skills", "d"), (".agents/skills", ".system")):
        (tmp_path / folder / name).mkdir(parents=True)
        (tmp_path / folder / name / "SKILL.md").write_text(folder)
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {"x": {"command": "one"}}, "projects": {
        "/p": {"mcpServers": {"x": {"command": "two"}, "y": {"command": "three"}}}}}))
    p = kp.preview(None)
    assert [s["name"] for s in p["skills"]] == ["a", "b", "c", "d"]
    assert {m["name"]: m["target"].strip() for m in p["mcp"]} == {"x": "one", "y": "three"}
    assert kp.add_one(None, "skills", "a") == "added"
    assert (config.claude_dir() / "skills" / "a" / "SKILL.md").read_text() == ".claude/skills"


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


def test_a_plugin_already_here_is_not_imported_again(mx, monkeypatch):
    """`claude plugin list --json` gives a plain list, {"installed": ...} only with --available."""
    monkeypatch.setattr(kp, "_market_items", lambda b: {"m": {"source": "o/m"}})
    monkeypatch.setattr(kp, "_plugin_items", lambda b: {"a@m": {"id": "a@m"}, "b@m": {"id": "b@m"}})
    monkeypatch.setattr(kp, "marketplaces", lambda: [{"name": "m"}])
    monkeypatch.setattr(kp, "_json", lambda *a: [{"id": "a@m", "enabled": True}])
    assert {p["id"]: p["exists"] for p in kp.preview({"files": {}})["plugins"]} == {"a@m": True, "b@m": False}


@pytest.fixture
def cli(mx, monkeypatch):
    """`claude plugin`, as far as it matters here: what was asked, and the notes it keeps in its folder."""
    asked: list[tuple] = []
    notes = config.claude_dir() / "plugins"

    def run(*args, **_):
        asked.append(args)
        notes.mkdir(parents=True, exist_ok=True)
        markets = config.read_json(notes / "known_marketplaces.json", {})
        plugins = config.read_json(notes / "installed_plugins.json", {}).get("plugins", {})
        if args[:2] == ("marketplace", "add"):
            markets[json.loads((kp.Path(args[2]) / ".claude-plugin" / "marketplace.json").read_text())["name"]] = {"installLocation": args[2]}
        elif args[0] == "install":
            name, _, market = args[1].partition("@")
            plugins[args[1]] = [{"installPath": str(kp.Path(markets[market]["installLocation"]) / "plugins" / name)}]
        elif args[0] == "uninstall":
            plugins.pop(args[1])
        config.write_json(notes / "known_marketplaces.json", markets)
        config.write_json(notes / "installed_plugins.json", {"plugins": plugins})
        return ""
    monkeypatch.setattr(kp, "_claude", run)
    return asked


def _desktop(name: str, **files: bytes) -> dict:
    return kp.check_bundle({"files": {f"desktop/{name}/{k}": base64.b64encode(v).decode() for k, v in {
        ".claude-plugin/plugin.json": json.dumps({"name": name, "version": "1.0"}).encode(), **files}.items()}})


def test_a_plugin_of_the_desktop_app_is_copied_then_installed(cli):
    root = config.claude_dir() / kp.DESKTOP
    legal = _desktop("legal", **{"skills/nda/SKILL.md": b"x", "hooks/run.sh": b"#!/bin/sh\n", ".mcp.json": b'{"mcpServers": {}}'})
    assert kp.add_one(legal, "desktop", "legal") == "added"
    assert cli == [("marketplace", "add", str(root)), ("install", "legal@claude-desktop", "--scope", "user")]
    assert os.stat(root / "plugins" / "legal" / "hooks" / "run.sh").st_mode & stat.S_IXUSR
    assert kp.add_one(legal, "desktop", "legal") == "same" and len(cli) == 2
    assert kp.add_one(_desktop("data"), "desktop", "data") == "added"
    listed = json.loads((root / ".claude-plugin" / "marketplace.json").read_text())
    assert [(p["name"], p["source"], p["version"]) for p in listed["plugins"]] == [("data", "./plugins/data", "1.0"), ("legal", "./plugins/legal", "1.0")]
    assert sum(a[0] == "marketplace" for a in cli) == 1
    assert kp.add_one(_desktop("legal"), "desktop", "legal") == "updated"                 # a file gone there goes here
    assert not (root / "plugins" / "legal" / ".mcp.json").exists() and cli[-2:] == [
        ("uninstall", "legal@claude-desktop"), ("install", "legal@claude-desktop", "--scope", "user")]


def test_a_desktop_plugin_never_takes_the_place_of_another(cli):
    notes = config.claude_dir() / "plugins"
    notes.mkdir(parents=True)
    (notes / "installed_plugins.json").write_text(json.dumps({"plugins": {"data@knowledge-work-plugins": [{"installPath": "/x"}]}}))
    assert kp.add_one(_desktop("data"), "desktop", "data") == "kept"
    assert kp.add_one(_desktop("docs", **{"skills/pdf/LICENSE.txt": b"not outside the Services"}), "desktop", "docs") == "reserved"
    for name, files in (("../up", {}), ("a", {"files": {"desktop/a/x": ""}})):
        with pytest.raises(kp.PluginError):
            kp.add_one(files or _desktop("a"), "desktop", name)
    assert "desktop/a/../../x" not in kp.check_bundle({"files": {"desktop/a/../../x": ""}})["files"] and cli == []


def test_this_servers_own_desktop_plugins_are_found(cli, monkeypatch, tmp_path):
    monkeypatch.setattr(kp.Path, "home", lambda: tmp_path)
    for folder, name in ((".config/Claude/rpm/o/a/plugin_1", "legal"), (".claude/plugins/synced/me/1", "legal"), (".claude/plugins/synced/me/2", "data")):
        (tmp_path / folder / ".claude-plugin").mkdir(parents=True)
        (tmp_path / folder / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": name, "version": folder}))
    assert [p["name"] for p in kp.preview(None)["desktop"]] == ["data", "legal"]
    assert kp.add_one(None, "desktop", "legal") == "added"
    assert "rpm" in (config.claude_dir() / kp.DESKTOP / "plugins" / "legal" / ".claude-plugin" / "plugin.json").read_text()


def test_the_servers_of_plugins_reach_the_other_harnesses(cli):
    from maxxing.engines import contract, mcp_bridge
    servers = {"own": {"command": "uvx", "args": ["${CLAUDE_PLUGIN_ROOT}/x.py"]}, "sign-in": {"type": "http", "url": "https://x/mcp"},
               "key": {"url": "https://y/mcp", "headers": {"X": "1"}}, "asks": {"command": "x", "args": ["${user_config.a}"]}}
    kp.add_one(_desktop("tools", **{".mcp.json": json.dumps({"mcpServers": servers}).encode()}), "desktop", "tools")
    got = kp.plugin_servers()
    assert sorted(got) == ["key", "own"]
    assert got["own"]["args"] == [str(config.claude_dir() / kp.DESKTOP / "plugins" / "tools" / "x.py")]

    def turn(strict: bool) -> dict:
        spec = contract.TurnSpec(session="s", cwd=str(config.workspace()), mcp_strict=strict)
        return mcp_bridge.servers(spec, str(config.workspace()), "opencode")[0]
    assert "own" in turn(False) and "own" not in turn(True)
    (config.claude_dir() / "settings.json").write_text(json.dumps({"enabledPlugins": {"tools@claude-desktop": False}}))
    assert kp.plugin_servers() == {}
