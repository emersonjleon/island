"""Fishing boats (Emerson, Dec 10 and Dec 14, 2026): launched out at sea at the end of an
own sea route, they sail from sea corner to sea corner (one stopped per corner), fish on
the numbers of the fishing grounds around them and carry settlers between islands."""
from __future__ import annotations

import unittest

from engine import codec, game, views
from engine.board.topology import land_islands
from engine.errors import RuleError
from engine.events import BoatArrived, BoatLaunched, BoatPath, BoatStep, Built, SettlerAshore, SettlerBoarded
from engine.rules import boats, movement, placement, production
from engine.settings import load_preset
from engine.settings.enums import BuildKind, Resource
from engine.sim.invariants import resource_totals, violations
from engine.state import Boat, GameState
from engine.tests.fixtures import make_seats
from engine.tests.test_routes import NAV, after_setup, build, coastal_settlement, give, new_state, rejects, sea_path

B, RT = BuildKind.BOAT, BuildKind.ROUTE
BOAT_COST = {Resource.LUMBER: 1, Resource.WOOL: 1, Resource.FISH: 1}


def launch(state: GameState, seat: int = 0, v: int | None = None) -> int:
    """A coast settlement of ``seat`` (``v``, or a new one) with own routes out to a sea
    corner; that corner."""
    if v is None:
        v = coastal_settlement(state, seat)
    b = state.board.board
    path = sea_path(state, v, lambda x: boats.sea_corner(b, x))
    for e in path:
        state.routes[e] = seat
        state.player(seat).pieces_left[RT] -= 1
    end = v
    for e in path:
        end = next(x for x in b.edge_vertices[e] if x != end)
    return end


def put_boat(state: GameState, seat: int, vertex: int) -> Boat:
    bid = state.next_id("boat")
    state.boats[bid] = Boat(id=bid, seat=seat, vertex=vertex)
    state.player(seat).pieces_left[B] -= 1
    return state.boats[bid]


def sail(state: GameState, seat: int, boat: int, to: int) -> list:
    return game.apply(state, seat, {"a": "move_boat", "boat": boat, "to_vertex": to}, state.now_ms)


def error(fn, *args, **kwargs) -> str:  # type: ignore[no-untyped-def]
    try:
        fn(*args, **kwargs)
    except RuleError as e:
        return e.code
    raise AssertionError("accepted")


def clean(state: GameState) -> list[str]:
    return [x for x in violations(state, resource_totals(state)) if not x.startswith(("points", "longest_road"))]


