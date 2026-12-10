"""Fishing boats (Emerson, Dec 10, 2026): moored at a launch corner, they fish on the
numbers of the hexes around them."""
from __future__ import annotations

import unittest

from engine import codec, game, views
from engine.events import Built
from engine.rules import placement, production
from engine.settings.enums import BuildKind, Resource
from engine.sim.invariants import resource_totals, violations
from engine.state import Building, GameState
from engine.tests.test_routes import NAV, after_setup, build, coastal_settlement, give, new_state, rejects

B, RT, R = BuildKind.BOAT, BuildKind.ROUTE, BuildKind.ROAD
BOAT_COST = {Resource.LUMBER: 1, Resource.WOOL: 1, Resource.FISH: 1}


def launch(state: GameState, seat: int = 0) -> int:
    """A settlement of ``seat`` on the coast with an own route leaving it."""
    v = coastal_settlement(state, seat)
    b = state.board.board
    e = next(e for e in b.vertex_edges[v] if e in set(placement.sea_edges(state)))
    state.routes[e] = seat
    state.player(seat).pieces_left[RT] -= 1
    return v


class BoatRulesTest(unittest.TestCase):
    def test_pieces_and_off_without_navigation(self) -> None:
        self.assertEqual(new_state().player(0).pieces_left[B], 3)
        off = new_state({})
        after_setup(off)
        self.assertNotIn(B, off.player(0).pieces_left)
        self.assertNotIn("boats", placement.buildable(off, 0))
        self.assertEqual(rejects(off, 0, B, off.board.board.coastal_vertices[0]), "build.no_navigation")

    def test_only_on_a_launch_corner(self) -> None:
        state = new_state()
        after_setup(state)
        v = coastal_settlement(state)
        give(state, 0, BOAT_COST)
        self.assertEqual(placement.legal_targets(state, 0, B), [])        # no route leaves yet
        self.assertEqual(rejects(state, 0, B, v), "build.not_launch_corner")
        e = next(e for e in state.board.board.vertex_edges[v] if e in set(placement.sea_edges(state)))
        state.routes[e] = 0
        self.assertEqual(placement.legal_targets(state, 0, B), [v])
        self.assertEqual(placement.buildable(state, 0)["boats"], [v])
        # another player's route does not make it a launch corner
        state.routes[e] = 1
        self.assertEqual(placement.legal_targets(state, 0, B), [])

    def test_a_road_end_is_a_launch_corner(self) -> None:
        state = new_state()
        after_setup(state)
        b = state.board.board
        v = coastal_settlement(state)
        sea = set(placement.sea_edges(state))
        road = next(e for e in b.vertex_edges[v] if e in set(b.land_edges)
                    and any(f in sea for x in b.edge_vertices[e] if x != v for f in b.vertex_edges[x]))
        end = next(x for x in b.edge_vertices[road] if x != v)
        state.roads[road] = 0
        state.routes[next(f for f in b.vertex_edges[end] if f in sea)] = 0
        self.assertTrue(placement.launch_corner(state, 0, end))

    def test_build_and_one_per_corner(self) -> None:
        state = new_state()
        after_setup(state)
        v = launch(state)
        give(state, 0, {r: 2 * n for r, n in BOAT_COST.items()})
        build(state, 0, B, v, 1000)
        (c,) = state.constructions.values()
        self.assertIsNone(c.builder)
        self.assertEqual(c.done_ms, 1000 + state.settings.build.time_ms.boat)
        self.assertEqual(rejects(state, 0, B, v), "build.already_building")
        events = game.advance(state, c.done_ms)
        self.assertIn(Built, [type(x) for x in events])
        self.assertEqual(state.boats, {v: 0})
        self.assertEqual(state.player(0).pieces_left[B], 2)
        self.assertEqual(state.buildings[v], Building(0, BuildKind.SETTLEMENT))   # the town stays
        self.assertEqual(rejects(state, 0, B, v), "build.occupied")
        self.assertEqual(views.pieces_view(state, None, None)["boats"], [{"vertex": v, "seat": 0}])
        again = codec.load(codec.dump(state))
        self.assertEqual(again.boats, {v: 0})
        self.assertEqual(codec.state_hash(again), codec.state_hash(state))
        self.assertEqual([x for x in violations(state, resource_totals(state)) if not x.startswith(("points", "longest_road"))], [])

    def test_needs_the_age_of_the_sea(self) -> None:
        state = new_state({**NAV, "ages": {"enabled": True}})
        after_setup(state)
        v = launch(state)
        give(state, 0, BOAT_COST)
        self.assertEqual(rejects(state, 0, B, v), "age.locked")


class BoatFishTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state = new_state()
        after_setup(self.state)
        self.v = launch(self.state)
        self.state.boats[self.v] = 0
        self.state.robber_hex = None

    def roll_for(self) -> tuple[int, list[int]]:
        gb = self.state.board
        hexes = [h for h in gb.board.vertex_hexes[self.v] if gb.token[h] is not None and gb.hex_resource(h) is not None]
        self.assertTrue(hexes)
        roll = gb.token[hexes[0]]
        assert roll is not None
        return roll, [h for h in hexes if gb.token[h] == roll]

    def test_fish_on_the_number_of_a_hex_around(self) -> None:
        roll, hexes = self.roll_for()
        with_boat, _ = production.owed_by_resource(self.state, roll)
        del self.state.boats[self.v]
        without, _ = production.owed_by_resource(self.state, roll)
        fish = with_boat.get(Resource.FISH, {}).get(0, 0) - without.get(Resource.FISH, {}).get(0, 0)
        self.assertEqual(fish, len(hexes) * self.state.settings.navigation.boat_fish)

    def test_robber_blocks_the_hex(self) -> None:
        roll, hexes = self.roll_for()
        base = dict(production.owed_by_resource(self.state, roll)[0].get(Resource.FISH, {}))
        self.state.robber_hex = hexes[0]
        owed, robbed = production.owed_by_resource(self.state, roll)
        self.assertIn(Resource.FISH, robbed)
        self.assertLess(owed.get(Resource.FISH, {}).get(0, 0), base.get(0, 0))

    def test_other_numbers_give_nothing(self) -> None:
        gb = self.state.board
        around = {gb.token[h] for h in gb.board.vertex_hexes[self.v]}
        roll = next(r for r in range(2, 13) if r not in around and r != 7)
        with_boat = production.owed_by_resource(self.state, roll)[0]
        del self.state.boats[self.v]
        self.assertEqual(production.owed_by_resource(self.state, roll)[0], with_boat)


if __name__ == "__main__":
    unittest.main()
