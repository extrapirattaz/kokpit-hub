"""The reader of a turn in Rust (core/src/turn.rs, translate.rs) against the one in Python (runner.Runner._read), which
stays the reference: the same lines of Claude Code, usual ones then damaged at random, give the same journal and the same
figures. Where Rust gives up on a line, Python goes on from its state, as in a real turn.

The sessions' own tests cover the hand-over itself: KOKPIT_TEST_CORE=<program> pytest tests/test_sessions.py ..."""
from __future__ import annotations

import copy
import json
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import all_events, wait_for, wait_idle
from maxxing import config, kokpit_turn
from maxxing.sessions import runner, store

CORE = config.CODE / "core" / "bin" / f"kokpit-core-{platform.machine()}"
pytestmark = pytest.mark.skipif(not os.access(CORE, os.X_OK), reason="no kokpit-core for this machine")
# gives back what it was given: stands for the Python the reader becomes again
ECHO = "import os, sys; sys.stdout.buffer.write(os.fdopen(int(sys.argv[1]), 'rb').read())"
FIRST, CASES = int(os.environ.get("KOKPIT_TURN_FIRST") or 0), int(os.environ.get("KOKPIT_TURN_CASES") or 40)


def msg(*content, id="m1", model="claude-opus-5-5", **more) -> dict:
    return {"type": "assistant", "message": {"id": id, "model": model, "content": list(content), "usage": {
        "input_tokens": 3, "output_tokens": 25, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 7}}, **more}


def tool(name: str, id="t1", **q) -> dict:
    return {"type": "tool_use", "id": id, "name": name, "input": q}


def got(content, id="t1", **more) -> dict:
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": id, "content": content}]}, **more}


def system(subtype: str, **more) -> dict:
    return {"type": "system", "subtype": subtype, **more}


RESULT = {"type": "result", "subtype": "success", "is_error": False, "duration_ms": 1234, "num_turns": 2, "result": "Fini é 🚀",
          "total_cost_usd": 0.1234567891, "usage": {"input_tokens": 5, "output_tokens": 9, "cache_read_input_tokens": None},
          "modelUsage": {"claude-haiku-4-5": {"costUSD": 0.2, "contextWindow": 200000},
                         "claude-opus-5-5": {"costUSD": 0.01, "contextWindow": 1000000}}}
