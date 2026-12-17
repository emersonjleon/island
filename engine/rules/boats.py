"""Sailing fishing boats (Emerson, Dec 14, 2026): boats stand out at sea, sail from sea
corner to sea corner and carry settlers from one island to another.

* A **sea corner** is a vertex that touches no land hex. Boats stand only on sea corners
  and sail only along edges between two sea corners (open sea).
* **One boat stopped per corner.** A boat may sail past other boats and stop on a corner
  next to one, but never stop where another boat stands or is heading
  (:func:`taken_corners`: each boat's stop, the end of its course).
* ``@command_handler("move_boat")`` :func:`move_boat`: the owner sends a boat to a free sea
  corner; a boat already sailing finishes its edge first. Each edge takes
  ``navigation.boat_ms_per_edge``.
* ``@timer_handler(TIMER_BOAT_ARRIVE)`` :func:`boat_arrive`: the boat reaches the next
  corner; settlers aboard go with it.
* ``@command_handler("board_boat")`` :func:`board_boat`: an own settler at rest on a land
  corner next to an own stopped boat goes aboard (up to ``navigation.boat_capacity``).
* ``@command_handler("leave_boat")`` :func:`leave_boat`: a settler aboard a stopped boat
  goes ashore at a land corner next to it.

A settler aboard has ``settler.boat`` set and its ``vertex`` is the boat's; it cannot walk,
build or gather until it goes ashore.

Reject codes: ``boat.unknown`` {boat}, ``boat.not_yours`` {boat}, ``boat.not_sea``
{vertex}, ``boat.corner_taken`` {vertex}, ``boat.unreachable`` {boat, to},
``boat.already_there`` {boat}, ``boat.sailing`` {boat}, ``boat.full`` {boat},
``boat.not_next_to`` {settler, boat, vertex}, ``boat.not_aboard`` {settler}, ``boat.foreign_building`` {settler, vertex},
``boat.aboard`` {settler}, ``boat.settler_busy`` {settler}, ``movement.unknown_settler``,
``movement.not_your_settler``.
"""
from __future__ import annotations

from collections import deque
from functools import lru_cache

from engine.board.topology import Board
from engine.commands import BoardBoat, LeaveBoat, MoveBoat
from engine.errors import RuleError
from engine.events import BoatArrived, BoatPath, BoatStep, Event, SettlerAshore, SettlerBoarded
from engine.game import command_handler, timer_handler
from engine.scheduler import Timer
from engine.state import Boat, GameState, Settler, SettlerStep

__all__ = [
    "TIMER_BOAT_ARRIVE", "sea_corner", "sail_edges", "sail_path", "boat_stop", "boat_at_rest", "taken_corners",
    "aboard", "move_boat", "boat_arrive", "board_boat", "leave_boat",
]

TIMER_BOAT_ARRIVE = "boat_arrive"   # payload {"boat"}


# ---------------------------------------------------------------------- graph
def sea_corner(board: Board, v: int) -> bool:
    """``v`` is a vertex id that touches no land hex."""
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < len(board.vertices) \
        and not board.land_vertex(v)


@lru_cache(maxsize=32)
def sail_edges(board: Board) -> tuple[tuple[tuple[int, int], ...], ...]:
    """Per vertex id: ``((edge, neighbour), ...)`` towards other sea corners (empty for land)."""
    out: list[tuple[tuple[int, int], ...]] = []
    for v in range(len(board.vertices)):
        if board.land_vertex(v):
            out.append(())
            continue
        out.append(tuple((e, n) for e, n in zip(board.vertex_edges[v], board.vertex_neighbors[v])
                         if not board.land_vertex(n)))
    return tuple(out)


def sail_path(board: Board, start: int, goal: int) -> list[int] | None:
    """The corners to sail through from ``start`` to ``goal`` (``start`` left out, ``goal``
    last), fewest edges first; None if the sea does not join them. Breadth first in
    ``vertex_neighbors`` order, so ties resolve the same way every time. ``start`` may be a
    land corner (boats moored at the coast in games saved before boats could sail)."""
    if start == goal:
        return []
    graph = sail_edges(board)
    first = graph[start] if not board.land_vertex(start) else tuple(
        (e, n) for e, n in zip(board.vertex_edges[start], board.vertex_neighbors[start]) if not board.land_vertex(n))
    prev: dict[int, int] = {start: start}
    queue: deque[int] = deque()
    for _, n in first:
        if n not in prev:
            prev[n] = start
            queue.append(n)
    while queue:
        x = queue.popleft()
        if x == goal:
            path = [x]
            while prev[path[-1]] != start:
                path.append(prev[path[-1]])
            return path[::-1]
        for _, n in graph[x]:
            if n not in prev:
                prev[n] = x
                queue.append(n)
    return None


def _edge_between(board: Board, a: int, b: int) -> int | None:
    for e, n in zip(board.vertex_edges[a], board.vertex_neighbors[a]):
        if n == b:
            return e
    return None


# ---------------------------------------------------------------------- query
def boat_stop(b: Boat) -> int:
    """Where the boat ends up: the end of its course, or where it stands."""
    if b.path:
        return b.path[-1]
    return b.step.to_v if b.step is not None else b.vertex


def boat_at_rest(b: Boat) -> bool:
    return b.step is None and not b.path


def taken_corners(state: GameState, but: int | None = None) -> set[int]:
    """Corners where a boat (other than ``but``) stands or is heading."""
    return {boat_stop(b) for bid, b in state.boats.items() if bid != but}


def aboard(state: GameState, boat_id: int) -> list[Settler]:
    return [s for _, s in sorted(state.settlers.items()) if s.boat == boat_id]


