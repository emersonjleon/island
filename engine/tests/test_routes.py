"""Sea routes and island dominion (islands design, WP41)."""
from __future__ import annotations

import unittest
from collections import deque
from typing import Any

from engine import codec, game, views
from engine.board.generator import generate_board
from engine.board.topology import land_islands
from engine.errors import RuleError
from engine.events import Buildable, Built, IslandDominion, LongestSeaRoute, Points
from engine.rng import Rng
from engine.rules import dominion, longest_road, placement, sea_route
from engine.settings import load_preset
from engine.settings.enums import BuildKind, Resource
from engine.settings.loading import parse_settings
from engine.sim.invariants import resource_totals, violations
from engine.state import Building, GameState
from engine.tests.fixtures import make_seats, standard_board

S, R, C, RT = BuildKind.SETTLEMENT, BuildKind.ROAD, BuildKind.CITY, BuildKind.ROUTE
NAV = {"navigation": {"enabled": True}}


def new_state(overrides: dict[str, Any] | None = None, n: int = 2) -> GameState:
    settings = parse_settings(overrides if overrides is not None else NAV, implemented_stage=3)
    state, _ = game.new_game(settings, make_seats(n), seed=1, board=standard_board())
    return state


def after_setup(state: GameState) -> None:
    """Every player done with setup, without building anything."""
    for p in state.players:
        for r in Resource:
            state.bank[r] += p.hand[r]
            p.hand[r] = 0
        p.setup_done = True
        p.setup_remaining = {S: 0, R: 0}


def give(state: GameState, seat: int, res: dict[Resource, int]) -> None:
    for r, n in res.items():
        state.player(seat).hand[r] += n
        state.bank[r] -= n


def coastal_settlement(state: GameState, seat: int = 0) -> int:
    """Put a settlement of ``seat`` on a coast vertex that touches an open-sea edge."""
    b = state.board.board
    sea = set(placement.sea_edges(state)) - set(b.land_edges)
    v = next(v for v in b.coastal_vertices if any(e in sea for e in b.vertex_edges[v]))
    state.buildings[v] = Building(seat, S)
    state.player(seat).pieces_left[S] -= 1
    return v


def build(state: GameState, seat: int, kind: BuildKind, target: int, now: int) -> list:
    game.advance(state, now)
    where = "edge" if kind in (R, RT) else "vertex"
    return game.apply(state, seat, {"a": "build", "kind": kind.value, where: target}, now)


def rejects(state: GameState, seat: int, kind: BuildKind, target: int) -> str:
    try:
        build(state, seat, kind, target, state.now_ms)
    except RuleError as e:
        return e.code
    raise AssertionError("build accepted")


def sea_path(state: GameState, start: int, goal: Any) -> list[int]:
    """Shortest chain of open-sea edges from ``start`` to a vertex ``goal`` accepts."""
    b = state.board.board
    sea = set(placement.sea_edges(state))
    prev: dict[int, tuple[int, int] | None] = {start: None}
    queue = deque([start])
    while queue:
        x = queue.popleft()
        if x != start and goal(x):
            path = []
            while prev[x] is not None:
                x, e = prev[x]
                path.append(e)
            return path[::-1]
        for e, y in zip(b.vertex_edges[x], b.vertex_neighbors[x]):
            if e in sea and y not in prev:
                prev[y] = (x, e)
                queue.append(y)
    return []


def path_end(state: GameState, start: int, path: list[int]) -> int:
    at = start
    for e in path:
        at = next(x for x in state.board.board.edge_vertices[e] if x != at)
    return at


