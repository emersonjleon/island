"""War for the computer players (docs/WAR_PLAN.md, WP50).

A bot that plays with ``conflict.mode`` raid or war uses this mixin. Every look it works
out again from the state (nothing is remembered but the settler walking to a city to
train), and it checks the rules before sending, so it does not waste actions on rejects.

* **Defence** (every level): enemy soldiers within :data:`THREAT_EDGES` edges of its
  buildings or settlers are threats. Its idle soldiers walk to the nearest threat (and then
  fight on their own); its settlers next to a threat go inside an own city or megacity
  where they stand, and come out again when the threat is gone. In War it puts a Wall
  around a threatened building when it can pay for one.
* **Army**: once it may attack (the Golden Age with ages), it keeps up to ``war_army``
  soldiers, but never fewer than :data:`MIN_WORKERS` settlers: a free settler walks to an
  own city and trains there when the bot can pay.
* **Attack** (``war_attack_pct``, per look, once ``war_attack_min`` soldiers are idle): the
  idle soldiers march on the strongest player it may attack. In War they besiege the
  building of that player nearest to them that may fall (settlements first); in Raid, or
  with nothing to besiege, they plunder a building when that player holds cards, else cut
  the nearest of its roads.
"""
from __future__ import annotations

from collections import deque
from typing import Any

from engine.board import walkgraph
from engine.rng import Rng
from engine.rules import conflict, movement, shelter
from engine.rules.placement import missing_resources
from engine.settings.enums import BuildKind
from engine.state import GameState, Settler

__all__ = ["WarMixin", "THREAT_EDGES", "MIN_WORKERS"]

Intent = dict[str, Any]
CITY, MEGACITY, SETTLEMENT = BuildKind.CITY, BuildKind.MEGACITY, BuildKind.SETTLEMENT

THREAT_EDGES = 2       # an enemy soldier this close to the bot's pieces is a threat
SAFE_EDGES = 3         # settlers come out of shelter once no enemy soldier is this close
MIN_WORKERS = 2        # settlers the bot never turns into soldiers
PLUNDER_CARDS = 3      # plunder rather than cut a road when the victim holds this many cards
PERCENT = 100


def _near(state: GameState, start: int, reach: int) -> dict[int, int]:
    """Land vertex -> edges away from ``start``, up to ``reach``."""
    board = state.board.board
    dist = {start: 0}
    queue = deque([start])
    while queue:
        v = queue.popleft()
        if dist[v] >= reach:
            continue
        for w in board.vertex_neighbors[v]:
            if w not in dist and board.land_vertex(w):
                dist[w] = dist[v] + 1
                queue.append(w)
    return dist