LINES = [
    system("init", cwd="/w", session_id="s", model="claude-opus-5-5", tools=["Bash"] * 400, mcp_servers=[
        {"name": "claude.ai Gmail", "status": "connected"}, {"name": "x", "source": "claudeai"}, {"name": "y"}],
        plugins=[{"name": "p", "path": "/p"}, {"name": "b", "path": "builtin"}]),
    system("init", cwd="/w", model="m"),
    msg({"type": "thinking", "thinking": "hmm\u2028x", "signature": "c2ln" * 900}, {"type": "text", "text": "Bonjour\x1c \u00a0"}),
    msg({"type": "text", "text": " \x1f\n "}), msg({"type": "text", "text": "Not signed in"}, id="", error="authentication_failed" * 9),
    msg({"type": "redacted_thinking", "data": "x" * 3000}, tool("Bash", command="ls  -la\n\t/x" * 30), id="m2"),
    msg(tool("Write", "t2", file_path="/w/a.py", content="é\n" * 15000), id="m3"),
    msg(tool("MultiEdit", "t3", file_path="/w/b.py", edits=[{"old_string": "a" * 20001, "new_string": "b"}, 3]), id="m4"),
    msg(tool("NotebookEdit", "t4", notebook_path="/w/n.ipynb", new_source="x"), tool("Read", "t5", file_path=""), id="m5"),
    msg(tool("Grep", "t6", pattern="a.*b", path="src"), tool("Glob", "t7", pattern="*"), tool("Skill", "t8", skill="s"), id="m6"),
    msg(tool("mcp__gmail__search_mail", "t9", query="q"), tool("mcp__odd", "t10"), tool("TodoWrite", "t11", todos=[1, 2]), id="m7"),
    msg(tool("Agent", "t12", description="Look", subagent_type="Explore"), tool("Other", "t13", file_path="/a/b/c.txt"), id="m8"),
    msg(tool("WebFetch", "t14", url="https://x"), tool("ToolSearch", "t15"), id="m9", model="<synthetic>"),
    msg(tool("Bash", "t16", command="sub"), {"type": "text", "text": "inside"}, id="m10", model="claude-haiku-4-5", parent_tool_use_id="t12"),
    got("ok"), got([{"type": "text", "text": "a"}, "b", {"type": "image", "source": {"data": "AAAA"}}, 5, None]),
    got({"a": [1, 2.5, "é"]}), got("€" * 20500), got(None, is_error=1), got("x", parent_tool_use_id="t12"), got("s", isSynthetic=True),
    got([{"type": "text", "text": "y" * 2500}, {"type": "image", "source": {"data": "A" * 5000}}], tool_use_result={"stdout": "z" * 3000}),
    {"type": "user", "message": {"content": "plain"}}, {"type": "stream_event", "event": {"delta": "x" * 50}},
    system("thinking_tokens", n=3), {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "resetsAt": 5}},
    system("task_started", task_id="b1", task_type="local_bash", description="npm  run dev", is_backgrounded=True, tool_use_id="t16"),
    system("task_started", task_id="a1", task_type="local_agent", subagent_type="Explore", owned_by_subagent=True),
    system("task_progress", task_id="a1", usage={"total_tokens": 12.7, "tool_uses": 3, "duration_ms": 9}, description="Reading", last_tool_name="Read"),
    system("task_updated", task_id="b1", patch={"status": "killed"}), system("task_updated", task_id="b1", patch={"is_backgrounded": True}),
    system("task_updated", task_id="b1", patch={"status": "pending"}),
    system("task_notification", task_id="b1", status="completed", summary="  done\n"), system("task_notification", task_id="zz", status="?"),
    system("background_tasks_changed", tasks=[{"task_id": "b1"}, {"task_id": 4}, "x"]), system("background_tasks_changed", tasks=[]),
    system("compact_boundary"), system("status", status="compacting"), system("status", compact_result="failed", compact_error=" no "),
    system("status", status=None), system("api_retry", attempt=1, max_retries=10, error="overloaded"),
    system("hook_response", hook_event="SessionStart", outcome="success", stdout='{"systemMessage": "\\u001b[1;32mhello\\u001b[0m\\n x"}'),
    system("hook_response", hook_event="Stop", outcome="error", stderr="\x1b[31mbad\x1b[0m\nmore"),
    system("hook_response", outcome="success", stdout='{"hookSpecificOutput": {"additionalContext": "\\n\\n  ctx é"}}'),
    system("hook_response", outcome="success", output="plain [31m \x1b[ text"), system("ui_status", text="Up", plugin="pony"), system("new_thing"),
    RESULT, {**RESULT, "origin": {"kind": "task-notification"}, "total_cost_usd": 0.05}, {**RESULT, "total_cost_usd": 5, "result": ""},
    {"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "errors": ["too much", "", None], "usage": None},
    {"type": "result", "is_error": False, "modelUsage": {}, "ttft_ms": 0, "credential_expires_at": 17e8},
    {"type": "control_request", "request_id": "r", "request": {"subtype": "hook_callback"}}, {"type": "keep_alive"}, {}, [1], 4,
]
ODD = [None, True, False, 0, 1, -3, 2.5, 1e22, "", "x", " é ", [], {}, [None], ["a", {"type": "text"}], {"type": "text", "text": 3}, "completed", "running"]


def damage(rnd: random.Random, value):
    """The same line with one thing in it replaced or removed."""
    value = copy.deepcopy(value)
    at = value
    for _ in range(rnd.randint(1, 6)):
        keys = list(at) if isinstance(at, dict) else list(range(len(at))) if isinstance(at, list) else []
        if not keys:
            break
        k = rnd.choice(keys)
        if rnd.random() < 0.35 or not isinstance(at[k], (dict, list)):
            if rnd.random() < 0.3:
                del at[k]
            else:
                at[k] = copy.deepcopy(rnd.choice(ODD))
            break
        at = at[k]
    return value


def text_of(rnd: random.Random, value) -> bytes:
    r = rnd.random()
    if r < 0.02:
        return rnd.choice([b"plain text", b"{broken", b'{"a": NaN}', b"  ", b"\xff\xfe{}", b'"str"', b'{"type": "assistant", "message": Infinity}'])
    raw = json.dumps(value, ensure_ascii=rnd.random() < 0.5, separators=rnd.choice([(",", ":"), (", ", ": ")]))
    return raw.encode("utf-8", "replace")


LIMITS: dict[str, list] = {}


@pytest.fixture(autouse=True)
def _limits(monkeypatch):
    now: list[str] = []
    new = runner.Runner.__init__
    monkeypatch.setattr(runner.Runner, "__init__", lambda self, sid: (now.append(sid), new(self, sid))[1])
    monkeypatch.setattr(type(runner.engines.driver("claude-code")), "record_limits",
                        lambda self, info: LIMITS.setdefault(now[-1], []).append(info))


