"""Pacing for computer players.

A bot looks at the board every ``think_ms`` of game time while it has nothing to do.
When it does act, a paced bot makes one action and then waits ``action_ms`` plus a
random part of ``action_jitter_ms`` (drawn from the bot's own Rng, never the game's)
before it acts again, so a run of builds and trades is spread out like a person's
clicks. A ``batch`` bot sends everything it wants at once and looks again after
``think_ms``.
"""
from __future__ import annotations

from collections.abc import Iterable

from engine.ai.levels import LevelBot

__all__ = ["BotDriver"]


class BotDriver:
    """Keeps the next decision time of every bot.

    First decisions are staggered across one think interval so bots at the same
    level do not all act in the same millisecond.
    """

    def __init__(self, bots: Iterable[LevelBot], start_ms: int = 0) -> None:
        self.bots = sorted(bots, key=lambda b: b.seat)
        n = len(self.bots) or 1
        self.next_ms = {b.seat: start_ms + (i * b.level.think_ms) // n for i, b in enumerate(self.bots)}

    def __bool__(self) -> bool:
        return bool(self.bots)

    def next_wakeup(self) -> int | None:
        return min(self.next_ms.values()) if self.next_ms else None

    def due(self, now_ms: int) -> list[LevelBot]:
        """Bots whose turn to think has come (in seat order); each looks again after ``think_ms``
        unless :meth:`acted` reschedules it."""
        out = []
        for b in self.bots:
            if self.next_ms[b.seat] <= now_ms:
                self.next_ms[b.seat] = now_ms + b.level.think_ms
                out.append(b)
        return out

    @staticmethod
    def actions_per_look(bot: LevelBot) -> int | None:
        """How many accepted actions the bot makes per look (None: all it wants)."""
        return None if bot.level.batch else 1

    def acted(self, bot: LevelBot, now_ms: int) -> None:
        """A paced bot just made its action: it acts again after a human-like pause."""
        lv = bot.level
        jitter = bot.rng.randbelow(lv.action_jitter_ms + 1) if lv.action_jitter_ms > 0 else 0
        self.next_ms[bot.seat] = now_ms + lv.action_ms + jitter