class BoatBuildTest(unittest.TestCase):
    def test_pieces_and_off_without_navigation(self) -> None:
        self.assertEqual(new_state().player(0).pieces_left[B], 3)
        off = new_state({})
        after_setup(off)
        self.assertNotIn(B, off.player(0).pieces_left)
        self.assertNotIn("boats", placement.buildable(off, 0))

    def test_launched_at_sea_at_the_end_of_a_route(self) -> None:
        state = new_state()
        after_setup(state)
        v = coastal_settlement(state)
        give(state, 0, {r: 2 * n for r, n in BOAT_COST.items()})
        self.assertEqual(placement.legal_targets(state, 0, B), [])        # no route yet
        self.assertEqual(rejects(state, 0, B, v), "build.not_sea")         # never on the coast
        corner = launch(state, 0, v)
        self.assertIn(corner, placement.legal_targets(state, 0, B))
        far = next(x for x in range(len(state.board.board.vertices))
                   if boats.sea_corner(state.board.board, x) and x not in placement.boat_corners(state, 0))
        self.assertEqual(rejects(state, 0, B, far), "build.boat_needs_route")
        build(state, 0, B, corner, 1000)
        (c,) = state.constructions.values()
        self.assertIsNone(c.builder)
        events = game.advance(state, c.done_ms)
        kinds = [type(x) for x in events]
        launched = events[kinds.index(BoatLaunched)]
        self.assertLess(kinds.index(Built), kinds.index(BoatLaunched))
        (boat,) = state.boats.values()
        self.assertEqual((boat.seat, boat.vertex), (0, corner))
        self.assertEqual((launched.boat, launched.vertex), (boat.id, corner))
        self.assertEqual(state.player(0).pieces_left[B], 2)
        self.assertEqual(rejects(state, 0, B, corner), "build.occupied")
        self.assertEqual(views.pieces_view(state, None, None)["boats"],
                         [{"id": boat.id, "seat": 0, "vertex": corner, "path": [], "step": None}])
        again = codec.load(codec.dump(state))
        self.assertEqual(again.boats, state.boats)
        self.assertEqual(codec.state_hash(again), codec.state_hash(state))
        self.assertEqual(clean(state), [])

    def test_needs_the_age_of_the_sea(self) -> None:
        state = new_state({**NAV, "ages": {"enabled": True}})
        after_setup(state)
        corner = launch(state)
        give(state, 0, BOAT_COST)
        self.assertEqual(rejects(state, 0, B, corner), "age.locked")

    def test_games_saved_before_boats_sailed(self) -> None:
        state = new_state()
        after_setup(state)
        d = codec.dump(state)
        d["boats"] = [{"vertex": 3, "seat": 0}, {"vertex": 7, "seat": 1}]
        old = codec.load(d)
        self.assertEqual({b.id: (b.seat, b.vertex) for b in old.boats.values()}, {1: (0, 3), 2: (1, 7)})
        self.assertEqual(old.next_id("boat"), 3)


class SailTest(unittest.TestCase):
    def setUp(self) -> None:
        self.state = new_state()
        after_setup(self.state)
        self.b = self.state.board.board
        self.sea = [v for v in range(len(self.b.vertices)) if boats.sea_corner(self.b, v)]

    def far_corner(self, start: int, steps: int) -> tuple[int, list[int]]:
        for v in self.sea:
            path = boats.sail_path(self.b, start, v)
            if path is not None and len(path) == steps:
                return v, path
        raise AssertionError("no corner that far")

    def test_sail_corner_to_corner(self) -> None:
        boat = put_boat(self.state, 0, self.sea[0])
        to, path = self.far_corner(boat.vertex, 4)
        self.state.now_ms = 1000
        events = sail(self.state, 0, boat.id, to)
        self.assertEqual([type(x) for x in events][:2], [BoatStep, BoatPath])
        self.assertEqual(boat.path, path[1:])
        ms = self.state.settings.navigation.boat_ms_per_edge
        events = game.advance(self.state, 1000 + 4 * ms)
        self.assertEqual([x.vertex for x in events if isinstance(x, BoatArrived)], path)
        self.assertEqual(boat.vertex, to)
        self.assertTrue(boats.boat_at_rest(boat))
        self.assertTrue(all(boats.sea_corner(self.b, v) for v in path))
        self.assertEqual(clean(self.state), [])

    def test_only_sea_corners_and_own_boats(self) -> None:
        boat = put_boat(self.state, 0, self.sea[0])
        coast = self.b.coastal_vertices[0]
        self.assertEqual(error(sail, self.state, 0, boat.id, coast), "boat.not_sea")
        self.assertEqual(error(sail, self.state, 1, boat.id, self.sea[5]), "boat.not_yours")
        self.assertEqual(error(sail, self.state, 0, 99, self.sea[5]), "boat.unknown")
        self.assertEqual(error(sail, self.state, 0, boat.id, boat.vertex), "boat.already_there")

    def test_one_boat_stopped_per_corner(self) -> None:
        a = put_boat(self.state, 0, self.sea[0])
        to, path = self.far_corner(a.vertex, 4)
        mid = path[1]
        other = put_boat(self.state, 1, mid)
        # may sail over the other boat, never stop on it
        self.assertEqual(error(sail, self.state, 1, other.id, a.vertex), "boat.corner_taken")
        sail(self.state, 0, a.id, to)
        self.assertIn(mid, a.path)
        # a corner another boat is heading to is taken too
        third = put_boat(self.state, 1, next(v for v in self.sea if v not in (a.vertex, mid, to) and v not in path))
        self.assertEqual(error(sail, self.state, 1, third.id, to), "boat.corner_taken")
        # next to another boat is fine
        nb = next(n for n in self.b.vertex_neighbors[to] if boats.sea_corner(self.b, n) and n not in path)
        sail(self.state, 1, third.id, nb)
        game.advance(self.state, self.state.now_ms + 60000)
        self.assertEqual((a.vertex, other.vertex, third.vertex), (to, mid, nb))
        self.assertEqual(clean(self.state), [])

    def test_change_course_while_sailing(self) -> None:
        boat = put_boat(self.state, 0, self.sea[0])
        to, path = self.far_corner(boat.vertex, 4)
        sail(self.state, 0, boat.id, to)
        first = boat.step.to_v  # type: ignore[union-attr]
        back, _ = self.far_corner(first, 2)
        sail(self.state, 0, boat.id, back)
        game.advance(self.state, self.state.now_ms + 60000)
        self.assertEqual(boat.vertex, back)