class WarMixin:
    """Defence, an army and attacks for a :class:`engine.sim.bots.Bot`."""

    seat: int
    rng: Rng
    #: Soldiers the bot keeps once it may attack.
    war_army = 3
    #: Idle soldiers needed before an attack.
    war_attack_min = 3
    #: Chance per look of attacking when the army is ready (0: never attacks).
    war_attack_pct = PERCENT
    trainee: int | None = None

    # ---------------------------------------------------------------- reading
    def _units(self, state: GameState) -> list[Settler]:
        return [state.settlers[sid] for sid in sorted(state.player(self.seat).settler_ids) if sid in state.settlers]

    def _busy(self, state: GameState, s: Settler) -> bool:
        return (str(s.id) in state.ext.get(conflict.EXT_KEY, {}).get("training", {})
                or any(c.builder == s.id for c in state.constructions.values()))

    def _idle_soldiers(self, state: GameState) -> list[Settler]:
        targets = state.ext.get(conflict.EXT_KEY, {}).get("targets", {})
        return [s for s in self._units(state) if s.soldier and str(s.id) not in targets and not self._busy(state, s)
                and movement.settler_at_rest(state, s.id) is not None]

    def _enemies(self, state: GameState) -> list[Settler]:
        return [s for _, s in sorted(state.settlers.items()) if s.soldier and s.seat != self.seat
                and s.boat is None and not s.sheltered
                and (conflict.attackable(state, s.seat, self.seat) or conflict.attackable(state, self.seat, s.seat))]

    def _threats(self, state: GameState, reach: int = THREAT_EDGES) -> dict[int, int]:
        """Enemy soldier id -> the vertex of the bot's piece it threatens (nearest first)."""
        mine = {v for v, b in state.buildings.items() if b.seat == self.seat}
        mine |= {s.vertex for s in self._units(state) if s.boat is None}
        out: dict[int, int] = {}
        for e in self._enemies(state):
            near = _near(state, e.vertex, reach)
            hit = sorted((d, v) for v, d in near.items() if v in mine)
            if hit:
                out[e.id] = hit[0][1]
        return out

    # ----------------------------------------------------------------- orders
    def war_moves(self, state: GameState) -> tuple[list[Intent], set[int]]:
        """This look's war orders, and the settlers they use (kept from other jobs)."""
        if not conflict.active(state) or state.phase != "running" or state.player(self.seat).resigned:
            return [], set()
        out: list[Intent] = []
        used: set[int] = set()
        threats = self._threats(state)
        out += self._defend(state, threats, used)
        out += self._shelter(state, used)
        if not threats:
            out += self._attack(state, used)
        return out, used

    def _defend(self, state: GameState, threats: dict[int, int], used: set[int]) -> list[Intent]:
        out: list[Intent] = []
        if not threats:
            return out
        far = len(state.board.board.land_vertices)
        for s in self._idle_soldiers(state):
            near = _near(state, s.vertex, far)
            enemy = min(threats, key=lambda e: (near.get(state.settlers[e].vertex, far), e))
            to = state.settlers[enemy].vertex
            if to == s.vertex or not movement.can_stop(state, self.seat, to):
                continue
            used.add(s.id)
            out.append({"a": "move_settler", "settler": s.id, "to_vertex": to})
        if conflict.at_war(state) and conflict.can_attack(state, self.seat):
            wall = self._wall(state, set(threats.values()))
            if wall is not None:
                out.append(wall)
        return out

    def _wall(self, state: GameState, spots: set[int]) -> Intent | None:
        cost = {r: n for r, n in state.settings.economy.costs.wall.items() if n}
        if missing_resources(state.player(self.seat).hand, cost):
            return None
        for v in sorted(spots):
            b = state.buildings.get(v)
            if b is not None and b.seat == self.seat and not conflict.has_wall(state, v):
                return {"a": "build_wall", "vertex": v}
        return None

    def _shelter(self, state: GameState, used: set[int]) -> list[Intent]:
        """Settlers next to an enemy soldier go inside; once safe they come out."""
        enemies = self._enemies(state)
        danger = {v for e in enemies for v in _near(state, e.vertex, state.settings.conflict.reach + 1)}
        safe_from = {v for e in enemies for v in _near(state, e.vertex, SAFE_EDGES)}
        out: list[Intent] = []
        for s in self._units(state):
            if s.soldier or s.boat is not None or self._busy(state, s):
                continue
            if s.sheltered:
                if s.vertex not in safe_from:
                    used.add(s.id)
                    out.append({"a": "shelter_settler", "settler": s.id, "inside": False})
                else:
                    used.add(s.id)
                continue
            if s.vertex not in danger or movement.settler_at_rest(state, s.id) is None:
                continue
            b = state.buildings.get(s.vertex)
            if b is None or b.seat != self.seat:
                continue
            if len(shelter.sheltered_at(state, s.vertex)) < shelter.capacity(state, s.vertex):
                used.add(s.id)
                out.append({"a": "shelter_settler", "settler": s.id, "inside": True})
        return out

    # ------------------------------------------------------------------- army
    def army_step(self, state: GameState, skip: set[int]) -> tuple[Intent | None, set[int]]:
        """Train a soldier (or walk a settler to a city for it): the intent and the settler."""
        if not conflict.active(state) or not conflict.can_attack(state, self.seat):
            self.trainee = None
            return None, set()
        units = self._units(state)
        training = state.ext.get(conflict.EXT_KEY, {}).get("training", {})
        army = sum(1 for s in units if s.soldier) + sum(
            1 for sid, t in training.items() if t["soldier"] and int(sid) in state.settlers
            and state.settlers[int(sid)].seat == self.seat)
        workers = [s for s in units if not s.soldier and str(s.id) not in training]
        if army >= min(self.war_army, state.settings.conflict.army_max) or len(workers) <= MIN_WORKERS:
            self.trainee = None
            return None, set()
        cost = {r: n for r, n in state.settings.economy.costs.soldier.items() if n}
        if missing_resources(state.player(self.seat).hand, cost):
            return None, set()
        cities = sorted(v for v, b in state.buildings.items() if b.seat == self.seat and b.kind in (CITY, MEGACITY))
        if not cities:
            return None, set()
        free = [s for s in workers if s.id not in skip and s.boat is None and not self._busy(state, s)]
        if self.trainee is not None and all(s.id != self.trainee for s in free):
            self.trainee = None
        for s in free:
            if movement.settler_at_rest(state, s.id) in cities or (s.sheltered and s.vertex in cities):
                return {"a": "train_soldier", "settler": s.id, "soldier": True}, {s.id}
        pick = next((s for s in free if s.id == self.trainee), None)
        if pick is None:
            best: tuple[int, int, int] | None = None
            for s in free:
                if movement.settler_at_rest(state, s.id) is None:
                    continue
                for v in cities:
                    path = walkgraph.shortest_path(state, self.seat, s.vertex, v)
                    if path is None:
                        continue
                    cost_ms = walkgraph.path_cost(state, self.seat, s.vertex, path)
                    if best is None or (cost_ms, s.id, v) < best:
                        best = (cost_ms, s.id, v)
            if best is None:
                return None, set()
            self.trainee = best[1]
            return {"a": "move_settler", "settler": best[1], "to_vertex": best[2]}, {best[1]}
        return None, {pick.id}

    # ----------------------------------------------------------------- attack
    def _victim(self, state: GameState) -> int | None:
        others = [p for p in state.players if p.seat != self.seat and conflict.attackable(state, self.seat, p.seat)]
        if not others:
            return None
        return max(others, key=lambda p: (p.points, -p.seat)).seat

    def _attack(self, state: GameState, used: set[int]) -> list[Intent]:
        if not conflict.can_attack(state, self.seat) or self.war_attack_pct <= 0:
            return []
        idle = [s for s in self._idle_soldiers(state) if s.id not in used]
        if len(idle) < self.war_attack_min:
            return []
        if self.war_attack_pct < PERCENT and self.rng.randbelow(PERCENT) >= self.war_attack_pct:
            return []
        victim = self._victim(state)
        if victim is None:
            return []
        order = self._target(state, victim, idle[0].vertex)
        if order is None:
            return []
        kind, target = order
        used |= {s.id for s in idle}
        return [{"a": "soldier_target", "soldiers": [s.id for s in idle], "kind": kind, "target": target}]

    def _target(self, state: GameState, victim: int, start: int) -> tuple[str, int] | None:
        """The nearest worthwhile piece of ``victim`` from ``start``: (kind, target)."""
        board = state.board.board
        reach = _near(state, start, len(board.land_vertices))
        now = state.now_ms
        buildings = sorted(v for v, b in state.buildings.items() if b.seat == victim and v in reach)
        if conflict.at_war(state):
            sieges = [v for v in buildings if not conflict.protected(state, v) and conflict.in_truce(state, v, now) is None]
            if sieges:
                rank = {SETTLEMENT: 0, CITY: 1, MEGACITY: 2}
                return "siege", min(sieges, key=lambda v: (rank[state.buildings[v].kind], reach[v], v))
        if buildings and state.player(victim).hand_count >= PLUNDER_CARDS:
            return "plunder", min(buildings, key=lambda v: (reach[v], v))
        roads = [e for e, seat in sorted(state.roads.items()) if seat == victim
                 and any(w in reach for w in board.edge_vertices[e])]
        if roads:
            return "road", min(roads, key=lambda e: (min(reach.get(w, 99) for w in board.edge_vertices[e]), e))
        return None