class Taken(Exception):
    pass


def session(mx, tmp: Path, name: str, lines: bytes, hold: bool) -> tuple[runner.Runner, runner._Proc, runner.Attempt]:
    sid = store.new_id()
    store.create({"id": sid, "path": "", "csid": "c1", "thread_cost": {"csid": "c1", "total": 0.02, "estimated": 0.01}})
    f = tmp / name
    f.write_bytes(lines)
    p = subprocess.Popen(["cat", str(f)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace")
    r = runner.Runner(sid)
    r.raw_log, r.rest, r.turn_id = True, {}, "turn"
    pr = runner._Proc.of(p, r.driver.stream())
    r.proc, r.child = pr, p
    pr.sent()
    return r, pr, runner.Attempt(csid="c1", prev_total=0.02, t0=time.time())


def in_python(mx, tmp, lines: bytes, hold: bool) -> dict:
    r, pr, a = session(mx, tmp, "py", lines, hold)
    r.rest = None                                      # (not given to kokpit-core)
    a = r._read(pr, a, None, hold)
    return outcome(r, pr, a)


def in_rust(mx, tmp, lines: bytes, hold: bool, monkeypatch) -> tuple[dict, str]:
    r, pr, a = session(mx, tmp, "rs", lines, hold)
    taken: dict = {}

    def execv(program, argv):                          # another process instead of this one
        fd = int(argv[-1])
        state = json.loads(os.pread(fd, 1 << 28, 0))
        state["back"] = [sys.executable, "-c", ECHO]
        fds = [state["proc"][k] for k in ("stdin", "stdout", "stderr")]
        state["proc"]["pid"] = os.getppid()            # not its child here: seen as ended
        new = os.memfd_create("t", 0)
        os.write(new, json.dumps(state).encode())
        os.lseek(new, 0, os.SEEK_SET)
        run = subprocess.run([program, *argv[1:-1], str(new)], pass_fds=[new, *fds], capture_output=True, timeout=60)
        os.close(new)
        assert run.returncode == 0, run.stderr
        taken.update(json.loads(run.stdout), log=run.stderr.decode())
        raise Taken
    with monkeypatch.context() as m:
        m.setenv("KOKPIT_CORE", str(CORE))
        m.setattr(os, "execv", execv)
        m.setattr(pr.__class__, "start", lambda self: (_ for _ in ()).throw(Taken()))
        with pytest.raises(Taken):
            r._read(pr, a, None, hold)
    assert taken, "the turn was not given to kokpit-core"
    # what the real process does next, on the very state it received
    for k in ("stdin", "stdout", "stderr"):            # (the objects of `pr` close theirs)
        if (taken["proc"][k] or -1) >= 0:
            taken["proc"][k] = os.dup(taken["proc"][k])
    mem = os.memfd_create("t", 0)
    os.write(mem, json.dumps(taken).encode())
    os.lseek(mem, 0, os.SEEK_SET)
    r2 = runner.Runner(r.sid)
    r2.run_fd = None
    back = kokpit_turn.resume(r2, mem)
    a = r2._read_on(back)
    return outcome(r2, back["pr"], a), taken["why"]


def parsed(line: str):
    try:
        return json.loads(line, parse_constant=str)    # (NaN is not equal to itself)
    except ValueError:
        return line


def outcome(r: runner.Runner, pr: runner._Proc, a: runner.Attempt) -> dict:
    def lines(f: Path) -> list:
        out = [parsed(x) for x in f.read_text(encoding="utf-8").split("\n")] if f.exists() else []
        return [{k: v for k, v in x.items() if k != "at"} if isinstance(x, dict) else x for x in out]
    fields = {k: getattr(a, k) for k in kokpit_turn.TURN if k not in ("t0", "start_s", "first_s", "held")}
    if fields["result"]:
        fields["result"] = {k: v for k, v in fields["result"].items() if k != "at"}
    return {"journal": lines(store.log_path(r.sid)), "raw": lines(store.raw_log_path(r.sid)), **fields, "rc": a.rc,
            "held": [{k: v for k, v in json.loads(x).items() if k != "at"} for x in a.held], "timed": (a.start_s is None, a.first_s is None),
            "limits": LIMITS.pop(r.sid, []), "seen": pr.parser.seen, "inits": pr.inits, "tasks": pr.tasks, "agents": pr.agents,
            "turn_done": pr.turn_done, "owed": pr.owed}


def both(mx, tmp, monkeypatch, lines: list[bytes], hold=False) -> str:
    raw = b"\n".join(lines)                            # (the last one without its end of line)
    try:
        want = in_python(mx, tmp, raw, hold)
    except (TypeError, AttributeError, ValueError, KeyError):
        return "python fails"                          # on a line no version of Claude Code writes
    have, why = in_rust(mx, tmp, raw, hold, monkeypatch)
    for k in want:
        if k in ("journal", "raw", "held"):
            for x, y in zip(have[k], want[k]):
                if isinstance(x, dict) and isinstance(y, dict):
                    assert {i: x.get(i) for i in {*x, *y} if x.get(i) != y.get(i)} == {i: y.get(i) for i in {*x, *y} if x.get(i) != y.get(i)}, k
        assert have[k] == want[k], k
    return why


def test_the_usual_lines_are_read_in_rust_to_the_end(mx, tmp_path, monkeypatch):
    lines = [json.dumps(x, ensure_ascii=False).encode() for x in LINES]
    assert both(mx, tmp_path, monkeypatch, lines) == "exit"


def test_a_thread_that_was_lost_keeps_what_it_printed_aside(mx, tmp_path, monkeypatch):
    lines = [json.dumps(x).encode() for x in LINES if not (isinstance(x, dict) and x.get("subtype") == "init")]
    assert both(mx, tmp_path, monkeypatch, lines, hold=True) == "exit"


def test_a_question_before_a_tool_goes_to_python(mx, tmp_path, monkeypatch):
    asks = {"type": "control_request", "request_id": "r1", "request": {"subtype": "can_use_tool", "tool_name": "Bash", "input": {}}}
    lines = [json.dumps(x).encode() for x in (LINES[0], LINES[2], asks, LINES[5], RESULT)]
    assert both(mx, tmp_path, monkeypatch, lines) == "odd"


def test_damaged_lines_give_the_same_journal(mx, tmp_path, monkeypatch):
    for seed in range(FIRST, FIRST + CASES):
        rnd = random.Random(seed)
        lines = [text_of(rnd, damage(rnd, x) if rnd.random() < 0.15 else x) for x in rnd.choices(LINES, k=rnd.randint(5, 40))]
        try:
            both(mx, tmp_path, monkeypatch, lines, hold=rnd.random() < 0.3)
        except BaseException:
            print("seed", seed)
            raise


def test_the_state_of_another_version_is_given_back(mx, tmp_path, monkeypatch):
    fd = os.memfd_create("t", 0)
    os.write(fd, json.dumps({"back": [sys.executable, "-c", ECHO], "proc": {"stdin": None}, "keep": "é"}).encode())
    os.lseek(fd, 0, os.SEEK_SET)
    run = subprocess.run([str(CORE), "runner", "sid", str(fd)], pass_fds=[fd], capture_output=True, timeout=20)
    os.close(fd)
    state = json.loads(run.stdout)
    assert (state["why"], state["keep"], state["signals"]) == ("refused", "é", [])


@pytest.mark.parametrize("core", ["0", str(CORE)])
def test_a_message_added_while_the_answer_ends_gets_its_own_answer(mx, client, topic, monkeypatch, core):
    """Too late for the turn, Claude Code answers it in a turn of its own right after: read as such, not left for the
    next message, whose answer it would have taken."""
    monkeypatch.setenv("KOKPIT_CORE", core)
    monkeypatch.setenv("MAXXING_WARM_IDLE_S", "20")
    sid = client.post("/api/sessions", json={"path": topic, "message": "PAUSE NOTOOL first"}).json()["id"]
    wait_for(lambda: any(e["type"] == "init" for e in all_events(client, sid)))
    client.post(f"/api/sessions/{sid}/messages", json={"text": "NOTOOL added"})
    assert client.post(f"/api/sessions/{sid}/inject").json()["injected"] is True
    assert wait_idle(client, sid)["turns"] == 1
    client.post(f"/api/sessions/{sid}/messages", json={"text": "NOTOOL next"})
    assert wait_idle(client, sid)["turns"] == 2
    said = [(e["type"], e["text"].split()[-1]) for e in all_events(client, sid) if e["type"] in ("user", "assistant")]
    assert said == [("user", "first"), ("user", "added"), ("assistant", "first"), ("assistant", "added"),
                    ("user", "next"), ("assistant", "next")]


def test_every_turn_and_every_wait_of_a_kept_agent_is_read_in_rust(mx, client, topic, monkeypatch):
    monkeypatch.setenv("KOKPIT_CORE", str(CORE))
    monkeypatch.setenv("MAXXING_WARM_IDLE_S", "20")
    sid = client.post("/api/sessions", json={"path": topic, "message": "PAUSE NOTOOL 0"}).json()["id"]
    pid = wait_for(lambda: (store.read(sid) or {}).get("pid"))

    def rust() -> bool:
        return Path(os.readlink(f"/proc/{pid}/exe")) == CORE
    for n in range(1, 4):
        wait_for(lambda: store.read(sid)["state"] == "running" and rust(), 3)
        wait_idle(client, sid)
        wait_for(rust, 3)                              # kept for the next message
        client.post(f"/api/sessions/{sid}/messages", json={"text": f"PAUSE NOTOOL {n}"})
    assert wait_idle(client, sid)["turns"] == 4
    calls = [json.loads(x) for x in (mx["fake_dir"] / "calls.jsonl").read_text().splitlines()]
    assert [bool(c.get("continued")) for c in calls] == [False, True, True, True]


def test_messages_sent_at_any_moment_are_all_read_once(mx, client, topic, monkeypatch):
    """The process changes program at each turn and at each wait: a message, an addition or an interruption that arrives
    right then is neither lost nor given twice, and nothing is left behind."""
    monkeypatch.setenv("KOKPIT_CORE", os.environ.get("KOKPIT_CHAOS_CORE") or str(CORE))
    monkeypatch.setenv("MAXXING_WARM_IDLE_S", "0.7")       # the wait ends in the middle of things
    monkeypatch.setenv("MAXXING_TASK_SETTLE_S", "0.1")
    rnd = random.Random(int(os.environ.get("KOKPIT_CHAOS_SEED") or 1))
    sent: dict[str, list[str]] = {}

    def text(sid: str) -> str:
        sent[sid].append(f"M{sum(map(len, sent.values()))}.")
        return f"NOTOOL {rnd.choice(['', '', 'PAUSE '])}{sent[sid][-1]}"
    for _ in range(5):
        words = {"new": []}
        sent.update(words)
        first = text("new")
        sent[client.post("/api/sessions", json={"path": topic, "message": first}).json()["id"]] = sent.pop("new")
    for _ in range(90):
        sid = rnd.choice(list(sent))
        assert client.post(f"/api/sessions/{sid}/messages", json={"text": text(sid)}).status_code == 200
        if rnd.random() < 0.5:
            client.post(f"/api/sessions/{sid}/{rnd.choice(['inject', 'steer'])}")
        time.sleep(rnd.choice([0, 0.02, 0.1, 0.3]))
    said = {}
    for sid in sent:
        state = wait_idle(client, sid, 60)
        assert state["error"] is None and state["state"] == "idle", state
        said[sid] = "\n".join(e["text"] for e in all_events(client, sid) if e["type"] == "user")
    given = "\n".join(json.loads(x)["prompt"] for x in (mx["fake_dir"] / "calls.jsonl").read_text().splitlines())
    lost = {w: (said[sid].count(w), given.count(w)) for sid, words in sent.items() for w in words}
    assert set(lost.values()) == {(1, 1)}, {w: n for w, n in lost.items() if n != (1, 1)}
    left = [p for p in Path("/proc").glob("[0-9]*/cmdline") if any(s in read_or_nothing(p) for s in sent)]
    wait_for(lambda: not [p for p in left if read_or_nothing(p)], 10)
    assert "read by Python" not in (mx["state"] / "logs" / "runner.log").read_text()


def read_or_nothing(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""


def test_an_interruption_as_the_turn_ends_does_not_stop_the_message_it_was_for(mx, monkeypatch):
    """SIGUSR1 while the process becomes Python again: the turn is over, the steered message is simply the next one."""
    sid = store.new_id()
    store.create({"id": sid, "path": "", "steer_turn": "t1", "queue": [{"text": "mine", "steer": True}]})
    r = runner.Runner(sid)
    r.turn_id, r.current = "t1", {"text": "before"}
    r.proc = type("P", (), {"stream": True, "alive": lambda self: True, "stdin": type("S", (), {"closed": False})()})()
    r.on_steer()
    assert r.steer_pending
    assert r._pop(None)["text"] == "mine" and not r.steer_pending and not r.interrupted


def test_a_state_that_cannot_be_read_back_ends_the_session_with_an_error(mx):
    sid = store.new_id()
    store.create({"id": sid, "path": "", "state": "running"})
    fd = os.memfd_create("t", 0)
    os.write(fd, b'{"keep": "?"}')
    os.lseek(fd, 0, os.SEEK_SET)
    assert runner.main(["runner", sid, str(fd)]) == 1
    assert store.read(sid)["state"] == "error"
