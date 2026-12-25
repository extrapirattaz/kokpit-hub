"""Pi helper: runs a Harness turn with the Pi coding agent (`pi`) and Hugging Face's Oppi extension.

    python -m maxxing.engines pi                (Harness's helper protocol: engines/helper.py)

Each message is one `pi --mode json -p` run, the message on its stdin. Its JSON lines become Harness events: the session
id first, then per model step its text / thinking / tool calls with the step's tokens (`message_end`), the tools' results
and `agent_settled`, its end of turn. It says tokens; the cost is an estimate at list prices (engines/pricelist.py).

Oppi (assets/oppi.ts, huggingface/oppi 94b1db2, Apache-2.0, unchanged) replaces Pi's four tools and its system prompt; it
is the only extension loaded, and a short internal call runs without it.

Its own: each Harness thread gets a Pi folder of its own (<state>/engines/pi/homes/<thread>: PI_CODING_AGENT_DIR) with
its sessions, its instructions (AGENTS.md) and `models.json`, which names the provider and the model of the turn; the key
stays in the environment. Pi asks nothing before it runs a tool: what a turn may do is Harness's walls in Sandbox mode
(CAPS `rules: "sandbox"`); a short internal call has no tools. Stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

from maxxing import providers
from maxxing.engines import contract, helper, pricelist

ID, LABEL = "pi", "Pi + Oppi"
PROTOCOL = 2
PROVIDERS = ("openrouter", *providers.LOCAL_PROVIDER_IDS)                 # key providers it accepts (providers.KEY_PROVIDERS)
CAPS: dict = {
    "vendor": "Earendil Works, Hugging Face", "status": "beta", "rules": "sandbox", "auth": ["api_key"], "resume": True, "steer": True,
    "inject": False, "aside": False, "plan_mode": False, "approvals": False, "modes": ["bypass", "sandbox"],
    "sandbox": "harness", "memory": "injected", "skills": True, "mcp": False, "cost": "estimated", "quotas": False,
    "effort": [], "models": "provider", "images": False, "thinking": True, "agents": True, "oneshot": True,
    "via": list(providers.LOCAL_PROVIDER_IDS), "subagents": False, "ask_user": False, "voice": True,
    "permissions": [
        {"id": "none", "name": "No permission system", "kind": "full", "default": True},
    ],
}
BIN_ENV, BIN_PATH = "MAXXING_PI_BIN", "npm/node_modules/.bin/pi"
FORWARDED_ENV = (BIN_ENV, "FAKE_PI_DIR", "MAXXING_PRICES_URL")
PIN = "1.11.0"                               # the Pi version Harness was tested with
PACKAGE = "@earendil-works/pi-coding-agent"
NODE_MIN = (22, 19, 0)                       # what that version asks of Node.js
ADAPTER_VERSION = "1"
COST_KIND = "estimated"
DEFAULT_MODEL = "openrouter/openai/gpt-4.1-mini"   # Kokpit: every turn gets a local model anyway (engines.local_only)
VENDOR_MODELS = "openrouter/openai/"
WINDOW = 128_000
API_DOMAINS = ["openrouter.ai"]
OPPI = Path(__file__).resolve().parent.parent / "assets" / "oppi.ts"
NOTE = ["Hugging Face's Oppi extension is always on: its tools and its instructions replace Pi's.",
        "Its cost is an estimate at list prices, from the tokens it reports.",
        "MCP servers are not given to it yet."]

TOOLS: dict[str, tuple[str, dict[str, str]]] = {
    "bash": ("shell", {}),
    "read": ("read", {"path": "file_path"}),
    "write": ("write", {"path": "file_path"}),
    "edit": ("edit", {"path": "file_path"}),
    "grep": ("search", {}), "find": ("search", {}), "ls": ("search", {}),
}


def install(version: str = PIN) -> tuple[bool, str]:
    """Install the pinned Pi (npm, no install scripts)."""
    have = helper.node_version(helper.node())
    if have < NODE_MIN:
        need = ".".join(map(str, NODE_MIN))
        return False, f"{LABEL} needs Node.js {need} or newer (found: {'.'.join(map(str, have)) or 'none'})"
    return helper.npm_install(sys.modules[__name__], f"{PACKAGE}@{version}", version)


def models_json(model: str) -> dict:
    """Pi's custom provider for this turn: the provider's OpenAI-compatible API, its key read from the environment."""
    pid, _, name = model.partition("/")
    p = providers.get(pid) or {}
    if not name or not p.get("openai"):
        return {"providers": {}}             # not a model of a provider it accepts: Pi says so itself
    window = (providers.local_context_window(pid, name) if providers.is_local_provider(pid) else None) or WINDOW
    return {"providers": {"harness": {
        "baseUrl": p["openai"], "apiKey": f"${p['env']}", "api": "openai-completions",
        "models": [{"id": name, "contextWindow": window, "maxTokens": min(32768, window // 4)}]}}}


def setup(run: "helper.Run") -> dict[str, str]:
    """Per helper process: Pi's environment, its folder for this thread, its instructions and its model."""
    h = helper.thread_home(run)
    (h / "AGENTS.md").write_text(helper.instructions(run))
    (h / "models.json").write_text(json.dumps(models_json(run.model)))
    shutil.copyfile(OPPI, h / "oppi.ts")     # in the thread's home: readable inside the walls too
    return {**os.environ, "PI_CODING_AGENT_DIR": str(h), "PI_OFFLINE": "1"}


