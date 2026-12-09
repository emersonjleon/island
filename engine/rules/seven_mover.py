"""A player places the robber on a 7 (stage 3, ``robber.move_on_seven = player``).

On a 7 (called from :func:`engine.rules.robber.on_seven`):

1. A choice still open from an earlier 7 ends first (the robber moves by itself).
2. The mover is picked among players still in the game whose setup is done, per
   ``robber.seven_mover``: ``fewest_points`` (ties: a random one of them, ``state.rng``),
   ``rotation`` (the next seat after the previous mover) or ``random``. With nobody to
   pick, or no robber on the board, the 7 runs as with ``random_neighbour``.
3. With ``adjacency_timing = before_move`` the robber steals from its targets now.
4. ``RobberChoice`` {seat, until}: the mover has ``robber.seven_move_ms`` to send
   ``move_robber`` {hex, victim}. The hex is any legal robber hex but the current one
   (land, the desert with ``may_enter_desert``, fishing grounds with ``may_enter_fishing``,
   not blocked by a settler). The mover steals ``robber.seven_steal`` random cards from a
   player beside it (not spared; ``victim`` is needed when several hold cards). Emits
   ``RobberPlaced``, ``RobberMoved``, then ``Hand`` of the victim and the mover.
5. When the time runs out, the robber moves by itself (``stay_pct``, random neighbour).
6. With ``adjacency_timing = after_move`` the robber steals from its targets after 4 or 5.

Reject codes: ``robber.no_choice``, ``robber.bad_hex`` {hex}, ``robber.blocked_by_settler``
{hex}, ``robber.need_victim`` {choices}, ``robber.bad_victim`` {victim}.
"""
from __future__ import annotations

from typing import Any

from engine.commands import MoveRobber
from engine.errors import RuleError
from engine.events import Event, Hand, RobberChoice, RobberMoved, RobberPlaced
from engine.game import TIMER_ROBBER_CHOICE, command_handler, timer_handler
from engine.rules import robber
from engine.scheduler import Timer
from engine.settings.enums import AdjacencyTiming, SevenMover, Terrain
from engine.state import GameState
from engine.views import register_state_extension

__all__ = ["EXT_KEY", "pending", "pick_mover", "legal_hexes", "victims", "on_seven", "handle_move", "time_up",
           "state_view"]

EXT_KEY = "robber_choice"


def _ext(state: GameState) -> dict[str, Any]:
    return state.ext.setdefault(EXT_KEY, {"pending": None, "last": None})


def pending(state: GameState) -> dict[str, Any] | None:
    """The open choice {seat, until, timer}, or None."""
    return state.ext.get(EXT_KEY, {}).get("pending")


def _after_move(state: GameState) -> bool:
    return state.settings.robber.adjacency_timing is AdjacencyTiming.AFTER_MOVE


def pick_mover(state: GameState) -> int | None:
    """The seat that places the robber on this 7 (draws from ``state.rng`` when needed)."""
    seats = [p.seat for p in state.players if not p.resigned and p.setup_done]
    if not seats:
        return None
    rule = state.settings.robber.seven_mover
    if rule is SevenMover.ROTATION:
        last = _ext(state)["last"]
        later = [s for s in seats if last is None or s > last]
        return later[0] if later else seats[0]
    if rule is SevenMover.FEWEST_POINTS:
        low = min(state.player(s).points for s in seats)
        seats = [s for s in seats if state.player(s).points == low]
    return seats[0] if len(seats) == 1 else state.rng.choice(seats)


def _hex_ok(state: GameState, h: int) -> bool:
    gb = state.board
    rs = state.settings.robber
    if gb.board.is_land(h):
        return gb.terrain[h] is not Terrain.DESERT or rs.may_enter_desert
    return h in gb.fishing and rs.may_enter_fishing


def legal_hexes(state: GameState) -> list[int]:
    """Hexes the mover may place the robber on (board order)."""
    from engine.rules import settlers  # lazy, as in robber.legal_neighbours
    blocked = settlers.blocked_hexes(state)
    return [h for h in range(len(state.board.board.hexes))
            if h != state.robber_hex and h not in blocked and _hex_ok(state, h)]


