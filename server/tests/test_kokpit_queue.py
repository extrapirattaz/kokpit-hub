"""One queue per engine: everyone in turn, the model already in memory first, nobody starved. core/src/talk.rs has the
same scenarios."""
from __future__ import annotations

import asyncio

from maxxing.kokpit_queue import PASSED_MOST, Queue


def _serve_all(asked: list[tuple[str, int, str]]) -> list[str]:
    """Who is served, in order, one place being free at a time; `asked`: (who, priority, model), in their order of arrival."""
    async def run() -> list[str]:
        q = Queue()
        first = q.enter("first", 3, "gpu", "big")
        q.enter("long", 3, "gpu", "big")                        # holds the other place all along
        entries = [q.enter(who, p, "gpu", model) for who, p, model in asked]
        order, now = [], first
        while True:
            q.leave(now)
            now = next((e for e in entries if e.go.done() and e.who not in order), None)
            if now is None:
                return order
            order.append(now.who)
    return asyncio.run(run())


def test_everyone_in_turn_whoever_asks_the_most():
    asked = [(f"owner/{i}", 3, "big") for i in range(3)] + [("mum", 3, "big"), ("kid", 3, "big")]
    assert _serve_all(asked) == ["owner/0", "mum", "kid", "owner/1", "owner/2"]


def test_the_model_in_memory_goes_first_but_starves_nobody():
    asked = [("dad", 3, "small")] + [(f"p{i}", 3, "big") for i in range(PASSED_MOST + 2)]
    assert _serve_all(asked) == ["p0", "p1", "p2", "dad", "p3", "p4"]


def test_the_priority_the_owner_gave_comes_before_all():
    assert _serve_all([("mum", 3, "big"), ("dad", 1, "small")]) == ["dad", "mum"]


def test_an_engine_does_not_wait_for_another():
    async def run():
        q = Queue()
        for who in ("a", "b", "c"):
            q.enter(who, 3, "gpu", "m")
        assert q.enter("d", 3, "laptop", "m").go.done() and q.place("c") == 1 and q.place("d") is None
    asyncio.run(run())


def test_the_model_an_engine_says_it_has_counts_before_its_first_answer():
    async def run():
        q = Queue()
        cold, hot = q.enter("a", 3, "gpu", "x"), None
        q.enter("b", 3, "gpu", "x")
        q.last_model.clear()
        q.enter("c", 3, "gpu", "cold")
        hot = q.enter("d", 3, "gpu", "hot", loaded=True)
        q.leave(cold)
        assert hot.go.done()
    asyncio.run(run())
