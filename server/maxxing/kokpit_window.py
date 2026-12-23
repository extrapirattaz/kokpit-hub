"""Kokpit: how far a conversation goes with a model before it is summarized. Chosen by the person, model by model
(config `model_context`): a number of tokens, or "max", all this model can take. Without a choice, the general setting
(Settings -> Engine) applies as before.

The harness is told of a window just large enough for that number and its answer (providers.local_context_window), so
that it summarizes on time inside a long turn too, whatever the harness. Standard library only: the turns run it."""
from __future__ import annotations

from . import config

MAXIMUM = "max"
LEAST, MOST = 16_000, 4_000_000        # below, a harness's own instructions leave no room for a conversation
ANSWER = 16_384


def ref_of(model: str) -> str:
    """One name per model, whether Chat ("gemma4", "sglang/qwen4") or a harness ("ollama/gemma4", "sglang/qwen4") asks."""
    from .providers import LOCAL_ENGINE_ENDPOINTS
    head = model.partition("/")[0]
    if head in ("ollama", "delta"):
        return model
    return f"{'delta' if head in LOCAL_ENGINE_ENDPOINTS else 'ollama'}/{model}"


def choice(model: str) -> int | str | None:
    kept = config.load_config().get("model_context")
    v = kept.get(ref_of(model)) if isinstance(kept, dict) else None
    if v == MAXIMUM:
        return v
    return min(max(v, LEAST), MOST) if isinstance(v, int) and not isinstance(v, bool) else None


def choose(model: str, value: int | str | None) -> None:
    if value not in (None, MAXIMUM) and (isinstance(value, bool) or not isinstance(value, int) or not LEAST <= value <= MOST):
        raise ValueError(f"Between {LEAST} and {MOST} tokens, or \"{MAXIMUM}\"")
    config.update_config(model_context={ref_of(model): value})


def served(model: str) -> int | None:
    """All the context this model's server gives, None when it does not say."""
    from . import providers
    pid, _, name = ref_of(model).partition("/")
    head, _, rest = name.partition("/")
    found = providers.served_window(pid, name)
    if not found and pid == "delta" and rest and head in providers.LOCAL_ENGINE_ENDPOINTS:      # the router is not there
        found = providers.served_window(head, rest)
    return found


def _answer(window: int) -> int:
    return min(ANSWER, window // 4)


def limit(model: str, window: int | None) -> int | None:
    """The tokens at which a conversation is summarized, by the person's choice; None without one."""
    c = choice(model)
    most = window - _answer(window) if window else None
    if c == MAXIMUM or c is None:
        return most if c else None
    return min(c, most) if most else c


def told(model: str, window: int | None, margin: int = 0) -> int | None:
    """The window a harness is given for this model. `margin`: what it keeps free on top of its answer."""
    at = limit(model, window)
    # it keeps a quarter of what it is told for its answer, at most ANSWER
    return min(window, at + margin + min(ANSWER, (at + margin) // 3)) if at and window else window


def threshold(model: str) -> int | None:
    """`limit`, with the window this model's server says."""
    if not model or choice(model) is None:
        return None
    return limit(model, served(model))


def view(model: str, cfg: dict) -> dict:
    """{window, choice, at (where it is summarized now, None: never), auto (where it would be without a choice)}."""
    from .sessions import resume
    from .sessions.runner import AUTO_COMPACT_MIN
    w = served(model)
    general = config.int_setting(cfg, "auto_compact_tokens")
    auto = resume.fit(max(general, AUTO_COMPACT_MIN), w) if general > 0 else None
    return {"model": ref_of(model), "window": w, "choice": choice(model), "at": limit(model, w) or auto, "auto": auto, "least": LEAST}