class RouteRulesTest(unittest.TestCase):
    def test_off_by_default(self) -> None:
        state = new_state({})
        after_setup(state)
        coastal_settlement(state)
        give(state, 0, {Resource.LUMBER: 1, Resource.WOOL: 1})
        self.assertNotIn(RT, state.player(0).pieces_left)
        self.assertEqual(placement.legal_targets(state, 0, RT), [])
        self.assertNotIn("routes", placement.buildable(state, 0))
        self.assertNotIn("routes", views.pieces_view(state, None, None))
        self.assertEqual(rejects(state, 0, RT, placement.sea_edges(state)[0]), "build.no_navigation")

    def test_settings_offered_now(self) -> None:
        self.assertTrue(parse_settings(NAV).navigation.enabled)

    def test_build_a_route_from_a_coast_settlement(self) -> None:
        state = new_state()
        after_setup(state)
        v = coastal_settlement(state)
        b = state.board.board
        targets = placement.legal_targets(state, 0, RT)
        self.assertEqual(targets, [])                      # cannot afford yet
        give(state, 0, {Resource.LUMBER: 1, Resource.WOOL: 1})
        targets = placement.legal_targets(state, 0, RT)
        self.assertEqual(targets, sorted(e for e in b.vertex_edges[v] if e in set(placement.sea_edges(state))))
        self.assertEqual(placement.buildable(state, 0)["routes"], targets)
        e = targets[0]
        build(state, 0, RT, e, 1000)
        self.assertEqual(state.player(0).pieces_left[RT], 29)
        (c,) = state.constructions.values()
        self.assertIsNone(c.builder)
        self.assertEqual(c.done_ms, 1000 + state.settings.build.time_ms.route)
        events = game.advance(state, c.done_ms)
        self.assertIn(Built, [type(x) for x in events])
        self.assertEqual(state.routes, {e: 0})
        self.assertEqual(state.player(0).hand[Resource.LUMBER], 0)
        # the edge now holds a route: no road there, no second route
        give(state, 0, {Resource.LUMBER: 2, Resource.WOOL: 1, Resource.BRICK: 1})
        self.assertEqual(rejects(state, 0, RT, e), "build.occupied")
        if e in b.land_edges:
            self.assertEqual(rejects(state, 0, R, e), "build.occupied")
        self.assertEqual([v for v in violations(state, resource_totals(state)) if not v.startswith("points")], [])

    def test_where_routes_go(self) -> None:
        state = new_state()
        after_setup(state)
        v = coastal_settlement(state)
        give(state, 0, {Resource.LUMBER: 5, Resource.WOOL: 5})
        b = state.board.board
        sea = set(placement.sea_edges(state))
        inland = next(e for e in b.land_edges if e not in sea)
        self.assertEqual(rejects(state, 0, RT, inland), "build.not_sea")
        far = next(e for e in sorted(sea) if not set(b.edge_vertices[e]) & {v, *b.vertex_neighbors[v]})
        self.assertEqual(rejects(state, 0, RT, far), "build.not_connected")
        # a route continues from a route, and a road from a route's end on land
        first = next(e for e in b.vertex_edges[v] if e in sea)
        state.routes[first] = 0
        end = next(x for x in b.edge_vertices[first] if x != v)
        nxt = [e for e in b.vertex_edges[end] if e != first]
        for e in nxt:
            if e in sea:
                self.assertIsNone(placement.route_error(state, 0, e))
            else:
                self.assertIsNone(placement.road_error(state, 0, e, placement.NETWORK))
        # an opponent's building at the end cuts the network
        state.buildings[end] = Building(1, S)
        for e in nxt:
            if e in sea:
                self.assertEqual(placement.route_error(state, 0, e).code, "build.not_connected")

    def test_settlement_at_the_end_of_a_route(self) -> None:
        state = new_state()
        after_setup(state)
        b = state.board.board
        v = coastal_settlement(state)
        sea = set(placement.sea_edges(state))
        # routes out at sea lead to a coast vertex out of the distance rule
        near = {v, *b.vertex_neighbors[v]}
        path = sea_path(state, v, lambda x: b.land_vertex(x) and x not in near
                        and not set(b.vertex_neighbors[x]) & near)
        self.assertTrue(path and all(e in sea for e in path))
        at = path_end(state, v, path)
        self.assertEqual(placement.settlement_error(state, 0, at, placement.NETWORK).code, "build.not_connected")
        for e in path:
            state.routes[e] = 0
        self.assertIsNone(placement.settlement_error(state, 0, at, placement.NETWORK))

    def test_no_routes_along_the_beach(self) -> None:
        state = new_state()
        after_setup(state)
        b = state.board.board
        v = coastal_settlement(state)
        give(state, 0, {Resource.LUMBER: 5, Resource.WOOL: 5})
        beach = [e for e in b.vertex_edges[v] if e not in set(placement.sea_edges(state))
                 and not all(b.is_land(h) for h in b.edge_hexes[e])]
        self.assertTrue(beach)
        for e in beach:
            self.assertEqual(rejects(state, 0, RT, e), "build.not_sea")
        for e in placement.legal_targets(state, 0, RT):
            self.assertFalse(any(b.is_land(h) for h in b.edge_hexes[e]))

    def test_a_road_end_on_the_coast_starts_a_route(self) -> None:
        state = new_state()
        after_setup(state)
        b = state.board.board
        v = coastal_settlement(state)
        sea = set(placement.sea_edges(state))
        # a road of seat 0 along the beach, away from the settlement, to another coast corner
        road = next(e for e in b.vertex_edges[v] if e in set(b.land_edges)
                    and any(f in sea for x in b.edge_vertices[e] if x != v for f in b.vertex_edges[x]))
        state.roads[road] = 0
        end = next(x for x in b.edge_vertices[road] if x != v)
        give(state, 0, {Resource.LUMBER: 1, Resource.WOOL: 1})
        targets = set(placement.legal_targets(state, 0, RT))
        self.assertTrue({e for e in b.vertex_edges[end] if e in sea} <= targets)

    def test_two_segments_per_purchase(self) -> None:
        state = new_state()
        after_setup(state)
        b = state.board.board
        v = coastal_settlement(state)
        give(state, 0, {Resource.LUMBER: 1, Resource.WOOL: 1})
        first = placement.legal_targets(state, 0, RT)[0]
        build(state, 0, RT, first, 1000)
        self.assertEqual(placement.free_routes(state, 0), 1)
        self.assertEqual(sum(state.player(0).hand.values()), 0)
        self.assertEqual(placement.build_cost(state, 0, RT), {r: 0 for r in Resource})
        self.assertEqual(placement.buildable(state, 0)["free_routes"], 1)
        game.advance(state, 1000 + state.settings.build.time_ms.route)
        # the second segment is free and continues the first
        nxt = placement.legal_targets(state, 0, RT)
        self.assertTrue(nxt)
        end = next(x for x in b.edge_vertices[first] if x != v)
        self.assertTrue(all(set(b.edge_vertices[e]) & {v, end} for e in nxt))
        build(state, 0, RT, nxt[0], state.now_ms)
        self.assertEqual(placement.free_routes(state, 0), 0)
        self.assertEqual(state.player(0).pieces_left[RT], 28)
        self.assertEqual(placement.legal_targets(state, 0, RT), [])      # the third one is paid again
        self.assertEqual(views.project_state(state, 0)["buildable"]["free_routes"], 0)
        again = codec.load(codec.dump(state))
        self.assertEqual(codec.state_hash(again), codec.state_hash(state))

    def test_cancelling_takes_the_free_segment_back(self) -> None:
        from engine.rules.construction import cancel_construction
        state = new_state({"navigation": {"enabled": True, "segments_per_purchase": 3}})
        after_setup(state)
        coastal_settlement(state)
        give(state, 0, {Resource.LUMBER: 1, Resource.WOOL: 1})
        build(state, 0, RT, placement.legal_targets(state, 0, RT)[0], 1000)
        self.assertEqual(placement.free_routes(state, 0), 2)
        (paid,) = state.constructions.values()
        cancel_construction(state, paid, "cancelled", 1001)
        self.assertEqual(placement.free_routes(state, 0), 0)
        # a free segment cancelled comes back
        state.ext["navigation"]["free_routes"]["0"] = 1
        build(state, 0, RT, placement.legal_targets(state, 0, RT)[0], 1002)
        self.assertEqual(placement.free_routes(state, 0), 0)
        (free,) = state.constructions.values()
        cancel_construction(state, free, "cancelled", 1003)
        self.assertEqual(placement.free_routes(state, 0), 1)

    def test_no_free_segment_without_pieces(self) -> None:
        state = new_state()
        after_setup(state)
        coastal_settlement(state)
        state.player(0).pieces_left[RT] = 1
        give(state, 0, {Resource.LUMBER: 1, Resource.WOOL: 1})
        build(state, 0, RT, placement.legal_targets(state, 0, RT)[0], 1000)
        self.assertEqual(placement.free_routes(state, 0), 0)

    def test_thirty_pieces(self) -> None:
        self.assertEqual(new_state().player(0).pieces_left[RT], 30)
        self.assertEqual(parse_settings(NAV).navigation.segments_per_purchase, 2)

    def test_needs_the_age_of_the_sea(self) -> None:
        state = new_state({**NAV, "ages": {"enabled": True}})
        after_setup(state)
        coastal_settlement(state)
        give(state, 0, {Resource.LUMBER: 1, Resource.WOOL: 1})
        self.assertEqual(rejects(state, 0, RT, placement.sea_edges(state)[0]), "age.locked")

    def _mixed_trail(self, state: GameState) -> tuple[int, int, int]:
        """A settlement of seat 0 on the coast, a sea route from it and a road beside it."""
        b = state.board.board
        v = coastal_settlement(state)
        sea = set(placement.sea_edges(state))
        e1 = next(e for e in b.vertex_edges[v] if e in sea)
        e2 = next(e for e in b.vertex_edges[v] if e != e1 and b.land_edge(e))
        state.routes[e1] = 0
        state.roads[e2] = 0
        return v, e1, e2

    def test_royal_road_is_land_only(self) -> None:
        state = new_state()
        self._mixed_trail(state)
        self.assertEqual(longest_road.road_length(state, 0), 1)
        self.assertEqual(sea_route.sea_route_length(state, 0), 2)
        self.assertEqual(sea_route.sea_route_length(state, 1), 0)

    def test_sea_route_needs_the_sea(self) -> None:
        state = new_state()
        _, e1, _ = self._mixed_trail(state)
        del state.routes[e1]
        self.assertEqual(sea_route.sea_route_length(state, 0), 0)

    def test_old_setting_is_dropped(self) -> None:
        s = parse_settings({"navigation": {"enabled": True, "routes_count_for_longest_road": True}})
        self.assertTrue(s.navigation.enabled)
        self.assertEqual(s.victory.longest_sea_route.points, 1)

    def test_longest_sea_route_award(self) -> None:
        state = new_state({**NAV, "victory": {"longest_sea_route": {"min": 2}}})
        after_setup(state)
        v, e1, e2 = self._mixed_trail(state)
        del state.routes[e1]
        before = state.player(0).points
        give(state, 0, {Resource.LUMBER: 1, Resource.WOOL: 1})
        events = build(state, 0, RT, e1, 10) + game.advance(state, 10 + 600000)
        self.assertIn(e1, state.routes)
        self.assertEqual(sea_route.holder(state), 0)
        self.assertEqual(state.player(0).points, before + 1)
        self.assertTrue(any(isinstance(x, LongestSeaRoute) and x.seat == 0 for x in events))
        self.assertEqual(views.project_state(state, None)["longest_sea_route"]["holder"], 0)

    def test_codec_and_views(self) -> None:
        state = new_state()
        v = coastal_settlement(state)
        e = next(e for e in state.board.board.vertex_edges[v] if e in set(placement.sea_edges(state)))
        state.routes[e] = 0
        again = codec.load(codec.dump(state))
        self.assertEqual(again.routes, {e: 0})
        self.assertEqual(codec.state_hash(again), codec.state_hash(state))
        self.assertEqual(views.pieces_view(state, None, None)["routes"], [{"edge": e, "seat": 0}])
        old = codec.dump(new_state({}))
        del old["routes"]
        self.assertEqual(codec.load(old).routes, {})

    def test_buildable_event_carries_routes(self) -> None:
        state = new_state()
        after_setup(state)
        coastal_settlement(state)
        give(state, 0, {Resource.LUMBER: 1, Resource.WOOL: 1})
        events = placement.update_buildable(state, 10)
        ev = next(x for x in events if isinstance(x, Buildable) and x.seat == 0)
        self.assertTrue(ev.routes)
        self.assertEqual(ev.free_routes, 0)


