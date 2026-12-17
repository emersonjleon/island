"""Sailing for the computer players (Emerson, Dec 14, 2026: the bots must know how to sail).

A bot that plays with ``navigation.enabled`` uses this mixin to:

* **build sea routes** towards the best free coast spot it cannot reach by land
  (:meth:`NavalMixin.route_step`): a breadth-first search over free open-sea edges from its
  network picks the spot (yield, a new island for its dominion, few segments) and the route
  is built one segment at a time, using the free segments of a paid route first;
* **build fishing boats** at the sea end of its routes (:meth:`NavalMixin.boat_step`) and
  sail each idle boat to the sea corner that fishes most (:meth:`NavalMixin.fishing_moves`);
* **ferry settlers** (:meth:`NavalMixin.naval_moves`) when a settler must reach another
  island: to found a settlement on a far coast (``navigation.settler_founds_coast``) or to
  build there when every build needs a settler (``settlers.builder_required = always``).
  The boat sails to a corner beside the settler's coast, the settler walks there and goes
  aboard, the boat sails to the far island and the settler goes ashore.

Everything is worked out again from the state at each look (only the ferry's job is
remembered, and checked again each time), so a bot rebuilt after a restart picks up where
the old one left off. Like the rest of the bots, nothing here touches ``state.rng``.
"""
from __future__ import annotations

from collections import deque
from functools import lru_cache
from typing import Any

from engine.board.topology import Board, land_islands
from engine.rng import Rng
from engine.rules import boats, movement, placement
from engine.rules.start_islands import home_island
from engine.settings.enums import BuildKind
from engine.state import Boat, GameState

__all__ = ["NavalMixin", "walk_component", "fish_score"]

Intent = dict[str, Any]
ROUTE, BOAT, SETTLEMENT = BuildKind.ROUTE, BuildKind.BOAT, BuildKind.SETTLEMENT

SEA_REACH = 8          # the most route segments a bot plans ahead
SEGMENT_COST = 3       # spot score lost per segment still to build
NEW_ISLAND_BONUS = 8   # spot score for an island where the bot has no building yet
MAX_BOATS = 2          # boats a bot keeps


@lru_cache(maxsize=32)
def walk_component(board: Board) -> tuple[int, ...]:
    """Per vertex id: which piece of land a settler can walk to it from (-1: open sea).
    Settlers walk land edges only, so each island (or islands touching at a corner) is one."""
    comp = [-1] * len(board.vertices)
    n = 0
    for start in board.land_vertices:
        if comp[start] != -1:
            continue
        comp[start] = n
        queue = deque([start])
        while queue:
            v = queue.popleft()
            for e, w in zip(board.vertex_edges[v], board.vertex_neighbors[v]):
                if board.land_edge(e) and comp[w] == -1:
                    comp[w] = n
                    queue.append(w)
        n += 1
    return tuple(comp)


def fish_score(state: GameState, v: int, pips: Any) -> int:
    """Dice combinations of the producing hexes around a sea corner (its fishing grounds),
    the robber's hex left out."""
    gb = state.board
    return sum(pips(gb.token[h], state) for h in gb.board.vertex_hexes[v]
               if gb.hex_resource(h) is not None and h != state.robber_hex)


