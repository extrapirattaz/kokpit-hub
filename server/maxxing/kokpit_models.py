"""Kokpit: a local model with the context its owner wants, shown in VS Code on his computers.

Two kinds of model. Ollama: another context is a copy (`/api/create` from the model with `num_ctx`: the weights are
shared, no disk is taken). The local router (sglang/..., vllm/..., llamacpp/...): each model exists with its usual context
and, when it was qualified, a widest one (`-max`, `-1m`); the page picks between them, it makes no new profile.

The list below (`kokpit_vscode`) is what VS Code should show. The Windows app writes it into VS Code's own file, in a
group of its own (apps/windows/src/vscode.rs): asked from a phone, it is done when the app is next open.
"""
from __future__ import annotations

import re
import threading

import httpx

from . import config
from . import kokpit_chat as chat
from . import local_models as lm
from .kokpit_context import window

NAME = re.compile(r"[a-z0-9][a-z0-9._/-]{0,78}(?::[a-z0-9][a-z0-9._-]{0,38})?")
LEAST = 2048
LISTED_MOST = 30
CREATE_S = 180
_lock = threading.Lock()


class ModelError(ValueError):
    """Told to the person (or to the model that asked)."""


def _ollama(path: str, body: dict, timeout: float) -> dict:
    try:
        r = httpx.post(f"{lm.ollama_url()}{path}", json=body, timeout=timeout)
        data = r.json()
    except (httpx.HTTPError, ValueError):
        raise ModelError("Ollama does not answer") from None
    if r.status_code != 200 or not isinstance(data, dict) or data.get("error"):
        error = data.get("error") if isinstance(data, dict) else ""
        raise ModelError(f"Ollama refused: {str(error or r.status_code)[:200]}")
    return data


def on_router(model: str) -> bool:
    return model.partition("/")[0] in chat.ENGINE_ORDER


def _profiles(model: str, have: list[str]) -> list[str]:
    """The same model on the same engine, whatever its context."""
    base = chat.WIDEST.sub("", model)
    return [m for m in have if on_router(m) and chat.WIDEST.sub("", m) == base]


def details(model: str, have: list[str]) -> dict:
    """{model, context (now), widest, contexts: {id: tokens} when the router has several, tools, vision, thinking}."""
    if model not in have:
        raise ModelError(f"Unknown model here. Use one of: {', '.join(have)}")
    if on_router(model):
        sizes = {m: window(m, served=True) for m in _profiles(model, have)}
        return {"model": model, "context": sizes[model], "widest": max(sizes.values()), "contexts": sizes,
                "tools": True, "vision": False, "thinking": True}
    shown = _ollama("/api/show", {"model": model}, 15)
    info = shown.get("model_info") if isinstance(shown.get("model_info"), dict) else {}
    widest = next((v for k, v in info.items() if k.endswith(".context_length") and isinstance(v, int)), 0)
    caps = shown.get("capabilities") or []
    own = re.search(r"^num_ctx\s+(\d+)", str(shown.get("parameters") or ""), re.M)
    return {"model": model, "context": int(own[1]) if own else window(model, served=True), "widest": widest, "contexts": {},
            "tools": "tools" in caps, "vision": "vision" in caps, "thinking": "thinking" in caps}


def listed() -> list[dict]:
    raw = config.load_config().get("kokpit_vscode")
    return [x for x in raw if isinstance(x, dict) and x.get("id")] if isinstance(raw, list) else []


def _list(entry: dict) -> None:
    with _lock:
        kept = [x for x in listed() if x["id"] != entry["id"]]
        if len(kept) >= LISTED_MOST:
            raise ModelError(f"VS Code already shows {LISTED_MOST} models: remove one first")
        config.replace_config(kokpit_vscode=[*kept, entry])


def unlist(model: str) -> None:
    """Out of VS Code; the model stays."""
    with _lock:
        config.replace_config(kokpit_vscode=[x for x in listed() if x["id"] != model])


def copy_name(model: str, context: int, name: str = "") -> str:
    name = (name or f"{model.replace(':', '-')}-{context // 1024}k").strip().lower()
    if not NAME.fullmatch(name) or on_router(name):
        raise ModelError("A name of small letters, digits, dots and dashes")
    return name


def plan(model: str, context: int, name: str, have: list[str]) -> dict:
    """What `make` would do, checked: {model, result, context, copy}. `context` 0: the widest."""
    d = details(model, have)
    if on_router(model):
        want = context or d["widest"]
        fits = sorted((size, m) for m, size in d["contexts"].items() if size >= want)
        if not fits:
            raise ModelError(f"This model goes up to {d['widest']} tokens")
        return {"model": model, "result": fits[0][1], "context": fits[0][0], "copy": False}
    if not d["widest"]:
        raise ModelError("Ollama does not say how much context this model can take")
    want = context or d["widest"]
    if not LEAST <= want <= d["widest"]:
        raise ModelError(f"A context from {LEAST} to {d['widest']} tokens")
    if want == d["context"] and not name:
        return {"model": model, "result": model, "context": want, "copy": False}
    result = copy_name(model, want, name)
    taken = {m.removesuffix(":latest") for m in have}
    if result.removesuffix(":latest") in taken:
        if name:
            raise ModelError(f"A model is already called {result}")
        if details(next(m for m in have if m.removesuffix(":latest") == result), have)["context"] == want:
            return {"model": model, "result": result, "context": want, "copy": False}     # made before: used again
        raise ModelError(f"{result} exists with another context: choose a name")
    return {"model": model, "result": result, "context": want, "copy": True}


def make(model: str, context: int, name: str, vscode: bool, have: list[str]) -> dict:
    p = plan(model, context, name, have)
    d = details(model, have)
    if p["copy"]:
        _ollama("/api/create", {"model": p["result"], "from": model, "parameters": {"num_ctx": p["context"]},
                                "stream": False}, CREATE_S)
        lm.forget()
    if vscode:
        _list({"id": p["result"], "context": p["context"], "via": "router" if on_router(model) else "ollama",
               **{k: d[k] for k in ("tools", "vision", "thinking")}})
    return {**p, "vscode": vscode}
