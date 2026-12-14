"""The game creator's pause (stage 3, ``clock.host_pause``).

* ``pause``: the player whose seat is the game's creator (``SeatInfo.host``) stops the game.
  Emits ``GamePaused`` {seat, limit_ms}. ``limit_ms`` is ``clock.max_pause_ms`` when other
  people (not computer players) are still in the game, else None (no limit).
* ``resume``: the creator starts it again (``GameResumed``, reason ``"host"``). The game
  host sends ``resume`` with ``auto`` on the creator's behalf when the pause reached its
  limit (reason ``"time"``).
* If the creator resigns while the game is paused, it goes on (reason ``"left"``).

While paused, :func:`engine.game.apply` refuses every command but ``pause``, ``resume`` and
``resign`` (``game.paused``), and the game host stops the game clock, so no timer fires:
the engine itself never sees time pass during a pause.

State, in ``state.ext["pause"]``: {paused, by, at, limit_ms}.

Reject codes: ``pause.disabled``, ``pause.not_host``, ``pause.already``, ``pause.not_paused``.
"""
from __future__ import annotations

from typing import Any

from engine.commands import Pause, Resume
from engine.errors import RuleError
from engine.events import Event, GamePaused, GameResumed
from engine.game import after_step, command_handler
from engine.state import GameState
from engine.views import register_state_extension

__all__ = ["EXT_KEY", "paused", "host_seat", "limit_ms", "on_pause", "on_resume", "state_view"]

EXT_KEY = "pause"


def paused(state: GameState) -> bool:
    return bool(state.ext.get(EXT_KEY, {}).get("paused"))


def host_seat(state: GameState) -> int | None:
    """The seat of the person who created the game (None when nobody is marked)."""
    return next((p.seat for p in state.players if p.info.host), None)


def limit_ms(state: GameState, seat: int) -> int | None:
    """How long a pause by ``seat`` may last: ``clock.max_pause_ms`` with other people still
    playing, else None."""
    others = [p for p in state.players if p.seat != seat and p.info.user_id is not None and not p.resigned]
    return state.settings.clock.max_pause_ms if others else None


def _check_host(state: GameState, seat: int) -> None:
    if not state.settings.clock.host_pause:
        raise RuleError("pause.disabled")
    if host_seat(state) != seat:
        raise RuleError("pause.not_host")


@command_handler("pause")
def on_pause(state: GameState, seat: int, cmd: Pause, now_ms: int) -> list[Event]:
    _check_host(state, seat)
    if paused(state):
        raise RuleError("pause.already")
    limit = limit_ms(state, seat)
    state.ext[EXT_KEY] = {"paused": True, "by": seat, "at": now_ms, "limit_ms": limit}
    return [GamePaused(at=now_ms, seat=seat, limit_ms=limit)]


def _resume(state: GameState, seat: int, reason: str, now_ms: int) -> list[Event]:
    state.ext[EXT_KEY] = {"paused": False, "by": None, "at": None, "limit_ms": None}
    return [GameResumed(at=now_ms, seat=seat, reason=reason)]  # type: ignore[arg-type]


@command_handler("resume")
def on_resume(state: GameState, seat: int, cmd: Resume, now_ms: int) -> list[Event]:
    _check_host(state, seat)
    if not paused(state):
        raise RuleError("pause.not_paused")
    return _resume(state, seat, "time" if cmd.auto else "host", now_ms)


@after_step(order=300)
def creator_left(state: GameState, now_ms: int) -> list[Event]:
    """A pause ends when its creator leaves the game."""
    if not paused(state):
        return []
    by = state.ext[EXT_KEY]["by"]
    if by is not None and state.player(by).resigned:
        return _resume(state, by, "left", now_ms)
    return []


def state_view(state: GameState, viewer: int | None) -> dict[str, Any]:
    """Public: whether the game is paused, by whom, since when (game ms) and its limit;
    ``host``: the seat that may pause (None when pausing is off)."""
    e = state.ext.get(EXT_KEY, {})
    host = host_seat(state) if state.settings.clock.host_pause else None
    return {"paused": bool(e.get("paused")), "by": e.get("by"), "at": e.get("at"), "limit_ms": e.get("limit_ms"),
            "host": host}


register_state_extension(EXT_KEY, state_view)