class FishTest(unittest.TestCase):
    def test_fish_on_the_fishing_grounds_around_when_stopped(self) -> None:
        state = new_state()
        after_setup(state)
        state.robber_hex = None
        b = state.board.board
        gb = state.board
        h = sorted(gb.fishing)[0]
        corner = next(v for v in b.hex_vertices[h] if boats.sea_corner(b, v))
        boat = put_boat(state, 0, corner)
        roll = gb.token[h]
        assert roll is not None
        grounds = [x for x in b.vertex_hexes[corner] if gb.token[x] == roll and x in gb.fishing]
        owed = production.owed_by_resource(state, roll)[0]
        self.assertEqual(owed.get(Resource.FISH, {}).get(0, 0), len(grounds) * state.settings.navigation.boat_fish)
        boat.path = [corner]            # sailing: no fish
        self.assertEqual(production.owed_by_resource(state, roll)[0].get(Resource.FISH, {}).get(0, 0), 0)
        boat.path = []
        state.robber_hex = h
        owed, robbed = production.owed_by_resource(state, roll)
        self.assertIn(Resource.FISH, robbed)


class TransportTest(unittest.TestCase):
    """A settler crosses from the starting island to an islet."""

    def setUp(self) -> None:
        state, _ = game.new_game(load_preset("islands"), make_seats(2), seed=5)
        self.state = state
        self.b = state.board.board
        isl = land_islands(self.b)
        self.home, self.islet = isl[0], isl[1]
        self.s = state.settlers[state.players[0].settler_ids[0]]

    def dock(self, island: frozenset[int]) -> tuple[int, int]:
        """A coast corner of ``island`` and a sea corner next to it."""
        for v in self.b.coastal_vertices:
            if any(h in island for h in self.b.vertex_hexes[v]):
                for n in self.b.vertex_neighbors[v]:
                    if boats.sea_corner(self.b, n):
                        return v, n
        raise AssertionError("no dock")

    def cmd(self, seat: int, **c: object) -> list:
        return game.apply(self.state, seat, c, self.state.now_ms)

    def test_carry_a_settler_to_an_islet(self) -> None:
        shore, sea = self.dock(self.home)
        land_at, there = self.dock(self.islet)
        self.s.vertex = shore
        boat = put_boat(self.state, 0, sea)
        self.assertEqual(error(self.cmd, 1, a="board_boat", settler=self.s.id, boat=boat.id), "movement.not_your_settler")
        events = self.cmd(0, a="board_boat", settler=self.s.id, boat=boat.id)
        self.assertEqual([type(x) for x in events][:1], [SettlerBoarded])
        self.assertEqual((self.s.boat, self.s.vertex), (boat.id, sea))
        self.assertIsNone(movement.settler_at_rest(self.state, self.s.id))
        self.assertEqual(error(self.cmd, 0, a="move_settler", settler=self.s.id, to_vertex=shore), "movement.aboard")
        self.cmd(0, a="move_boat", boat=boat.id, to_vertex=there)
        self.assertEqual(error(self.cmd, 0, a="leave_boat", settler=self.s.id, vertex=shore), "boat.sailing")
        game.advance(self.state, self.state.now_ms + 120000)
        self.assertEqual((boat.vertex, self.s.vertex), (there, there))
        self.assertEqual(error(self.cmd, 0, a="leave_boat", settler=self.s.id, vertex=shore), "boat.not_next_to")
        events = self.cmd(0, a="leave_boat", settler=self.s.id, vertex=land_at)
        self.assertEqual([type(x) for x in events][:1], [SettlerAshore])
        self.assertEqual((self.s.boat, self.s.vertex), (None, land_at))
        self.assertEqual(movement.settler_at_rest(self.state, self.s.id), land_at)
        # and walks on the islet
        nxt = next(n for n in self.b.vertex_neighbors[land_at] if self.b.land_vertex(n))
        self.cmd(0, a="move_settler", settler=self.s.id, to_vertex=nxt)
        self.assertEqual(clean(self.state), [])

    def test_found_a_town_on_the_islet_coast_when_allowed(self) -> None:
        land_at, _ = self.dock(self.islet)
        self.s.vertex = land_at
        for p in self.state.players:
            p.setup_done = True
            p.setup_remaining = {BuildKind.SETTLEMENT: 0, BuildKind.ROAD: 0}
        self.assertFalse(placement.founds_coast(self.state, 0, land_at))
        self.assertEqual(placement.settlement_error(self.state, 0, land_at, placement.NETWORK).code, "build.not_connected")
        base = self.state.settings
        self.state.settings = base.model_copy(update={"navigation": base.navigation.model_copy(
            update={"settler_founds_coast": True})})
        self.assertIsNone(placement.settlement_error(self.state, 0, land_at, placement.NETWORK))
        self.assertIsNotNone(placement.settlement_error(self.state, 1, land_at, placement.NETWORK))   # not their settler
        home_shore, _ = self.dock(self.home)
        self.s.vertex = home_shore           # never on the starting island
        self.assertFalse(placement.founds_coast(self.state, 0, home_shore))

    def test_board_rules(self) -> None:
        shore, sea = self.dock(self.home)
        boat = put_boat(self.state, 0, sea)
        far = next(v for v in self.b.coastal_vertices if v != shore and sea not in self.b.vertex_neighbors[v]
                   and any(h in self.home for h in self.b.vertex_hexes[v]))
        self.s.vertex = far
        self.assertEqual(error(self.cmd, 0, a="board_boat", settler=self.s.id, boat=boat.id), "boat.not_next_to")
        self.s.vertex = shore
        roomy = self.state.settings
        nav = roomy.navigation.model_copy(update={"boat_capacity": 0})
        self.state.settings = roomy.model_copy(update={"navigation": nav})
        self.assertEqual(error(self.cmd, 0, a="board_boat", settler=self.s.id, boat=boat.id), "boat.full")
        self.state.settings = roomy
        self.cmd(0, a="board_boat", settler=self.s.id, boat=boat.id)
        self.assertEqual(error(self.cmd, 0, a="board_boat", settler=self.s.id, boat=boat.id), "boat.aboard")
        self.assertEqual(error(self.cmd, 0, a="leave_boat", settler=self.s.id, vertex=sea), "boat.not_next_to")
        self.assertEqual(codec.state_hash(codec.load(codec.dump(self.state))), codec.state_hash(self.state))
        self.assertEqual(views.pieces_view(self.state, None, None)["settlers"][0]["boat"], boat.id)


if __name__ == "__main__":
    unittest.main()
