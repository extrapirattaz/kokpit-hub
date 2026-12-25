"""Providers: who the models are paid to (Settings -> Providers). Data only: adding one is one entry of PROVIDERS.

Three notions, kept apart (docs/dev/ENGINES.md):
  provider   how the AI is paid: a subscription (Claude, ChatGPT: the engine signs in itself) or an API key;
  engine     the coding agent that works (engines/): it says which providers it accepts (`engines` of each entry);
  model      `provider/model` for a provider other than the engine's own (engines.provider_of).

A key provider uses the vault entry the user SELECTED for it (`config.providers.<id>.key`): the keys of the vault are
listed in Settings -> Providers, never taken without being chosen. The turn of an engine gets that value under the
name the engine reads (`env`), whatever the vault entry is called.

Stdlib only: imported by the turn runner (through spawn).
"""
from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request

# The KEY providers: an API key of the vault, usable by every engine whose module names it (`PROVIDERS = (...)`).
# A SUBSCRIPTION belongs to its engine (the engine signs in itself): the engine's module declares it
# (`SUBSCRIPTION = {id, label, url, quota}`), so adding an engine never edits this file.
# env       the variable the engines read for this key
# anthropic / openai   its Anthropic- / OpenAI-compatible API (an engine with its own provider goes through it)
# quota     how its remaining usage is read (usage()): the engine's own (a subscription) | openrouter | "" (not shown)
# catalog   public list of its models (Settings -> Engine, favourites): a URL, or "models.dev" (a vendor's own API:
#           its models and their prices come from the public models.dev catalogue, engines/pricelist.direct)
# The ids of the vendors' own APIs are the ones models.dev (and OpenCode) know them by.
KEY_PROVIDERS: list[dict] = [
    {"id": "openrouter", "label": "OpenRouter", "kind": "key", "env": "OPENROUTER_API_KEY",
     "anthropic": "https://openrouter.ai/api", "openai": "https://openrouter.ai/api/v1", "quota": "openrouter",
     "catalog": "https://openrouter.ai/api/v1/models", "url": "https://openrouter.ai/keys"},
    {"id": "anthropic", "label": "Anthropic API", "kind": "key", "env": "ANTHROPIC_API_KEY", "quota": "",
     "url": "https://console.anthropic.com/settings/keys"},
    {"id": "openai", "label": "OpenAI API", "kind": "key", "env": "OPENAI_API_KEY", "quota": "",
     "url": "https://platform.openai.com/api-keys"},
    {"id": "gemini", "label": "Google Gemini API", "kind": "key", "env": "GEMINI_API_KEY", "quota": "",
     "url": "https://aistudio.google.com/apikey"},
    {"id": "mistral", "label": "Mistral API", "kind": "key", "env": "MISTRAL_API_KEY", "quota": "",
     "openai": "https://api.mistral.ai/v1", "catalog": "models.dev", "url": "https://console.mistral.ai/api-keys"},
    {"id": "xai", "label": "xAI API", "kind": "key", "env": "XAI_API_KEY", "quota": "",
     "openai": "https://api.x.ai/v1", "catalog": "models.dev", "url": "https://console.x.ai"},
    {"id": "alibaba", "label": "Alibaba Cloud Model Studio", "kind": "key", "env": "DASHSCOPE_API_KEY", "quota": "",
     "openai": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "catalog": "models.dev",
     "url": "https://modelstudio.console.alibabacloud.com/?tab=playground#/api-key"},
    {"id": "moonshotai", "label": "Moonshot AI API", "kind": "key", "env": "MOONSHOT_API_KEY", "quota": "",
     "openai": "https://api.moonshot.ai/v1", "catalog": "models.dev",
     "url": "https://platform.moonshot.ai/console/api-keys"},
    {"id": "deepseek", "label": "DeepSeek API", "kind": "key", "env": "DEEPSEEK_API_KEY", "quota": "",
     "openai": "https://api.deepseek.com", "catalog": "models.dev", "url": "https://platform.deepseek.com/api_keys"},
    {"id": "groq", "label": "Groq", "kind": "key", "env": "GROQ_API_KEY", "quota": "",
     "openai": "https://api.groq.com/openai/v1", "catalog": "models.dev", "url": "https://console.groq.com/keys"},
    {"id": "cerebras", "label": "Cerebras", "kind": "key", "env": "CEREBRAS_API_KEY", "quota": "",
     "openai": "https://api.cerebras.ai/v1", "catalog": "models.dev", "url": "https://cloud.cerebras.ai"},
    {"id": "togetherai", "label": "Together AI", "kind": "key", "env": "TOGETHER_API_KEY", "quota": "",
     "openai": "https://api.together.xyz/v1", "catalog": "models.dev",
     "url": "https://api.together.ai/settings/api-keys"},
    {"id": "fireworks-ai", "label": "Fireworks AI", "kind": "key", "env": "FIREWORKS_API_KEY", "quota": "",
     "openai": "https://api.fireworks.ai/inference/v1", "catalog": "models.dev",
     "url": "https://app.fireworks.ai/settings/users/api-keys"},
    {"id": "deepinfra", "label": "Deep Infra", "kind": "key", "env": "DEEPINFRA_API_KEY", "quota": "",
     "openai": "https://api.deepinfra.com/v1/openai", "catalog": "models.dev",
     "url": "https://deepinfra.com/dash/api_keys"},
    {"id": "nvidia", "label": "NVIDIA API", "kind": "key", "env": "NVIDIA_API_KEY", "quota": "",
     "openai": "https://integrate.api.nvidia.com/v1", "catalog": "models.dev", "url": "https://build.nvidia.com"},
    {"id": "zai", "label": "Z.AI API", "kind": "key", "env": "ZHIPU_API_KEY", "quota": "",
     "openai": "https://api.z.ai/api/paas/v4", "catalog": "models.dev", "url": "https://z.ai/manage-apikey/apikey-list"},
    {"id": "minimax", "label": "MiniMax API", "kind": "key", "env": "MINIMAX_API_KEY", "quota": "",
     "anthropic": "https://api.minimax.io/anthropic", "catalog": "models.dev",
     "url": "https://platform.minimax.io"},
    # A vendor's plan paid by the month, used with a key or a token of that plan (no sign-in to run): same mechanism
    # as an API key, its models come from models.dev too. `plan`: said as such in Settings -> Providers.
    {"id": "kimi-code-plan-global", "label": "Kimi Code plan", "kind": "key", "plan": True, "env": "KIMI_API_KEY",
     "quota": "", "openai": "https://api.kimi.ai/coding/v1", "catalog": "models.dev",
     "url": "https://www.kimi.ai/code"},
    {"id": "alibaba-coding-plan", "label": "Alibaba Coding Plan", "kind": "key", "plan": True,
     "env": "ALIBABA_CODING_PLAN_API_KEY", "quota": "", "openai": "https://coding-intl.dashscope.aliyuncs.com/v1",
     "catalog": "models.dev", "url": "https://modelstudio.console.alibabacloud.com/?tab=coding-plan"},
    {"id": "zai-coding-plan", "label": "Z.AI Coding Plan", "kind": "key", "plan": True, "env": "ZHIPU_API_KEY",
     "quota": "", "openai": "https://api.z.ai/api/coding/paas/v4", "catalog": "models.dev",
     "url": "https://z.ai"},
    {"id": "minimax-coding-plan", "label": "MiniMax Token Plan", "kind": "key", "plan": True,
     "env": "MINIMAX_API_KEY", "quota": "", "anthropic": "https://api.minimax.io/anthropic", "catalog": "models.dev",
     "url": "https://platform.minimax.io"},
    # Zen (paid as you go) and Go (by the month): one key of the same account for both
    {"id": "opencode", "label": "OpenCode Zen", "kind": "key", "env": "OPENCODE_API_KEY", "quota": "",
     "openai": "https://opencode.ai/inference/openai/v1", "catalog": "models.dev", "url": "https://opencode.ai/auth"},
    {"id": "opencode-go", "label": "OpenCode Go", "kind": "key", "plan": True, "env": "OPENCODE_API_KEY", "quota": "",
     "openai": "https://opencode.ai/inference/go/openai/v1", "catalog": "models.dev", "url": "https://opencode.ai/auth"},
    {"id": "github-copilot", "label": "GitHub Copilot plan", "kind": "key", "plan": True,
     "env": "COPILOT_GITHUB_TOKEN", "quota": "", "catalog": "models.dev",
     "url": "https://github.com/settings/personal-access-tokens/new"},
    # the models of this server's Ollama: nothing leaves the machine, no key (its address: local_models.ollama_url)
    {"id": "ollama", "label": "Ollama (local)", "kind": "key", "local": True, "env": "OLLAMA_API_KEY", "quota": "",
     "catalog": "local", "url": ""},
]
# Loopback servers started by Kokpit. Each provider ID denotes a specific inference
# engine, so selecting a model cannot silently send it to another backend.
LOCAL_ENGINE_ENDPOINTS = {
    "delta": ("Model router", "http://127.0.0.1:9940"),
    "llamacpp": ("llama.cpp", "http://127.0.0.1:9931"),
    "sglang": ("SGLang", "http://127.0.0.1:30000"),
    "vllm": ("vLLM", "http://127.0.0.1:8000"),
    "dwarfstar": ("DwarfStar", "http://127.0.0.1:9932"),
    "lmstudio": ("LM Studio", "http://127.0.0.1:1234"),
    "localai": ("LocalAI / llama.cpp", "http://127.0.0.1:8080"),
}
# {id: address}: an engine that listens elsewhere on this machine (the tests' own ones, in the process of a turn too)
for _pid, _url in json.loads(os.environ.get("MAXXING_ENGINE_URLS") or "{}").items():
    LOCAL_ENGINE_ENDPOINTS[_pid] = (LOCAL_ENGINE_ENDPOINTS[_pid][0], _url)
