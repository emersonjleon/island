"""Where each player starts on a map with several islands.

* ``mother`` and ``archipelago``: everyone starts on the starting island (index 0 of
  :func:`engine.board.topology.land_islands`, the biggest).
* ``archipelago`` with ``board.islands.separate_starts``: seat ``k`` starts on island
  ``k % islands`` (biggest first), so with enough islands nobody shares one.
* A single island: anywhere.

"Starting" covers the setup settlements and, with settlers, where they land.
"""
from __future__ import annotations

from engine.board.topology import Board, land_islands
from engine.settings.enums import IslandLayout
from engine.state import GameState

__all__ = ["home_island", "separate", "start_island_indexes", "coast_vertices"]


def separate(state: GameState) -> bool:
    """Whether players start on islands of their own."""
    islands = state.settings.board.islands
    return islands.layout == IslandLayout.ARCHIPELAGO and islands.separate_starts


def home_island(state: GameState, seat: int) -> int | None:
    """Index of the island ``seat`` must start on, or None (a single island)."""
    islands = state.settings.board.islands
    if islands.layout == IslandLayout.SINGLE:
        return None
    if separate(state):
        return seat % len(land_islands(state.board.board))
    return 0


def start_island_indexes(state: GameState) -> frozenset[int]:
    """Islands some player starts on."""
    homes = (home_island(state, p.seat) for p in state.players)
    return frozenset(h for h in homes if h is not None)


def coast_vertices(board: Board, island: int) -> list[int]:
    """Coast vertices of island ``island`` in walking order (its outer coastline)."""
    members = set(land_islands(board)[island])
    for cycle, outer in zip(board.coastline_vertex_cycles(), board.coastline_is_outer()):
        if outer and any(h in members for h in board.vertex_hexes[cycle[0]]):
            return cycle
    return []
