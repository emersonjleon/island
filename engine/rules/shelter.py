"""Shelter (war design, WP47; Emerson, Dec 4, 2026): settlers inside their own buildings.

With settlers that stay after setup (``settlers.leave_after_setup`` off), a settler at rest
on one of its player's buildings may go inside (``shelter_settler``, ``inside`` true) while
the building has room: ``settlers.shelter.settlement`` / ``city`` / ``megacity`` settlers
(0 / 2 / 3 by default). Inside it does not work: it does not build, gather or guard against
the robber (:func:`engine.rules.movement.settler_at_rest` is None for it), and, with war,
it cannot be attacked. It comes out with ``inside`` false, or when it is told to walk.

* :func:`capacity`, :func:`sheltered_at`: room and who is inside.
* :func:`eject_over_capacity`: after a building lost a level (:mod:`engine.rules.removal`),
  the settlers that no longer fit come out (highest ids first), standing on the corner.

Reject codes: ``shelter.not_available``, ``shelter.not_your_building`` {vertex},
``shelter.full`` {vertex, capacity}, ``shelter.busy`` {settler}, ``shelter.inside``
{settler}, ``shelter.not_inside`` {settler}, ``movement.unknown_settler`` {settler},
``movement.not_your_settler`` {settler}.
"""
from __future__ import annotations

from engine.commands import ShelterSettler
from engine.errors import RuleError
from engine.events import Event, SettlerSheltered
from engine.game import command_handler
from engine.settings.enums import BuildKind
from engine.state import GameState, Settler

__all__ = ["capacity", "sheltered_at", "eject_over_capacity", "shelter_settler"]


def capacity(state: GameState, vertex: int) -> int:
    """Settlers the building on ``vertex`` can shelter (0 without a building)."""
    b = state.buildings.get(vertex)
    if b is None:
        return 0
    cfg = state.settings.settlers.shelter
    return {BuildKind.SETTLEMENT: cfg.settlement, BuildKind.CITY: cfg.city,
            BuildKind.MEGACITY: cfg.megacity}.get(b.kind, 0)


def sheltered_at(state: GameState, vertex: int) -> list[Settler]:
    """Settlers sheltered in the building on ``vertex``, by id."""
    return [s for _, s in sorted(state.settlers.items()) if s.sheltered and s.vertex == vertex]


def _set(s: Settler, inside: bool, now_ms: int) -> SettlerSheltered:
    s.sheltered = inside
    return SettlerSheltered(at=now_ms, settler=s.id, seat=s.seat, vertex=s.vertex, inside=inside)


def eject_over_capacity(state: GameState, vertex: int, now_ms: int) -> list[Event]:
    """Bring out the settlers that no longer fit in the building on ``vertex`` (or all of
    them when it is gone or belongs to someone else)."""
    inside = sheltered_at(state, vertex)
    b = state.buildings.get(vertex)
    room = 0 if b is None else capacity(state, vertex)
    keep = [s for s in inside if b is not None and s.seat == b.seat][:room]
    return [_set(s, False, now_ms) for s in reversed(inside) if s not in keep]


def _own(state: GameState, seat: int, sid: int) -> Settler:
    s = state.settlers.get(sid)
    if s is None:
        raise RuleError("movement.unknown_settler", {"settler": sid})
    if s.seat != seat:
        raise RuleError("movement.not_your_settler", {"settler": sid})
    return s


@command_handler("shelter_settler")
def shelter_settler(state: GameState, seat: int, cmd: ShelterSettler, now_ms: int) -> list[Event]:
    if state.settings.settlers.leave_after_setup:
        raise RuleError("shelter.not_available", {})
    s = _own(state, seat, cmd.settler)
    if not cmd.inside:
        if not s.sheltered:
            raise RuleError("shelter.not_inside", {"settler": s.id})
        return [_set(s, False, now_ms)]
    if s.sheltered:
        raise RuleError("shelter.inside", {"settler": s.id})
    if s.boat is not None or s.step is not None or s.path or any(
            c.builder == s.id for c in state.constructions.values()):
        raise RuleError("shelter.busy", {"settler": s.id})
    b = state.buildings.get(s.vertex)
    if b is None or b.seat != seat:
        raise RuleError("shelter.not_your_building", {"vertex": s.vertex})
    room = capacity(state, s.vertex)
    if len(sheltered_at(state, s.vertex)) >= room:
        raise RuleError("shelter.full", {"vertex": s.vertex, "capacity": room})
    return [_set(s, True, now_ms)]