LOCAL_PROVIDER_IDS = ("ollama", *LOCAL_ENGINE_ENDPOINTS)
KEY_PROVIDERS.extend(
    {"id": pid, "label": label, "kind": "key", "local": True,
     "env": f"KOKPIT_{pid.upper()}_KEY", "quota": "", "catalog": "local-openai", "url": ""}
    for pid, (label, _) in LOCAL_ENGINE_ENDPOINTS.items()
)
LOCAL_KEY = "ollama"  # non-empty placeholder for loopback servers without a key


# Kokpit Hub is 100 % local: nobody can connect a cloud account (Claude, ChatGPT...) or a cloud provider's key, and one
# left by an older version, or by a CLI's own sign-in, is never used. True only in the tests of the code kept from upstream.
CLOUD_ACCOUNTS = False


def refuse_cloud() -> None:
    """The one gate of every way to connect a cloud account; PermissionError when it is shut."""
    if not CLOUD_ACCOUNTS:
        raise PermissionError("Kokpit Hub is 100 % local: no cloud account can be connected")


def is_local_provider(pid: str) -> bool:
    return pid in LOCAL_PROVIDER_IDS


PROTOCOLS = {"messages": "/v1/messages", "responses": "/v1/responses"}      # what Claude Code and Codex speak
SPOKEN_S = 300.0
_spoken: dict[tuple[str, str], tuple[float, bool]] = {}
elsewhere = False       # the process of a turn whose topic runs on another server: the engines of this one say nothing


