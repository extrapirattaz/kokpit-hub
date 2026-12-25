"""kokpit_memory: the memory provider switch (files / kno / off)."""
from __future__ import annotations

# `mcp` is imported inside the tests: imported at collection, before `mx` sets the workspace, it leaves the
# engine registry empty for the whole run.
from maxxing import cli, config, kokpit_memory, memory_review
from maxxing.sessions import spawn

CLAUDE = b"# Level\r\n\r\n@memory.md\r\nSee @memory.md for details.\r\n"


def _workspace(mx):
    root = mx["ws"]
    topic = root / "projects/acme/topics/blog"
    topic.mkdir(parents=True)
    for d in (root, root / "projects/acme", topic):
        (d / "CLAUDE.md").write_bytes(CLAUDE)
    (root / "memory.md").write_bytes(b"- MEM-GLOBAL\n")
    return root, topic


def test_default_is_the_product_behaviour(mx):
    root, topic = _workspace(mx)
    assert kokpit_memory.provider() == "files" and kokpit_memory.note() == ""
    kokpit_memory.before_turn(str(topic), str(root))
    assert (topic / "CLAUDE.md").read_bytes() == CLAUDE
    assert "MEM-GLOBAL" in spawn.upper_memory(str(topic), str(root))


def test_off_detaches_and_files_restores_exactly(mx):
    root, topic = _workspace(mx)
    assert cli.main(["kokpit", "memory", "off"]) == 0
    text = (topic / "CLAUDE.md").read_bytes()
    assert b"\r\n<!-- kokpit: memory.md off -->\r\n" in text and b"See @memory.md for details." in text
    assert spawn.upper_memory(str(topic), str(root)) == ""
    assert memory_review.mode() == "off" and "memory.md" in kokpit_memory.note()
    assert (root / "memory.md").read_bytes() == b"- MEM-GLOBAL\n"
    assert cli.main(["kokpit", "memory", "files"]) == 0
    assert (topic / "CLAUDE.md").read_bytes() == CLAUDE


def test_a_topic_created_later_is_detached_at_its_turn(mx):
    root, topic = _workspace(mx)
    config.update_config(memory_provider="off")
    kokpit_memory.before_turn(str(topic), str(root))
    assert b"\n@memory.md" not in (topic / "CLAUDE.md").read_bytes()
    assert b"\n@memory.md" not in (root / "CLAUDE.md").read_bytes()


def test_kno_registers_the_server_first(mx, monkeypatch):
    from maxxing import mcp
    root, _ = _workspace(mx)
    added = []
    monkeypatch.setitem(mcp.__dict__, "servers", lambda: [])
    monkeypatch.setitem(mcp.__dict__, "add", lambda name, spec, where: added.append((name, spec, where)) or {"exposed": []})
    vault = mx["tmp"] / "my vault"
    vault.mkdir()
    assert cli.main(["kokpit", "memory", "kno", "--vault", str(vault)]) == 0
    name, spec, where = added[0]
    assert name == "kno" and where is None and f"'{vault.resolve()}'" in spec["command"]
    assert kokpit_memory.provider() == "kno"


def test_kno_failure_keeps_the_files(mx, monkeypatch):
    from maxxing import mcp
    root, topic = _workspace(mx)

    def refuse(*_):
        raise RuntimeError("no claude")

    monkeypatch.setitem(mcp.__dict__, "servers", lambda: [])
    monkeypatch.setitem(mcp.__dict__, "add", refuse)
    assert cli.main(["kokpit", "memory", "kno", "--vault", str(mx["tmp"])]) == 1
    assert cli.main(["kokpit", "memory", "kno", "--vault", str(mx["tmp"] / "missing")]) == 2
    assert kokpit_memory.provider() == "files" and (topic / "CLAUDE.md").read_bytes() == CLAUDE


def test_a_real_turn_gets_the_note_and_loses_the_import(client, topic, mx):
    from conftest import wait_idle
    from test_sessions import calls
    ws = mx["ws"]
    (ws / "memory.md").write_text("- MEM-GLOBAL\n")
    config.update_config(memory_provider="kno")
    s = client.post("/api/sessions", json={"path": topic, "message": "Hi NOTOOL"}).json()
    wait_idle(client, s["id"])
    argv = calls(mx)[-1]["argv"]
    system = argv[argv.index("--append-system-prompt") + 1]
    assert "kno_context" in system and "MEM-GLOBAL" not in system
    for folder in (ws / topic, ws):
        claude_md = folder / "CLAUDE.md"
        if claude_md.is_file():
            assert b"\n@memory.md" not in claude_md.read_bytes()


def test_the_mark_ends_a_description_as_the_import_does(tmp_path):
    """The mark was shown as the text of the project, and saving a description brought `@memory.md` back."""
    from maxxing import workspace
    f = tmp_path / "CLAUDE.md"
    f.write_bytes(b"# Project shop\n\nSells bread.\n\n" + kokpit_memory.DETACHED + b"\n\nMy own rules.\n")
    assert workspace.read_description(tmp_path) == "Sells bread."
    workspace._write_claude_md(tmp_path, "project", "shop", "Sells cakes.")
    text = f.read_text()
    assert "Sells cakes." in text and "My own rules." in text and "Sells bread." not in text
    assert kokpit_memory.DETACHED.decode() in text and "@memory.md" not in text
