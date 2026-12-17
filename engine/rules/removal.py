"""Taking pieces off the board (war design, WP47): the ground work for raids and sieges.

No command calls these yet; the war packages (WP48, WP49) will. Each function changes the
board, then keeps everything that depends on it right:

* the piece goes back to its owner's supply (``pieces_left``);
* :data:`engine.game.SIG_REMOVED` is emitted, so victory takes the building's points
  away and the Royal Road and the Longest Sea Route are measured again (a lost road can
  cost the award; a lost settlement can join a rival's road again);
* constructions that are no longer legal are cancelled (``conflict``), for example a
  city being built on a settlement that is gone, or a road that no longer joins the
  network;
* settlers sheltered in a building that lost its room come out
  (:func:`engine.rules.shelter.eject_over_capacity`).

Roads and sea routes cut off from the rest of the network stay where they are.

Island dominion, the Largest Population, sight and the buildable sets are recomputed by
their own after-step hooks.

* :func:`remove_road` / :func:`remove_route`: the road or sea route on ``edge`` goes.
* :func:`downgrade_building`: a megacity becomes a city, a city a settlement, and a
  settlement goes. The smaller building needs a piece from the owner's supply; with none
  left it goes down one more level (a settlement with no settlement piece left is
  removed).

Each returns its events, first :class:`engine.events.PieceRemoved` (``points_after``
counts the points it cost), then the listeners' events.
"""
from __future__ import annotations

from engine.errors import EngineError
from engine.events import Event, PieceRemoved
from engine.game import SIG_REMOVED, emit
from engine.rules import construction, shelter
from engine.settings.enums import BuildKind
from engine.state import Building, GameState

__all__ = ["remove_road", "remove_route", "downgrade_building", "SMALLER"]

SMALLER: dict[BuildKind, BuildKind | None] = {
    BuildKind.MEGACITY: BuildKind.CITY, BuildKind.CITY: BuildKind.SETTLEMENT, BuildKind.SETTLEMENT: None,
}
"""The building one level down (None: nothing is left)."""


def _give_back(state: GameState, seat: int, kind: BuildKind) -> None:
    p = state.player(seat)
    p.pieces_left[kind] = p.pieces_left.get(kind, 0) + 1


def _after(state: GameState, seat: int, kind: BuildKind, target: int, now_kind: BuildKind | None,
           reason: str, now_ms: int) -> list[Event]:
    listener = emit(state, SIG_REMOVED, now_ms, seat=seat, kind=kind, target=target, now_kind=now_kind)
    removed = PieceRemoved(at=now_ms, seat=seat, kind=kind, target=target, now_kind=now_kind, reason=reason,
                           points_after=state.player(seat).points)
    events: list[Event] = [removed, *listener]
    if kind not in (BuildKind.ROAD, BuildKind.ROUTE):
        events += shelter.eject_over_capacity(state, target, now_ms)
    return events + construction.cancel_conflicts(state, now_ms)


def _remove_edge(state: GameState, pieces: dict[int, int], kind: BuildKind, edge: int, reason: str,
                 now_ms: int) -> list[Event]:
    seat = pieces.pop(edge, None)
    if seat is None:
        raise EngineError(f"removal: no {kind.value} on edge {edge}")
    _give_back(state, seat, kind)
    return _after(state, seat, kind, edge, None, reason, now_ms)


def remove_road(state: GameState, edge: int, reason: str, now_ms: int) -> list[Event]:
    """Take the road on ``edge`` off the board (it goes back to its owner)."""
    return _remove_edge(state, state.roads, BuildKind.ROAD, edge, reason, now_ms)


def remove_route(state: GameState, edge: int, reason: str, now_ms: int) -> list[Event]:
    """Take the sea route on ``edge`` off the board (it goes back to its owner)."""
    return _remove_edge(state, state.routes, BuildKind.ROUTE, edge, reason, now_ms)


def downgrade_building(state: GameState, vertex: int, reason: str, now_ms: int) -> list[Event]:
    """The building on ``vertex`` loses one level (see the module docstring)."""
    b = state.buildings.get(vertex)
    if b is None:
        raise EngineError(f"removal: no building on vertex {vertex}")
    p = state.player(b.seat)
    _give_back(state, b.seat, b.kind)
    now_kind = SMALLER[b.kind]
    while now_kind is not None and p.pieces_left.get(now_kind, 0) <= 0:
        now_kind = SMALLER[now_kind]
    if now_kind is None:
        del state.buildings[vertex]
    else:
        p.pieces_left[now_kind] -= 1
        state.buildings[vertex] = Building(seat=b.seat, kind=now_kind)
    return _after(state, b.seat, b.kind, vertex, now_kind, reason, now_ms)