def _said(base: str, route: str) -> tuple[int, str]:
    """What a server answers to a request no model can take (nothing is loaded or generated for it) on `route`, without
    the name of the route itself."""
    req = urllib.request.Request(base + route, b'{"model": 0, "messages": 0, "input": 0}', {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=1) as r:
            code, body = r.status, r.read(2000)
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read(2000)
    return code, body.decode("utf-8", "replace").replace(route, "")


def speaks(pid: str, protocol: str) -> bool:
    """Whether the server of a local engine has the route of a protocol: it answers something else there than on an
    address that does not exist (a status alone says nothing: LM Studio answers 200 everywhere, llama-swap 404 to a
    request that names no model). Kept SPOKEN_S. A server that does not answer: yes, the turn says what is wrong."""
    hit = _spoken.get((pid, protocol))
    if hit and time.monotonic() - hit[0] < SPOKEN_S:
        return hit[1]
    base, at = LOCAL_ENGINE_ENDPOINTS[pid][1], time.monotonic()
    try:
        real, none = _said(base, PROTOCOLS[protocol]), _said(base, "/v1/kokpit-no-such-route")
        if real == none and none[0] >= 500:         # it is starting (llama.cpp loading its model): no answer yet
            raise OSError
        yes = real != none
    except (OSError, http.client.HTTPException):
        yes, at = True, at - SPOKEN_S + 60          # asked again in a minute
    _spoken[(pid, protocol)] = (at, yes)
    return yes


def model_protocol(model: str, protocol: str) -> bool:
    """Whether a model's server speaks the protocol a harness needs (`chat`: every one does). A router whose models
    were tested one by one (model-protocols.json beside it) is believed first."""
    pid, _, name = model.partition("/")
    if pid not in LOCAL_ENGINE_ENDPOINTS or elsewhere:
        return True
    if pid == "delta":
        from pathlib import Path
        try:
            tested = json.loads((Path.home() / ".local/share/kokpit/inference/model-protocols.json").read_text())
            if name.startswith("llamacpp/mistral5-nano-") and name.endswith("-1m"):
                name = name.removesuffix("-1m")
            if name in tested:                          # (a model added since: asked to the router below)
                return bool(tested[name].get(protocol))
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    return protocol == "chat" or speaks(pid, protocol)


def unserved(model: str) -> str:
    """Why this server's engines cannot answer with a local model right now, for people ("" = they can, or the server
    does not say)."""
    pid, _, name = model.partition("/")
    if not is_local_provider(pid) or elsewhere or os.environ.get("MAXXING_MODEL_CHECK", "1") == "0":
        return ""
    p = get(pid)
    try:
        with urllib.request.urlopen(p["openai"] + "/models", timeout=4) as r:
            rows = (json.loads(r.read()) or {}).get("data")
        ids = {str(x) for m in rows if isinstance(m, dict) for x in (m.get("id"), *(m.get("aliases") or []))}
    except urllib.error.URLError as e:
        refused = isinstance(getattr(e, "reason", None), ConnectionRefusedError)
        return f"{p['label']} is not running on this server" if refused else ""
    except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException):
        return ""
    if name in ids or f"{name}:latest" in ids or not ids or pid == "delta":     # (a router may not list its aliases)
        return ""
    return f"{p['label']} has no model of that name"