# ------------------------------------------------------------------ dominion
def mother_state(n: int = 2, **islands: Any) -> GameState:
    settings = load_preset("classic", {"board": {"land_hexes": 35, "islands": {"layout": "mother", **islands}},
                                       **NAV}, implemented_stage=3)
    state, _ = game.new_game(settings, make_seats(n), seed=3)
    return state


def islet_vertices(state: GameState, island: int) -> list[int]:
    b = state.board.board
    hexes = set(land_islands(b)[island])
    return sorted(v for v in b.land_vertices if any(h in hexes for h in b.vertex_hexes[v]))


class DominionTest(unittest.TestCase):
    def step(self, state: GameState) -> list:
        return dominion.update_dominion(state, state.now_ms)

    def test_biggest_building_holds_the_island(self) -> None:
        state = mother_state()
        a, c = islet_vertices(state, 1)[0], islet_vertices(state, 1)[-1]
        points = [p.points for p in state.players]
        state.buildings[a] = Building(0, S)
        events = self.step(state)
        dom = [e for e in events if isinstance(e, IslandDominion)]
        self.assertEqual([(e.island, e.seat, e.previous) for e in dom], [(1, 0, None)])
        self.assertIn(Points, [type(e) for e in events])
        self.assertEqual(state.players[0].points, points[0] + 1)
        self.assertEqual(dominion.holders(state), {1: 0})
        # a settlement of another player ties: the holder keeps it
        state.buildings[c] = Building(1, S)
        self.assertFalse([e for e in self.step(state) if isinstance(e, IslandDominion)])
        # a city takes it, a megacity takes it back
        state.buildings[c] = Building(1, C)
        self.step(state)
        self.assertEqual(dominion.holders(state), {1: 1})
        self.assertEqual((state.players[0].points, state.players[1].points), (points[0], points[1] + 1))
        state.buildings[a] = Building(0, BuildKind.MEGACITY)
        self.step(state)
        self.assertEqual(dominion.holders(state), {1: 0})
        self.assertEqual(views.project_state(state, None)["dominion"], {"holders": {"1": 0}})

    def test_starting_island_gives_nothing(self) -> None:
        state = mother_state()
        state.buildings[islet_vertices(state, 0)[0]] = Building(0, C)
        self.assertFalse([e for e in self.step(state) if isinstance(e, IslandDominion)])
        self.assertEqual(dominion.holders(state), {})

    def test_off(self) -> None:
        state = mother_state(dominion_points=0)
        state.buildings[islet_vertices(state, 1)[0]] = Building(0, S)
        self.step(state)
        self.assertEqual(dominion.holders(state), {})
        self.assertEqual(views.project_state(state, None)["dominion"], {})

    def test_a_route_reaches_an_islet(self) -> None:
        state = mother_state()
        after_setup(state)
        b = state.board.board
        home = set(land_islands(b)[0])
        target = set(islet_vertices(state, 1))
        start = next(v for v in b.coastal_vertices if any(h in home for h in b.vertex_hexes[v])
                     and not any(x in state.buildings for x in (v, *b.vertex_neighbors[v])))
        state.buildings[start] = Building(0, S)
        # shortest chain of sea edges from the home settlement to the islet
        sea = set(placement.sea_edges(state))
        prev: dict[int, tuple[int, int] | None] = {start: None}
        queue = deque([start])
        end = None
        while queue:
            x = queue.popleft()
            if x in target and x != start:
                end = x
                break
            for e, y in zip(b.vertex_edges[x], b.vertex_neighbors[x]):
                if e in sea and y not in prev:
                    prev[y] = (x, e)
                    queue.append(y)
        assert end is not None
        self.assertEqual(placement.settlement_error(state, 0, end, placement.NETWORK).code, "build.not_connected")
        x = end
        while prev[x] is not None:
            x, e = prev[x]
            state.routes[e] = 0
        self.assertIsNone(placement.settlement_error(state, 0, end, placement.NETWORK))

    def test_setup_settlements_stay_on_the_starting_island(self) -> None:
        state = mother_state()
        spots = set(placement.legal_targets(state, 0, S))
        self.assertTrue(spots)
        self.assertTrue(spots <= set(islet_vertices(state, 0)))
        islet = islet_vertices(state, 1)[0]
        self.assertEqual(placement.settlement_error(state, 0, islet, placement.SETUP).code,
                         "build.not_start_island")

    def test_bots_finish_a_mother_island_game(self) -> None:
        from engine.sim.bots import make_bot
        from engine.sim.runner import Simulation
        settings = mother_state().settings
        sim = Simulation(settings, make_seats(3), 5, [make_bot("greedy", i, 5000 + i) for i in range(3)])
        while not sim.state.finished and sim.state.now_ms < 3600 * 1000:
            sim.step()
        self.assertTrue(sim.state.finished)


if __name__ == "__main__":
    unittest.main()
