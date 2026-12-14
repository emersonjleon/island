"""Island dominion (islands design, WP41): a point for the biggest building on each islet.

Played on maps with several islands (``board.islands.layout`` = ``mother`` or
``archipelago``) when ``board.islands.dominion_points`` > 0. Every island except the
ones players are made to start on (:func:`engine.rules.start_islands.start_island_indexes`:
the biggest with ``mother``, each player's own with separate starts) gives those points to
the player with the biggest building there, like the Longest Road (Emerson, Dec 3,
2026): the first settlement takes it, a bigger building (a city over a settlement, a
megacity over a city) takes it away, and a tie keeps the holder. When the holder's
building goes (war, later), the new biggest takes it, or nobody holds it while several
tie (:func:`engine.rules.longest_road.next_holder`). Resigned players hold nothing.

* ``@after_step(order=ORDER)`` (:func:`update_dominion`): recompute every islet's
  holder; emit ``IslandDominion`` per change and ``Points`` for each seat whose score
  changed (victory runs after this hook, so reaching the target this way wins).

State: ``state.ext["dominion"] = {"holders": {"<island>": seat}}`` (held islands only).
"""
from __future__ import annotations

from typing import Any

from engine.board.topology import land_islands
from engine.events import Event, IslandDominion
from engine.game import after_step
from engine.rules import longest_road, victory
from engine.rules.start_islands import start_island_indexes
from engine.settings.enums import BuildKind, IslandLayout
from engine.state import GameState
from engine.views import register_state_extension

__all__ = ["ORDER", "EXT_KEY", "RANK", "active", "island_of_hex", "sizes", "holders", "update_dominion",
           "state_view"]

ORDER = 810            # after largest population (800), before victory (900)
EXT_KEY = "dominion"
RANK = {BuildKind.SETTLEMENT: 1, BuildKind.CITY: 2, BuildKind.MEGACITY: 3}
"""How big a building is."""


def active(state: GameState) -> bool:
    islands = state.settings.board.islands
    return islands.layout != IslandLayout.SINGLE and islands.dominion_points > 0


def island_of_hex(state: GameState) -> dict[int, int]:
    """Land hex id -> island index (0: the starting island)."""
    return {h: i for i, isl in enumerate(land_islands(state.board.board)) for h in isl}


def sizes(state: GameState) -> dict[int, dict[int, int]]:
    """Island index (not a starting island) -> seat -> rank of that seat's biggest
    building there. A building stands on one island only: islands never touch."""
    of_hex = island_of_hex(state)
    homes = start_island_indexes(state)
    board = state.board.board
    out: dict[int, dict[int, int]] = {}
    for v, b in state.buildings.items():
        if state.player(b.seat).resigned:
            continue
        island = next((of_hex[h] for h in board.vertex_hexes[v] if h in of_hex), None)
        if island is None or island in homes:
            continue
        by_seat = out.setdefault(island, {})
        by_seat[b.seat] = max(by_seat.get(b.seat, 0), RANK.get(b.kind, 0))
    return out


def holders(state: GameState) -> dict[int, int]:
    """Island index -> holder (held islands only)."""
    return {int(k): v for k, v in state.ext.get(EXT_KEY, {}).get("holders", {}).items()}


@after_step(order=ORDER)
def update_dominion(state: GameState, now_ms: int) -> list[Event]:
    if not active(state) or state.phase == "finished" or not state.buildings:
        return []
    points = state.settings.board.islands.dominion_points
    old = holders(state)
    by_island = sizes(state)
    events: list[Event] = []
    new: dict[int, int] = {}
    for island in sorted(set(old) | set(by_island)):
        before = old.get(island)
        after = longest_road.next_holder(before, by_island.get(island, {}), 1)
        if after is not None:
            new[island] = after
        if after == before:
            continue
        events.append(IslandDominion(at=now_ms, island=island, seat=after, previous=before))
        if before is not None:
            state.player(before).points -= points
            events.append(victory.points_changed(state, before, now_ms))
        if after is not None:
            state.player(after).points += points
            events.append(victory.points_changed(state, after, now_ms))
    if new != old:
        state.ext[EXT_KEY] = {"holders": {str(i): s for i, s in sorted(new.items())}}
    return events


def state_view(state: GameState, viewer: int | None) -> dict[str, Any]:
    """Public: island index -> holder ({} when dominion is not played)."""
    if not active(state):
        return {}
    return {"holders": {str(i): s for i, s in sorted(holders(state).items())}}


register_state_extension(EXT_KEY, state_view)