def cleanup(run: "helper.Run") -> None:
    if run.spec.ephemeral:                   # a short call leaves nothing behind
        helper.forget_home(run)


class Turn(helper.Turn):
    """One user message run by `pi --mode json`."""

    LOST = re.compile(r"No session found", re.I)

    def argv(self, binary: str) -> list[str]:
        # the folder's own extensions and settings are code Harness did not install: never loaded (--no-approve)
        a = [binary, "--mode", "json", "-p", "--no-approve", "--no-extensions", "--no-mcp",
             "--provider", "harness", "--model", self.model.partition("/")[2]]
        if self.spec.only_kinds is not None:
            a.append("--no-tools")
        else:
            a += ["--extension", str(helper.thread_home(self.run) / "oppi.ts")]
        return a + (["--session", self.thread] if self.thread else [])

    def on(self, ev: dict) -> None:
        t = ev.get("type")
        if t == "session":
            self.thread = ev.get("id") or self.thread
        elif t == "message_end" and (ev.get("message") or {}).get("role") == "assistant":
            self.step(ev["message"])
        elif t == "tool_execution_end":
            parts = (ev.get("result") or {}).get("content") or []
            text = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))
            helper.emit(contract.ev("tool_result", tool_use_id=str(ev.get("toolCallId") or ""),
                                    text=contract.clip_text(text), is_error=bool(ev.get("isError"))))
        elif t == "auto_retry_start":
            self.errors.clear()              # the step that failed is tried again: not the turn's end
        elif t == "agent_settled":
            self.finished = True
            self.interrupted = self.interrupted or bool(ev.get("aborted"))
            for e in self.errors:
                helper.emit(contract.ev("assistant", text=f"API Error ({ID}): {e[:1500]}", error=ID))

    def step(self, m: dict) -> None:
        """One answer of the model: its tokens first (what follows belongs to that call), then its content."""
        u = m.get("usage") or {}
        got = contract.usage(u.get("input"), u.get("output"), u.get("cacheRead"), u.get("cacheWrite"))
        if any(got.values()):
            for k, v in got.items():
                self.usage[k] += v
            helper.emit(contract.ev("usage", model=self.model, **got))
        for c in m.get("content") or []:
            kind = c.get("type")
            if kind == "text" and str(c.get("text") or "").strip():
                self.text = c["text"].strip()
                helper.emit(contract.ev("assistant", text=self.text))
            elif kind == "thinking" and str(c.get("thinking") or "").strip():
                helper.emit(contract.ev("thinking", text=c["thinking"].strip()))
            elif kind == "toolCall":
                name = str(c.get("name") or "tool")
                what, fields = TOOLS.get(name, ("other", {}))
                raw = c.get("arguments") if isinstance(c.get("arguments"), dict) else {}
                inp = {fields.get(k, k): v for k, v in raw.items()}
                path = inp.get("file_path")
                helper.emit(contract.tool_use(str(c.get("id") or ""), name, what, inp,
                                              paths=[path] if what in contract.WRITE_KINDS and isinstance(path, str) else []))
        if m.get("stopReason") == "error" and not self.interrupted:
            self.errors = [str(m.get("errorMessage") or "Pi error")[:2000]]
        self.spend(pricelist.cost_of(self.model, self.usage))


class Driver(helper.HelperEngine):
    """Harness's walls apply what a Policy shapes, in Sandbox mode only (helper.HelperEngine.enforces)."""
    id, label = ID, LABEL

    def estimate_cost(self, model: str, usage: dict) -> float:
        return pricelist.cost_of(model, usage)


helper.fill(globals())

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))             # noqa: F821 - given by helper.fill