def _local(p: dict) -> dict:
    """A local provider with the address of this server's Ollama (Anthropic- and OpenAI-compatible APIs)."""
    if not p.get("local"):
        return p
    from maxxing import local_models
    if p["id"] in LOCAL_ENGINE_ENDPOINTS:
        _, base = LOCAL_ENGINE_ENDPOINTS[p["id"]]                      # (`speaks` says which of the two it answers)
    else:
        base = local_models.ollama_url()
    measured, _, relay = os.environ.get("KOKPIT_METER", "").partition("=")     # stats mode, a turn's process: kokpit_stats.py
    base = relay if measured == p["id"] else base
    return {**p, "anthropic": base, "openai": base + "/v1"}


def all_providers() -> list[dict]:
    """Every provider with the engines that use it: the engines' subscriptions first, then the key providers."""
    from maxxing import engines
    subs, keys = [], [{**_local(p), "engines": []} for p in KEY_PROVIDERS]
    for eid in engines.registry():
        mod = engines.module(eid)
        sub = getattr(mod, "SUBSCRIPTION", None)
        if isinstance(sub, dict) and sub.get("id"):
            subs.append({"quota": "", "url": "", **sub, "kind": "subscription", "engines": [eid]})
        for p in keys:
            if p["id"] in getattr(mod, "PROVIDERS", ()):
                p["engines"].append(eid)
    return subs + keys