def victims(state: GameState, seat: int, h: int) -> list[int]:
    """Players ``seat`` could rob with the robber on ``h`` (beside it, not spared, not ``seat``)."""
    board = state.board.board
    owners = {b.seat for v in board.hex_vertices[h] if (b := state.buildings.get(v)) is not None}
    return sorted(s for s in owners if s != seat and not robber.is_spared(state, s))


def _victim(state: GameState, seat: int, cmd: MoveRobber) -> int | None:
    if state.settings.robber.seven_steal <= 0:
        return None
    near = victims(state, seat, cmd.hex)
    if cmd.victim is not None:
        if cmd.victim not in near:
            raise RuleError("robber.bad_victim", {"victim": cmd.victim})
        return cmd.victim
    with_cards = [s for s in near if state.player(s).hand_count > 0]
    if len(with_cards) > 1:
        raise RuleError("robber.need_victim", {"choices": with_cards})
    return with_cards[0] if with_cards else None


def _check_hex(state: GameState, h: int) -> None:
    from engine.rules import settlers
    if h >= len(state.board.board.hexes) or h == state.robber_hex or not _hex_ok(state, h):
        raise RuleError("robber.bad_hex", {"hex": h})
    if h in settlers.blocked_hexes(state):
        raise RuleError("robber.blocked_by_settler", {"hex": h})


def _close(state: GameState) -> dict[str, Any] | None:
    e = _ext(state)
    choice, e["pending"] = e["pending"], None
    if choice is not None:
        state.timers.cancel(choice.get("timer"))
    return choice


def _finish(state: GameState, now_ms: int) -> list[Event]:
    """The robber moves by itself: the open choice (if any) ran out or was replaced."""
    if _close(state) is None:
        return []
    events = robber.move_on_seven(state, now_ms)
    if _after_move(state):
        events += robber.steal_from_targets(state, state.robber_hex, now_ms)
    return events


def on_seven(state: GameState, now_ms: int) -> list[Event]:
    """Start a choice for this 7 (see the module docstring)."""
    events = _finish(state, now_ms)
    seat = pick_mover(state) if state.robber_hex is not None else None
    if seat is None:
        return events + robber.auto_seven(state, now_ms)
    if not _after_move(state):
        events += robber.steal_from_targets(state, state.robber_hex, now_ms)
    until = now_ms + state.settings.robber.seven_move_ms
    e = _ext(state)
    e["last"] = seat
    e["pending"] = {"seat": seat, "until": until, "timer": state.timers.schedule(until, TIMER_ROBBER_CHOICE)}
    return events + [RobberChoice(at=now_ms, seat=seat, until=until)]


@command_handler("move_robber")
def handle_move(state: GameState, seat: int, cmd: MoveRobber, now_ms: int) -> list[Event]:
    choice = pending(state)
    if choice is None or choice["seat"] != seat:
        raise RuleError("robber.no_choice", {})
    _check_hex(state, cmd.hex)
    victim = _victim(state, seat, cmd)
    _close(state)
    start = state.robber_hex
    state.robber_hex = cmd.hex
    stolen = 0
    hands: list[Event] = []
    if victim is not None:
        lost = robber.steal_random(state, victim, state.settings.robber.seven_steal)
        me = state.player(seat)
        for r, n in lost.items():
            me.hand[r] += n
        stolen = sum(lost.values())
        if stolen:
            hands = [Hand(at=now_ms, seat=s, hand=dict(state.player(s).hand)) for s in (victim, seat)]
    events: list[Event] = [RobberPlaced(at=now_ms, seat=seat, victim=victim, stolen=stolen),
                           RobberMoved(at=now_ms, from_hex=start, to_hex=cmd.hex), *hands]
    if _after_move(state):
        events += robber.steal_from_targets(state, state.robber_hex, now_ms)
    return events


@timer_handler(TIMER_ROBBER_CHOICE)
def time_up(state: GameState, timer: Timer, now_ms: int) -> list[Event]:
    choice = pending(state)
    if choice is None or choice.get("timer") != timer.id:
        return []
    return _finish(state, now_ms)


def state_view(state: GameState, viewer: int | None) -> dict[str, Any]:
    """Public: who is placing the robber and until when ({} when nobody is)."""
    choice = pending(state)
    return {} if choice is None else {"seat": choice["seat"], "until": choice["until"]}


register_state_extension(EXT_KEY, state_view)
