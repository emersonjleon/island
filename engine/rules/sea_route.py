"""The Longest Sea Route (Emerson, Dec 14, 2026): the longest trail of a seat's roads and
sea routes together, by land and by sea, that crosses the sea at least once.

The Royal Road (:mod:`engine.rules.longest_road`) counts roads only; this award is its
counterpart for players who sail. Each segment counts once, and a vertex with another
player's building splits the trail there (it may end at that vertex but not pass through
it), as with the Royal Road.

* ``@connect(SIG_BUILT)`` (:func:`on_built`): after a road, a sea route or a settlement,
  recompute every seat's length and the holder. Emits ``LongestSeaRoute`` when a length or
  the holder changed, and ``Points`` for each seat whose score changed. A player who
  reaches the target this way wins at once (:func:`engine.rules.victory.finish`).

Award rules (``settings.victory.longest_sea_route``): at least ``min`` segments, and the
same holding rules as the Royal Road (:func:`engine.rules.longest_road.next_holder`).
The holder gets ``points`` extra points.

State: ``state.ext["longest_sea_route"] = {"holder": seat | None, "lengths": {"<seat>": n}}``.
"""
from __future__ import annotations

from typing import Any

from engine.events import Event, LongestSeaRoute
from engine.game import SIG_BUILT, SIG_REMOVED, connect
from engine.rules import longest_road, victory
from engine.settings.enums import BuildKind
from engine.state import GameState

__all__ = ["BUILT_ORDER", "EXT_KEY", "sea_route_length", "lengths", "holder", "on_built", "on_removed", "recompute"]

BUILT_ORDER = longest_road.BUILT_ORDER + 1
EXT_KEY = "longest_sea_route"
_NONE = -1   # no trail from here crosses the sea


def sea_route_length(state: GameState, seat: int) -> int:
    """Segments in ``seat``'s longest trail of finished roads and sea routes that uses at
    least one sea route (0 without sea routes)."""
    sea = {e for e, s in state.routes.items() if s == seat}
    if not sea:
        return 0
    board = state.board.board
    own = sea | {e for e, s in state.roads.items() if s == seat}

    def blocked(v: int) -> bool:
        b = state.buildings.get(v)
        return b is not None and b.seat != seat

    def walk(v: int, used: set[int], crossed: bool) -> int:
        """The longest way on from ``v`` so that the whole trail crosses the sea."""
        best = 0 if crossed else _NONE
        for e, n in zip(board.vertex_edges[v], board.vertex_neighbors[v]):
            if e in own and e not in used:
                now = crossed or e in sea
                used.add(e)
                rest = (0 if now else _NONE) if blocked(n) else walk(n, used, now)
                used.discard(e)
                if rest != _NONE:
                    best = max(best, 1 + rest)
        return best

    starts = {v for e in own for v in board.edge_vertices[e]}
    return max(0, max(walk(v, set(), False) for v in starts))


def _ext(state: GameState) -> dict[str, Any]:
    return state.ext.setdefault(EXT_KEY, {"holder": None, "lengths": {}})


def lengths(state: GameState) -> dict[int, int]:
    """Last computed length per seat (read-only: does not create the ext entry)."""
    return {int(k): v for k, v in state.ext.get(EXT_KEY, {}).get("lengths", {}).items()}


def holder(state: GameState) -> int | None:
    return state.ext.get(EXT_KEY, {}).get("holder")


@connect(SIG_BUILT, order=BUILT_ORDER)
def on_built(state: GameState, now_ms: int, *, seat: int, kind: BuildKind, target: int, setup: bool,
             construction: int, **_: Any) -> list[Event]:
    if BuildKind(kind) not in (BuildKind.ROAD, BuildKind.ROUTE, BuildKind.SETTLEMENT) or state.phase == "finished":
        return []
    return recompute(state, now_ms)


@connect(SIG_REMOVED, order=BUILT_ORDER)
def on_removed(state: GameState, now_ms: int, *, kind: BuildKind, now_kind: BuildKind | None,
               **_: Any) -> list[Event]:
    """A lost road or sea route, or a settlement that is gone (war): measure again."""
    if state.phase == "finished" or not (BuildKind(kind) in (BuildKind.ROAD, BuildKind.ROUTE) or now_kind is None):
        return []
    return recompute(state, now_ms)


def recompute(state: GameState, now_ms: int) -> list[Event]:
    """Measure every seat's trail again and move the award."""
    if not state.routes and EXT_KEY not in state.ext:
        return []   # nobody has sailed yet: nothing to hold
    ext = _ext(state)
    cfg = state.settings.victory.longest_sea_route
    new_lengths = {p.seat: sea_route_length(state, p.seat) for p in state.players}
    old_holder = ext["holder"]
    new_holder = longest_road.next_holder(old_holder, new_lengths, cfg.min)
    if new_lengths == lengths(state) and new_holder == old_holder:
        return []
    ext["lengths"] = {str(s): n for s, n in new_lengths.items()}
    ext["holder"] = new_holder
    events: list[Event] = [LongestSeaRoute(at=now_ms, seat=new_holder, previous=old_holder, lengths=new_lengths)]
    if new_holder == old_holder or cfg.points == 0:
        return events
    if old_holder is not None:
        state.player(old_holder).points -= cfg.points
        events.append(victory.points_changed(state, old_holder, now_ms))
    if new_holder is not None:
        p = state.player(new_holder)
        p.points += cfg.points
        events.append(victory.points_changed(state, new_holder, now_ms))
        if p.points >= state.settings.victory.target and not p.resigned:
            victory.finish(state, new_holder, now_ms)
    return events