def _own_boat(state: GameState, seat: int, boat_id: int) -> Boat:
    b = state.boats.get(boat_id)
    if b is None:
        raise RuleError("boat.unknown", {"boat": boat_id})
    if b.seat != seat:
        raise RuleError("boat.not_yours", {"boat": boat_id})
    return b


def _own_settler(state: GameState, seat: int, settler_id: int) -> Settler:
    s = state.settlers.get(settler_id)
    if s is None:
        raise RuleError("movement.unknown_settler", {"settler": settler_id})
    if s.seat != seat:
        raise RuleError("movement.not_your_settler", {"settler": settler_id})
    return s


# -------------------------------------------------------------------- sailing
@command_handler("move_boat")
def move_boat(state: GameState, seat: int, cmd: MoveBoat, now_ms: int) -> list[Event]:
    b = _own_boat(state, seat, cmd.boat)
    board = state.board.board
    to = cmd.to_vertex
    if not sea_corner(board, to):
        raise RuleError("boat.not_sea", {"vertex": to})
    if to in taken_corners(state, but=b.id):
        raise RuleError("boat.corner_taken", {"vertex": to})
    start = b.step.to_v if b.step is not None else b.vertex
    if b.step is None and to == b.vertex:
        raise RuleError("boat.already_there", {"boat": b.id})
    path = sail_path(board, start, to)
    if path is None:
        raise RuleError("boat.unreachable", {"boat": b.id, "to": to})
    # ---- validated; mutate from here on
    b.path = path
    events: list[Event] = []
    if b.step is None and b.path:
        events.append(_start_step(state, b, now_ms))
    events.append(BoatPath(at=now_ms, boat=b.id, seat=b.seat, path=list(b.path)))
    return events


def _start_step(state: GameState, b: Boat, now_ms: int) -> BoatStep:
    """Leave ``b.vertex`` towards ``b.path[0]``."""
    to_v = b.path.pop(0)
    edge = _edge_between(state.board.board, b.vertex, to_v)
    assert edge is not None, "sail_path gives neighbouring corners"
    t1 = now_ms + state.settings.navigation.boat_ms_per_edge
    b.step = SettlerStep(edge=edge, from_v=b.vertex, to_v=to_v, t0=now_ms, t1=t1)
    b.timer_id = state.timers.schedule(t1, TIMER_BOAT_ARRIVE, {"boat": b.id})
    return BoatStep(at=now_ms, boat=b.id, seat=b.seat, edge=edge, from_v=b.step.from_v, to_v=to_v, t0=now_ms, t1=t1)


@timer_handler(TIMER_BOAT_ARRIVE)
def boat_arrive(state: GameState, timer: Timer, now_ms: int) -> list[Event]:
    """Finish the current edge (stale timers are ignored); settlers aboard come along."""
    b = state.boats.get(timer.payload.get("boat"))  # type: ignore[arg-type]
    if b is None or b.step is None or b.timer_id != timer.id:
        return []
    b.vertex = b.step.to_v
    b.step = None
    b.timer_id = None
    for s in aboard(state, b.id):
        s.vertex = b.vertex
    events: list[Event] = [BoatArrived(at=now_ms, boat=b.id, seat=b.seat, vertex=b.vertex)]
    if b.path:
        events.append(_start_step(state, b, now_ms))
    return events


# ------------------------------------------------------------- passengers
def _next_to(board: Board, a: int, b: int) -> bool:
    return b in board.vertex_neighbors[a]


@command_handler("board_boat")
def board_boat(state: GameState, seat: int, cmd: BoardBoat, now_ms: int) -> list[Event]:
    s = _own_settler(state, seat, cmd.settler)
    b = _own_boat(state, seat, cmd.boat)
    if s.boat is not None:
        raise RuleError("boat.aboard", {"settler": s.id})
    if s.step is not None or s.path:
        raise RuleError("boat.settler_busy", {"settler": s.id})
    if any(c.builder == s.id for c in state.constructions.values()):
        raise RuleError("boat.settler_busy", {"settler": s.id})
    if not boat_at_rest(b):
        raise RuleError("boat.sailing", {"boat": b.id})
    if not _next_to(state.board.board, s.vertex, b.vertex):
        raise RuleError("boat.not_next_to", {"settler": s.id, "boat": b.id, "vertex": s.vertex})
    if len(aboard(state, b.id)) >= state.settings.navigation.boat_capacity:
        raise RuleError("boat.full", {"boat": b.id})
    s.boat = b.id
    s.vertex = b.vertex
    return [SettlerBoarded(at=now_ms, settler=s.id, seat=s.seat, boat=b.id, vertex=b.vertex)]


@command_handler("leave_boat")
def leave_boat(state: GameState, seat: int, cmd: LeaveBoat, now_ms: int) -> list[Event]:
    s = _own_settler(state, seat, cmd.settler)
    if s.boat is None:
        raise RuleError("boat.not_aboard", {"settler": s.id})
    b = state.boats[s.boat]
    board = state.board.board
    v = cmd.vertex
    if not boat_at_rest(b):
        raise RuleError("boat.sailing", {"boat": b.id})
    if not (0 <= v < len(board.vertices)) or not board.land_vertex(v) or not _next_to(board, b.vertex, v):
        raise RuleError("boat.not_next_to", {"settler": s.id, "boat": b.id, "vertex": v})
    b_here = state.buildings.get(v)
    if b_here is not None and b_here.seat != seat:
        raise RuleError("boat.foreign_building", {"settler": s.id, "vertex": v})
    s.boat = None
    s.vertex = v
    return [SettlerAshore(at=now_ms, settler=s.id, seat=s.seat, boat=b.id, vertex=v)]