def __getattr__(name: str):
    if name == "PROVIDERS":
        return all_providers()
    if name == "BY_ID":
        return {p["id"]: p for p in all_providers()}
    raise AttributeError(name)


def get(pid: str) -> dict | None:
    return next((p for p in all_providers() if p["id"] == pid), None)


def chosen_key(cfg: dict, pid: str) -> str:
    """The name of the vault entry selected for a key provider ("" = none)."""
    e = cfg.get("providers")
    e = e.get(pid) if isinstance(e, dict) else None     # config.json edited by hand: a string is no selection
    return str(e.get("key") or "") if isinstance(e, dict) else ""


def key_value(cfg: dict, pid: str) -> str:
    if any(p["id"] == pid and p.get("local") for p in KEY_PROVIDERS):
        return LOCAL_KEY
    name = chosen_key(cfg, pid)
    if not name:
        return ""
    from maxxing import vault
    return vault.get_in_scope(name, "") or ""             # an entry limited to some topics is never everyone's key


def connected(cfg: dict, pid: str) -> bool:
    """A key provider with a selected key that still exists in the vault. Subscriptions: their engine says."""
    p = get(pid)
    return bool(p and p["kind"] == "key" and key_value(cfg, pid))


def for_engine(engine: str) -> list[dict]:
    return [p for p in all_providers() if engine in p["engines"]]


# the credentials an engine's CLI reads from its environment: a turn of another engine gets none of them but the key
# selected for its model's provider (exposed vault entries and Claude Code's sign-in included: never taken by default)
VENDOR_KEYS = ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
               "GOOGLE_GENERATIVE_AI_API_KEY", "XAI_API_KEY", "GROQ_API_KEY", "DEEPSEEK_API_KEY", "MISTRAL_API_KEY",
               "MOONSHOT_API_KEY", "DASHSCOPE_API_KEY", "KIMI_API_KEY", "TOGETHER_API_KEY", "TOGETHER_AI_API_KEY", "CEREBRAS_API_KEY",
               "DEEPINFRA_API_KEY", "NVIDIA_API_KEY", "ZHIPU_API_KEY", "MINIMAX_API_KEY", "FIREWORKS_API_KEY", "AZURE_OPENAI_API_KEY",
               "AWS_BEARER_TOKEN_BEDROCK")


def credentials() -> tuple[str, ...]:
    """Every credential variable known here: the vendors' keys, the providers' own (`env`), and each engine's
    sign-in variables (its module's `CREDENTIAL_ENV`: an engine added later is covered without a change here)."""
    from maxxing import engines
    own = [v for e in engines.registry() for v in getattr(engines.module(e), "CREDENTIAL_ENV", ())]
    return tuple(dict.fromkeys([*own, *(p["env"] for p in all_providers() if p.get("env")), *VENDOR_KEYS]))


def needed(engine: str, model: str) -> set[str] | None:
    """The key providers a turn of `engine` on `model` goes through (None = unknown: an engine of any provider
    without a model chosen). A bare id: the engine's vendor API when it accepts its key (Codex: OpenAI, when no
    ChatGPT sign-in), else none (Claude Code: its own sign-in)."""
    from maxxing import engines
    p = engines.provider_of(model)
    if p:
        return {p}
    if engines.caps(engine)["models"] == "provider":
        return None
    return {q["id"] for q in for_engine(engine)            # its vendor's own API (not a compatible one: OpenRouter)
            if q["kind"] == "key" and not (q.get("anthropic") or q.get("openai"))}


