"""A bot that plays story missions as a person would: the medium bot, but it goes for the
mission's current objective. Used to prove that every mission can be won in time."""
from __future__ import annotations

from collections import deque
from typing import Any

from engine import game
from engine.ai.driver import BotDriver
from engine.ai.levels import LEVELS, LevelBot, make_level_bot
from engine.rules import mission as rules, movement, placement, settlers
from engine.settings.enums import BuildKind, Resource
from engine.sim.bots import ROAD, SETTLEMENT, Intent, _build
from engine.sim.runner import SimResult, Simulation
from engine.state import GameState, SeatInfo
from engine.story import PLAYER_SEAT, Mission

TICK_MS = 500


class Pilot(LevelBot):
    uses_ages = False

    def __init__(self, seat: int, seed: int, level: str = "medium") -> None:
        super().__init__(seat, seed, LEVELS[level])

    def objective(self, state: GameState) -> dict[str, Any]:
        m = state.ext[rules.EXT_KEY]
        return next((o for o, done in zip(m["objectives"], m["done"]) if not done), {"kind": "points", "id": ""})

    def upcoming(self, state: GameState, kind: str) -> list[int]:
        m = state.ext[rules.EXT_KEY]
        return next((o["at"] for o, d in zip(m["objectives"], m["done"]) if not d and o["kind"] == kind), [])

    def pick_vertex(self, state: GameState, options: list[int]) -> int:
        at = [v for v in options if v in self.upcoming(state, "settle")]
        return super().pick_vertex(state, at or options)

    def _afford(self, state: GameState, kind: BuildKind, target: int) -> Intent | None:
        if target in placement.legal_targets(state, self.seat, kind):
            return _build(kind, target)
        return self._trade_for(state, kind)

    def _road_to(self, state: GameState, goals: list[int]) -> int | None:
        """The next edge to build on the shortest way from the own network to ``goals``."""
        board = state.board.board
        first = [e for e in board.land_edges
                 if placement.road_error(state, self.seat, e, placement.NETWORK) is None]
        queue = deque((v, e) for e in first for v in board.edge_vertices[e])
        seen = {v for v, _ in queue}
        while queue:
            v, e = queue.popleft()
            if v in goals:
                return e
            for n in board.vertex_neighbors[v]:
                if n not in seen and board.land_vertex(n):
                    seen.add(n)
                    queue.append((n, e))
        return None

    def _open_spots(self, state: GameState) -> list[int]:
        """Where it could settle now, were it not for the cards."""
        return [v for v in state.board.board.land_vertices
                if placement.settlement_error(state, self.seat, v, placement.NETWORK) is None]

    def network_builds(self, state: GameState) -> list[Intent]:
        o = self.objective(state)
        if any(c.seat == self.seat for c in state.constructions.values()):
            return []
        want: Intent | None = None
        if o["kind"] == "settle":
            spots = [v for v in self._open_spots(state) if v in o["at"]]
            if spots:
                want = self._afford(state, SETTLEMENT, spots[0])
            else:
                # another settlement on the way pays off when the cards are there
                extra = [v for v in placement.legal_targets(state, self.seat, SETTLEMENT)
                         if not set(state.board.board.vertex_neighbors[v]) & set(o["at"])]
                if extra:
                    return [_build(SETTLEMENT, self.pick_vertex(state, extra))]
                edge = self._road_to(state, o["at"])
                want = None if edge is None else self._afford(state, ROAD, edge)
        elif o["kind"] == "build" and o["piece"] == "road":
            roads = placement.legal_targets(state, self.seat, ROAD)
            goals = self.upcoming(state, "settle")
            edge = self._road_to(state, goals) if goals else None
            if roads:
                want = _build(ROAD, edge if edge in roads else self.pick_road(state, roads))
            else:
                want = self._trade_for(state, ROAD)
        elif o["kind"] == "build" and o["piece"] == "settlement" and (spots := self._open_spots(state)):
            want = self._afford(state, SETTLEMENT, self.pick_vertex(state, spots))
        elif o["kind"] == "settlers" and self._room(state):
            want = self._trade_toward(state, self._settler_cost(state))
        elif o["kind"] == "trade":
            p = state.player(self.seat)
            low = min(Resource, key=lambda r: p.hand[r])
            want = self._trade_toward(state, {r: p.hand[r] + 1 if r is low else 0 for r in Resource})
        else:
            return super().network_builds(state)
        return [] if want is None else [want]

    @staticmethod
    def _settler_cost(state: GameState) -> dict[Resource, int]:
        cost = state.settings.economy.costs.settler
        return {r: cost.get(r, 0) for r in Resource}

    def _room(self, state: GameState) -> bool:
        return settlers.settler_limit(state, self.seat) > len(state.player(self.seat).settler_ids)

    def network(self, state: GameState) -> list[Intent]:
        o = self.objective(state)
        if o["kind"] == "reach":
            return self._walk(state, o["at"])
        return super().network(state)

    def _walk(self, state: GameState, at: list[int]) -> list[Intent]:
        for sid in sorted(state.player(self.seat).settler_ids):
            s = state.settlers[sid]
            if s.path or s.step is not None or any(c.builder == sid for c in state.constructions.values()):
                continue
            spots = [v for v in at if movement.can_stop(state, self.seat, v)]
            return [{"a": "move_settler", "settler": sid, "to_vertex": spots[0]}]
        return []

    def decide(self, state: GameState) -> list[Intent]:
        o = self.objective(state)
        if not state.player(self.seat).setup_done and o["kind"] == "reach":
            return self._walk(state, o["at"])
        return super().decide(state)


class Paced:
    """The runner calls the bot at its level's pace."""

    def __init__(self, bot: LevelBot) -> None:
        self.bot, self.seat, self.driver = bot, bot.seat, BotDriver([bot])

    def decide(self, state: GameState) -> list[Intent]:
        if not self.driver.look(self.bot, state.now_ms):
            return []
        wishes = self.bot.decide(state)[:1]
        if wishes:
            self.driver.acted(self.bot, state.now_ms)
        return wishes


def seats_for(mission: Mission) -> list[SeatInfo]:
    people = [SeatInfo(seat=PLAYER_SEAT, user_id=1, name="p", colour="red", host=True)]
    return people + [SeatInfo(seat=i + 1, user_id=None, name=f"b{i}", colour="blue") for i in range(len(mission.bots))]


def play(mission: Mission, bot_seed: int = 1, max_ms: int = 3_600_000, check: bool = True,
         level: str = "medium", dice_seed: int | None = None) -> SimResult:
    bots = [Pilot(PLAYER_SEAT, bot_seed, level)]
    bots += [make_level_bot(lv, i + 1, bot_seed * 10 + i) for i, lv in enumerate(mission.bots)]
    sim = Simulation(mission.settings, seats_for(mission), mission.seed if dice_seed is None else dice_seed,
                     [Paced(b) for b in bots], think_ms=TICK_MS, check=check, mission=mission)
    sim._emit(game.apply(sim.state, PLAYER_SEAT, {"a": "resume"}, 0))
    return sim.run(max_ms)
