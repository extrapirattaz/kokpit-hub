"""Kokpit, whose answer is written next: one queue per engine (the server of the model), SLOTS answers at once in each.

Among those waiting: the priority the owner gave first, then the model the engine already has in memory (changing it takes
seconds to minutes), then the person served longest ago, then arrival. Someone overtaken PASSED_MOST times goes before
those who were not: grouping by model never starves anyone of the same priority. core/src/talk.rs does the same."""
from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass, field

SLOTS = 2                    # answers one engine writes at once
PASSED_MOST = 3


@dataclass(eq=False)
class Entry:
    who: str                 # "<member>" or "owner/<conversation>"
    priority: int
    engine: str
    model: str
    loaded: bool             # the engine said it has this model in memory
    arrival: int
    go: asyncio.Future
    passed: int = 0

    @property
    def person(self) -> str:
        return self.who.partition("/")[0]


@dataclass
class Queue:
    waiting: list[Entry] = field(default_factory=list)
    writing: dict[str, str] = field(default_factory=dict)       # {who: engine}
    last_model: dict[str, str] = field(default_factory=dict)    # {engine: the last model started there}
    served: dict[str, int] = field(default_factory=dict)        # {person: when, as a count of turns}
    _count: itertools.count = field(default_factory=lambda: itertools.count(1))

    def _rank(self, e: Entry) -> tuple:
        hot = self.last_model[e.engine] == e.model if e.engine in self.last_model else e.loaded
        return e.priority, e.passed < PASSED_MOST, not hot, self.served.get(e.person, 0), e.arrival

    def _line(self, engine: str) -> list[Entry]:
        return sorted((e for e in self.waiting if e.engine == engine and not e.go.done()), key=self._rank)

    def place(self, who: str) -> int | None:
        """1 for the next one served by its engine; None when not waiting."""
        mine = next((e for e in self.waiting if e.who == who and not e.go.done()), None)
        return self._line(mine.engine).index(mine) + 1 if mine else None

    def _serve(self, engine: str) -> None:
        while list(self.writing.values()).count(engine) < SLOTS and (line := self._line(engine)):
            first, *others = line
            self.waiting.remove(first)
            for e in others:
                e.passed += e.arrival < first.arrival
            self.writing[first.who] = engine
            self.last_model[engine] = first.model
            self.served[first.person] = next(self._count)
            first.go.set_result(True)

    def enter(self, who: str, priority: int, engine: str, model: str, loaded: bool = False) -> Entry:
        e = Entry(who, priority, engine, model, loaded, next(self._count), asyncio.get_running_loop().create_future())
        self.waiting.append(e)
        self._serve(engine)
        return e

    def leave(self, e: Entry) -> None:
        """Its answer ended, or it stopped waiting."""
        if e in self.waiting:
            self.waiting.remove(e)
        elif self.writing.pop(e.who, None) is None:
            return
        self._serve(e.engine)