class NavalMixin:
    """Sailing decisions; mixed into :class:`engine.sim.bots.GreedyBot`."""

    seat: int
    rng: Rng
    ferry: tuple[int, int] | None = None   # (settler, far land vertex): carry it there
    found: tuple[int, int] | None = None   # (settler, far coast spot): found a settlement there

    # ------------------------------------------------------------------ helpers
    def sailing(self, state: GameState) -> bool:
        return state.settings.navigation.enabled and state.phase != "finished"

    def _may_build(self, state: GameState, kind: BuildKind) -> bool:
        """Navigation is on, the age allows ``kind`` and a piece is left (cost aside)."""
        _, err = placement.mode_error(state, self.seat, kind)
        return err is None and state.player(self.seat).pieces_left.get(kind, 0) > 0

    def _building(self, state: GameState, kind: BuildKind) -> bool:
        return any(c.seat == self.seat and c.kind is kind for c in state.constructions.values())

    def _home(self, state: GameState) -> frozenset[int]:
        island = home_island(state, self.seat)
        return frozenset() if island is None else frozenset(land_islands(state.board.board)[island])

    def _island_of(self, state: GameState, v: int) -> int | None:
        board = state.board.board
        for i, hexes in enumerate(land_islands(board)):
            if any(h in hexes for h in board.vertex_hexes[v]):
                return i
        return None

    def _islands_held(self, state: GameState) -> set[int | None]:
        return {self._island_of(state, v) for v, b in state.buildings.items() if b.seat == self.seat}

    def _free_spot(self, state: GameState, v: int) -> bool:
        """Land, empty, no building next to it and no opponent settlement going up there."""
        board = state.board.board
        if not board.land_vertex(v) or v in state.buildings:
            return False
        if any(n in state.buildings for n in board.vertex_neighbors[v]):
            return False
        return not any(c.kind is SETTLEMENT and c.seat != self.seat
                       and (c.target == v or c.target in board.vertex_neighbors[v])
                       for c in state.constructions.values())

    def _spot_value(self, state: GameState, v: int, held: set[int | None]) -> int:
        from engine.sim.bots import vertex_score
        bonus = NEW_ISLAND_BONUS if self._island_of(state, v) not in held else 0
        return 2 * vertex_score(state, v) + bonus

    # --------------------------------------------------------------- sea routes
    def _network(self, state: GameState) -> set[int]:
        """Vertices a new road or route may start from."""
        board = state.board.board
        out = {v for v, b in state.buildings.items() if b.seat == self.seat}
        for e in [*(e for e, s in state.roads.items() if s == self.seat),
                  *(e for e, s in state.routes.items() if s == self.seat)]:
            for v in board.edge_vertices[e]:
                b = state.buildings.get(v)
                if b is None or b.seat == self.seat:
                    out.add(v)
        return out

    def sea_plan(self, state: GameState) -> tuple[int, list[int]] | None:
        """``(spot, edges)``: the best free coast spot reached over free open sea from the
        network, and the route segments to build there in order; None if there is none."""
        board = state.board.board
        net = self._network(state)
        free_sea = {e for e in placement.sea_edges(state) if e not in state.roads and e not in state.routes}
        prev: dict[int, tuple[int, int] | None] = {v: None for v in sorted(net)}
        dist = {v: 0 for v in prev}
        queue = deque(sorted(net))
        best: tuple[int, int] | None = None   # (score, -spot)
        held = self._islands_held(state)
        while queue:
            v = queue.popleft()
            d = dist[v]
            if d > 0 and self._free_spot(state, v):
                score = self._spot_value(state, v, held) - SEGMENT_COST * d
                if best is None or (score, -v) > best:
                    best = (score, -v)
            if d >= SEA_REACH:
                continue
            for e, w in zip(board.vertex_edges[v], board.vertex_neighbors[v]):
                if e in free_sea and w not in prev:
                    b = state.buildings.get(w)
                    if b is not None and b.seat != self.seat:
                        continue
                    prev[w] = (v, e)
                    dist[w] = d + 1
                    queue.append(w)
        if best is None or best[0] <= 0:
            return None
        spot = -best[1]
        edges: list[int] = []
        x = spot
        while prev[x] is not None:
            v, e = prev[x]   # type: ignore[misc]
            edges.append(e)
            x = v
        return spot, edges[::-1]

    def route_step(self, state: GameState) -> Intent | None:
        """The next sea route segment towards :meth:`sea_plan`, or a bank trade towards its
        cost; None when there is nothing to sail to (or a segment is still being built)."""
        if not self.sailing(state) or not self._may_build(state, ROUTE) or self._building(state, ROUTE):
            return None
        if state.player(self.seat).pieces_left.get(SETTLEMENT, 0) <= 0:
            return None   # nothing left to found at the end of it
        plan = self.sea_plan(state)
        if plan is None:
            return None
        edge = plan[1][0]
        err = placement.build_error(state, self.seat, ROUTE, edge)
        if err is None:
            return {"a": "build", "kind": ROUTE.value, "edge": edge}
        if err.code == "build.cannot_afford":
            return self._trade_toward(state, placement.build_cost(state, self.seat, ROUTE), 2)  # type: ignore[attr-defined]
        return None

    # -------------------------------------------------------------------- boats
    def boat_step(self, state: GameState) -> Intent | None:
        """A fishing boat at the sea end of a route, where it fishes most (up to
        ``MAX_BOATS``); None when it cannot or need not build one."""
        if not self.sailing(state) or not self._may_build(state, BOAT) or self._building(state, BOAT):
            return None
        if sum(1 for b in state.boats.values() if b.seat == self.seat) >= MAX_BOATS:
            return None
        options = placement.legal_targets(state, self.seat, BOAT)
        if not options:
            return None
        from engine.sim.bots import pips
        v = max(options, key=lambda c: (fish_score(state, c, pips), -c))
        return {"a": "build", "kind": BOAT.value, "vertex": v}

    def _my_boats(self, state: GameState) -> list[Boat]:
        return [b for _, b in sorted(state.boats.items()) if b.seat == self.seat]

    def _sea_distances(self, state: GameState, start: int) -> dict[int, int]:
        """Edges a boat sails from ``start`` to each sea corner it can reach."""
        graph = boats.sail_edges(state.board.board)
        dist = {start: 0}
        queue = deque([start])
        while queue:
            v = queue.popleft()
            for _, n in graph[v]:
                if n not in dist:
                    dist[n] = dist[v] + 1
                    queue.append(n)
        return dist

    def fishing_moves(self, state: GameState, skip: set[int]) -> list[Intent]:
        """Sail each idle boat (empty, at rest, not in ``skip``) to the free sea corner that
        fishes most, when that beats where it is."""
        from engine.sim.bots import pips
        out: list[Intent] = []
        for b in self._my_boats(state):
            if b.id in skip or not boats.boat_at_rest(b) or boats.aboard(state, b.id):
                continue
            taken = boats.taken_corners(state, but=b.id)
            dist = self._sea_distances(state, b.vertex)
            here = fish_score(state, b.vertex, pips)
            best = max((c for c in dist if c not in taken), key=lambda c: (fish_score(state, c, pips), -dist[c], -c),
                       default=None)
            if best is not None and best != b.vertex and fish_score(state, best, pips) > here:
                out.append({"a": "move_boat", "boat": b.id, "to_vertex": best})
        return out

    # ------------------------------------------------------------------- ferry
    def naval_moves(self, state: GameState) -> tuple[list[Intent], set[int]]:
        """Boat and settler moves for this look, and the settlers kept for a job there (so
        they are not sent off to gather): founding a far coast, then any settler waiting to
        be carried to a build (:meth:`carry_to`), then idle boats off to fish."""
        if not self.sailing(state):
            return [], set()
        out: list[Intent] = []
        used: set[int] = set()
        pinned: set[int] = set()
        found = self._found_job(state)
        if found is not None:
            sid, dest = found
            pinned.add(sid)
            out += self._found_steps(state, sid, dest, used)
        if self.ferry is not None and not self._job_valid(state, *self.ferry):
            self.ferry = None
        if self.ferry is not None and self.ferry[0] not in pinned:
            pinned.add(self.ferry[0])
            out += self._ferry_steps(state, *self.ferry, used)
        return out + self.fishing_moves(state, used), pinned

    def _job_valid(self, state: GameState, sid: int, dest: int) -> bool:
        """The settler still has to cross the sea to reach ``dest``."""
        s = state.settlers.get(sid)
        if s is None or s.seat != self.seat:
            return False
        if s.boat is not None:
            return True   # aboard: land it
        comp = walk_component(state.board.board)
        return comp[s.vertex] != comp[dest]

    # founding a far coast (navigation.settler_founds_coast)
    def _found_job(self, state: GameState) -> tuple[int, int] | None:
        """The settler sent to found a settlement on a far coast and the spot, kept from
        look to look while the spot is still free (or its settlement is going up)."""
        nav = state.settings.navigation
        if not (nav.settler_founds_coast and self._my_boats(state)):
            self.found = None
            return None
        job = self.found
        if job is not None and not self._found_valid(state, *job):
            job = None
        if job is None:
            job = self._pick_found(state)
        self.found = job
        return job

    def _found_valid(self, state: GameState, sid: int, dest: int) -> bool:
        s = state.settlers.get(sid)
        if s is None or s.seat != self.seat:
            return False
        if any(c.seat == self.seat and c.kind is SETTLEMENT and c.target == dest for c in state.constructions.values()):
            return True
        return self._free_spot(state, dest) and state.player(self.seat).pieces_left.get(SETTLEMENT, 0) > 0

    def _pick_found(self, state: GameState) -> tuple[int, int] | None:
        p = state.player(self.seat)
        if p.pieces_left.get(SETTLEMENT, 0) <= 0 or not p.setup_done:
            return None
        board = state.board.board
        comp = walk_component(board)
        home = self._home(state)
        held = self._islands_held(state)
        busy = {c.builder for c in state.constructions.values() if c.builder is not None}
        mine = [s for _, s in sorted(state.settlers.items()) if s.seat == self.seat and s.id not in busy and not s.soldier]
        if not mine:
            return None
        spots = [v for v in board.coastal_vertices
                 if home and not any(h in home for h in board.vertex_hexes[v])
                 and self._free_spot(state, v) and self._landing_corners(state, v)]
        if not spots:
            return None
        dest = max(spots, key=lambda v: (self._spot_value(state, v, held), -v))
        aboard = [s for s in mine if s.boat is not None]
        return (aboard[0].id if aboard else mine[-1].id), dest

    def _found_steps(self, state: GameState, sid: int, dest: int, used: set[int]) -> list[Intent]:
        s = state.settlers[sid]
        if any(c.seat == self.seat and c.kind is SETTLEMENT and c.target == dest for c in state.constructions.values()):
            return []   # going up: the settler stays
        comp = walk_component(state.board.board)
        if s.boat is not None or comp[s.vertex] != comp[dest]:
            return self._ferry_steps(state, sid, dest, used)
        at = movement.settler_at_rest(state, sid)
        if at != dest:
            if (s.path[-1] if s.path else s.step.to_v if s.step else s.vertex) == dest:
                return []
            return [{"a": "move_settler", "settler": sid, "to_vertex": dest, "mode": "replace"}]
        err = placement.build_error(state, self.seat, SETTLEMENT, dest)
        if err is None:
            return [{"a": "build", "kind": SETTLEMENT.value, "vertex": dest, "settler": sid}]
        if err.code == "build.cannot_afford":
            t = self._trade_toward(state, placement.build_cost(state, self.seat, SETTLEMENT), 2)  # type: ignore[attr-defined]
            return [] if t is None else [t]
        return []

    # carrying a settler over
    def _landing_corners(self, state: GameState, v: int) -> list[int]:
        """Sea corners next to land vertex ``v``."""
        board = state.board.board
        return [n for n in board.vertex_neighbors[v] if boats.sea_corner(board, n)]

    def _shore_pairs(self, state: GameState, component: int, near: int) -> list[tuple[int, int, int]]:
        """``(cost, land vertex, sea corner)`` for each coast vertex of ``component`` with a
        sea corner beside it, nearest ``near`` first (a hex-distance guess)."""
        from engine.board import coords
        board = state.board.board
        comp = walk_component(board)
        hn = board.hexes[board.vertex_hexes[near][0]]
        out = []
        for v in board.coastal_vertices:
            if comp[v] != component or not movement.can_stop(state, self.seat, v):
                continue
            hv = board.hexes[board.vertex_hexes[v][0]]
            for c in self._landing_corners(state, v):
                out.append((coords.hex_distance(hv, hn), v, c))
        return sorted(out)

    def _ferry_steps(self, state: GameState, sid: int, dest: int, used: set[int]) -> list[Intent]:
        """Carry settler ``sid`` to the island of ``dest``: fetch it with a boat, take it
        aboard, sail over and put it ashore. Marks the boat in ``used``."""
        s = state.settlers[sid]
        board = state.board.board
        comp = walk_component(board)
        if s.boat is not None:
            b = state.boats[s.boat]
            used.add(b.id)
            if not boats.boat_at_rest(b):
                return []
            shore = [v for v in board.vertex_neighbors[b.vertex] if board.land_vertex(v) and comp[v] == comp[dest]
                     and movement.can_stop(state, self.seat, v)]
            if shore:
                return [{"a": "leave_boat", "settler": sid, "vertex": min(shore)}]
            corner = self._corner_near(state, b, comp[dest], dest)
            return [] if corner is None else [{"a": "move_boat", "boat": b.id, "to_vertex": corner}]
        cap = state.settings.navigation.boat_capacity
        fleet = [b for b in self._my_boats(state) if b.id not in used and len(boats.aboard(state, b.id)) < cap]
        if not fleet:
            return []
        at = movement.settler_at_rest(state, sid)
        for b in fleet:
            if at is not None and boats.boat_at_rest(b) and b.vertex in board.vertex_neighbors[at]:
                used.add(b.id)
                return [{"a": "board_boat", "settler": sid, "boat": b.id}]
        here = s.path[-1] if s.path else s.step.to_v if s.step is not None else s.vertex
        best: tuple[int, int, int, int] | None = None   # (cost, land vertex, corner, boat)
        for b in fleet:
            dist = self._sea_distances(state, boats.boat_stop(b) if b.step is None else b.step.to_v)
            taken = boats.taken_corners(state, but=b.id)
            for cost, v, c in self._shore_pairs(state, comp[s.vertex], here):
                if c in dist and c not in taken:
                    key = (cost * 2 + dist[c], v, c, b.id)
                    if best is None or key < best:
                        best = key
                    break
        if best is None:
            return []
        _, v, c, bid = best
        b = state.boats[bid]
        used.add(bid)
        out: list[Intent] = []
        if boats.boat_stop(b) != c:
            out.append({"a": "move_boat", "boat": bid, "to_vertex": c})
        if here != v:
            out.append({"a": "move_settler", "settler": sid, "to_vertex": v, "mode": "replace"})
        return out

    def _corner_near(self, state: GameState, b: Boat, component: int, dest: int) -> int | None:
        """A free sea corner the boat can reach beside the coast of ``component``, nearest ``dest``."""
        dist = self._sea_distances(state, b.vertex)
        taken = boats.taken_corners(state, but=b.id)
        for _, _, c in self._shore_pairs(state, component, dest):
            if c in dist and c not in taken:
                return c
        return None

    def carry_to(self, state: GameState, sid: int, dest: int) -> None:
        """Ask for settler ``sid`` to be taken over the sea to ``dest`` (unless a job is on)."""
        if self.ferry is None or not self._job_valid(state, *self.ferry):
            self.ferry = (sid, dest)