def engine_env(cfg: dict, engine: str, model: str = "", agent: bool = False) -> dict[str, str]:
    """What a turn of `engine` changes in its environment ("" = removed): the key selected for the provider its model
    goes through, under the name the engine reads, and nothing else; for an engine with its own provider whose model
    goes through another one (`openrouter/...`), that provider's compatible API in place of its own.
    The engine loses every other credential its CLI could pick up by itself (its module's `DROPS_CREDENTIALS`,
    `credentials()` by default: another engine's sign-in, keys exposed from the vault or named by an agent; Claude Code
    reads none of them and keeps its own sign-in: ()). `through_provider(provider, key, model)` of its module gives
    the environment that sends it through a compatible API. `agent`: a model of an unknown provider gets no key at all."""
    from maxxing import engines
    out: dict[str, str] = {}
    need = needed(engine, model)
    if need is None:
        need = set() if agent else {p["id"] for p in for_engine(engine) if p["kind"] == "key"}
    mod = engines.module(engine)
    drops = getattr(mod, "DROPS_CREDENTIALS", None)
    out = {k: "" for k in (credentials() if drops is None else drops)}
    for p in for_engine(engine):
        if p["kind"] == "key" and p["id"] in need:
            v = key_value(cfg, p["id"])      # providers sharing a variable (an API and its plan): the one chosen wins
            if v or not out.get(p["env"]):
                out[p["env"]] = v
    via = engines.provider_of(model) if engines.caps(engine)["models"] != "provider" else ""
    p = get(via) if via else None
    through = getattr(mod, "through_provider", None)
    if p and through:                    # an engine with its own provider, on a model of another one
        got = through(p, key_value(cfg, via), model[len(via) + 1:])
        if got:                          # its key goes under the names the engine reads; the provider's own variable
            out.pop(p["env"], None)      # keeps what the session had
            out.update(got)
    return out


def billing(cfg: dict, engine: str, model: str = "", agent: bool = False) -> str:
    """Who pays a turn of `engine` on `model` (Settings -> Usage, subscription / API cost): the id of the key provider
    it goes through, else the engine's subscription id (Claude, ChatGPT: its own sign-in), else "" (unknown).
    The same choice as engine_env: a `provider/...` model goes through that provider's key; a vendor key the engine
    reads counts only when the engine is not signed in to its plan (Codex prefers ChatGPT; Claude Code signed in
    with an Anthropic API key instead of a subscription token: the Anthropic API)."""
    from maxxing import config, engines
    mod = engines.module(engine)
    sub = getattr(mod, "SUBSCRIPTION", None)
    sub_id = str(sub.get("id") or "") if isinstance(sub, dict) else ""
    via = engines.provider_of(model)
    if via and (get(via) or {}).get("kind") == "key" and key_value(cfg, via):
        return via
    env = engine_env(cfg, engine, model, agent)
    # a variable shared by an API and its plan (ZHIPU_API_KEY: zai, zai-coding-plan) is paid by the one whose key it holds
    used = [p["id"] for p in for_engine(engine)
            if p["kind"] == "key" and env.get(p["env"]) and env.get(p["env"]) == key_value(cfg, p["id"])]
    if not sub_id:
        return used[0] if used else ""
    if sub_id == "claude":
        s = config.load_secrets()
        if s.get("anthropic_api_key") and not s.get("claude_oauth_token"):
            return "anthropic"
        return sub_id
    signed = getattr(mod, "signed_in", None)
    if used and callable(signed):
        try:
            if not signed():
                return used[0]
        except Exception:  # noqa: BLE001 - its sign-in unreadable: its plan, as before
            pass
    return sub_id


def cli_model(engine: str, model: str) -> str:
    """The model id the engine's CLI is given: Claude Code / Codex on another provider take its own id
    (`openrouter/z-ai/glm-4.6` -> `z-ai/glm-4.6`), OpenCode takes `provider/model` as it is."""
    from maxxing import engines
    p = engines.provider_of(model)
    if p and engines.caps(engine)["models"] != "provider":
        return model[len(p) + 1:]
    return model


def missing_for(cfg: dict, engine: str, model: str) -> str:
    """Why a turn of `engine` on `model` cannot reach its provider ("" = it can): a model of a key provider without a
    selected key, or whose selected key is no longer in the vault or was limited to some topics since."""
    from maxxing import engines, vault
    p = engines.provider_of(model)
    prov = get(p) if p else None
    if prov and prov["kind"] == "key" and engine in prov["engines"] and not key_value(cfg, p):
        if name := chosen_key(cfg, p):
            if vault.get(name) is not None:
                return f"the key {name} selected for {prov['label']} is limited to some topics in Settings -> Keys"
            return f"the key {name} selected for {prov['label']} is no longer in Settings -> Keys"
        return f"no key selected for {prov['label']} (Settings -> Providers)"
    return ""


# ---- remaining usage ------------------------------------------------------------------------------------------------
_cache: dict[str, tuple[float, dict | None]] = {}


def openrouter_usage(key: str, max_age_s: float = 120) -> dict | None:
    """{used, limit, remaining} in dollars of an OpenRouter key (GET /api/v1/key), None when unknown."""
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < max_age_s:
        return hit[1]
    out = None
    try:
        req = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req, timeout=8) as r:
            d = (json.loads(r.read()) or {}).get("data") or {}
        out = {"used": float(d.get("usage") or 0), "limit": d.get("limit"),
               "remaining": d.get("limit_remaining"), "free_tier": bool(d.get("is_free_tier"))}
    except Exception:  # noqa: BLE001 - offline, revoked key: nothing shown
        out = None
    _cache[key] = (time.time(), out)
    return out


CATALOG_RETRY_S = 300                        # a failed catalog download is tried again after this long


def catalog(pid: str, max_age_s: float = 3600) -> list[dict]:
    """The public model list of a provider ([{id, name, free}]), cached an hour; [] when it has none or is offline."""
    p = get(pid)
    url = (p or {}).get("catalog")
    if not url:
        return []
    if url == "local":
        return _local_catalog(pid, p)
    if url == "local-openai":
        return _local_openai_catalog(pid)
    if url == "models.dev":                  # a vendor's own API: its models that write text and call tools
        from maxxing.engines import pricelist
        return [{"id": f"{pid}/{mid}", "name": m.get("name") or mid, "free": False}
                for mid, m in sorted((pricelist.direct().get(pid) or {}).items())]
    hit = _cache.get("catalog:" + pid)
    old = list(hit[1]["list"]) if hit and hit[1] else []
    if hit and time.time() - hit[0] < max_age_s and old:
        return old
    failed = _cache.get("catalog-failed:" + pid)
    if failed and time.time() - failed[0] < CATALOG_RETRY_S:    # offline: not waited for again on every opening
        return old
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "harness"}), timeout=15) as r:
            data = (json.loads(r.read()) or {}).get("data") or []
    except Exception:  # noqa: BLE001
        _cache["catalog-failed:" + pid] = (time.time(), None)
        return old
    _cache.pop("catalog-failed:" + pid, None)
    if not isinstance(data, list):           # an external answer: `data` that is not a list carries no model
        data = []
    got = []
    for m in data:
        if isinstance(m, dict) and isinstance(m.get("id"), str):
            pr = m.get("pricing")
            pr = pr if isinstance(pr, dict) else {}      # an external answer: a price that is not an object is none
            free = m["id"].endswith(":free") or (str(pr.get("prompt")) == "0" and str(pr.get("completion")) == "0")
            got.append({"id": f"{pid}/{m['id']}", "name": str(m.get("name") or m["id"])[:120], "free": free})
    if not got and old:                      # an empty answer never replaces a good list (asked again next time)
        return old
    _cache["catalog:" + pid] = (time.time(), {"list": got})
    return got


OLLAMA_CONTEXT = 262144     # this server's OLLAMA_CONTEXT_LENGTH; a model's own num_ctx wins


def _ollama_window(name: str) -> int | None:
    import re
    try:
        url = get("ollama")["openai"].removesuffix("/v1") + "/api/show"
        req = urllib.request.Request(url, data=json.dumps({"model": name}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=2) as r:
            info = json.loads(r.read())
        own = re.search(r"num_ctx\s+(\d+)", info.get("parameters") or "")
        if own:
            return int(own.group(1))
        trained = next((v for k, v in (info.get("model_info") or {}).items() if k.endswith(".context_length")), None)
        return min(int(trained), OLLAMA_CONTEXT) if trained else None
    except Exception:  # noqa: BLE001 - offline or unknown model: the harness keeps its own default
        return None


def local_context_window(pid: str, name: str, margin: int = 0) -> int | None:
    """The window a harness is given: the server's, or less when the person chose where this model's conversations are
    summarized (kokpit_window.py)."""
    from . import kokpit_window
    return kokpit_window.told(f"{pid}/{name}", served_window(pid, name), margin, smart=True)


_listed: dict[str, list] = {}


def _engine_models(pid: str) -> list:
    """The models a local engine lists now; what it listed last when it is too busy to answer; [] when it is off."""
    url = get(pid)["openai"] + "/models"
    try:
        with urllib.request.urlopen(url, timeout=4) as r:
            data = (json.loads(r.read()) or {}).get("data")
        _listed[url] = data if isinstance(data, list) else []
    except Exception as e:  # noqa: BLE001 - whatever holds that port, the page and the turn go on
        if isinstance(getattr(e, "reason", None), ConnectionRefusedError):
            _listed.pop(url, None)
    return _listed.get(url, [])


def served_window(pid: str, name: str) -> int | None:
    """Return the server's declared per-model context when available.

    llama.cpp's router reports both trained context and launch options. Its
    loaded worker's actual --ctx-size takes precedence over the trained limit.
    """
    if pid == "ollama":
        return _ollama_window(name)
    if pid not in LOCAL_ENGINE_ENDPOINTS:
        return None
    for m in _engine_models(pid):
        if not isinstance(m, dict) or (m.get("id") != name and name not in (m.get("aliases") or [])):
            continue
        args = (m.get("status") or {}).get("args") or []
        for option in ("--ctx-size", "-c"):
            if option in args:
                try:
                    value = int(args[args.index(option) + 1])
                    if value > 0:
                        return value
                except (IndexError, ValueError, TypeError):
                    pass
        if pid == "delta":
            import re
            match = re.search(r"(\d+) token context", str(m.get("description", "")))
            if match:
                return int(match.group(1))
        meta = m.get("meta") or {}
        if isinstance(meta.get("n_ctx"), int) and meta["n_ctx"] > 0:
            return meta["n_ctx"]
        for field in ("max_model_len", "max_context_length", "context_length"):
            value = m.get(field)
            if isinstance(value, int) and value > 0:
                return value
    return None


def _local_openai_catalog(pid: str) -> list[dict]:
    return [{"id": f"{pid}/{m['id']}", "name": m.get("name") or m["id"], "free": True,
             "inference": m["id"].split("/", 1)[0] if pid == "delta" else pid}
            for m in _engine_models(pid) if isinstance(m, dict) and isinstance(m.get("id"), str)
            and "embed" not in m["id"].lower()]


def _local_catalog(pid: str, p: dict) -> list[dict]:
    """[{id, name, free}] of the models installed in the local Ollama, embedding models left out; [] when it is off."""
    try:
        with urllib.request.urlopen(p["anthropic"] + "/api/tags", timeout=3) as r:
            data = (json.loads(r.read()) or {}).get("models") or []
    except Exception:  # noqa: BLE001 - Ollama stopped or absent: no model offered
        return []
    names = sorted(str(m.get("name")) for m in data if isinstance(m, dict) and m.get("name"))
    return [{"id": f"{pid}/{n}", "name": n, "free": True} for n in names if "embed" not in n.lower()]
