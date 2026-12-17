"""War ground work (WP47): removing and downgrading pieces, the guard, shelter, rivals' buildings."""
from __future__ import annotations

import unittest
from typing import Any

from engine import codec, game
from engine.errors import RuleError
from engine.events import Guard, PieceRemoved, SettlerSheltered
from engine.rules import longest_road, movement, removal, settlers, shelter
from engine.settings.enums import BuildKind
from engine.state import Building, Construction, GameState
from engine.tests.fixtures import make_seats, make_settings, standard_board
from engine.tests.test_longest_road import chain

R, S, C, M = BuildKind.ROAD, BuildKind.SETTLEMENT, BuildKind.CITY, BuildKind.MEGACITY
STAY = {"settlers": {"leave_after_setup": False}}


def new(overrides: dict[str, Any] | None = None) -> GameState:
    st, _ = game.new_game(make_settings(STAY if overrides is None else overrides, implemented_stage=3), make_seats(3), 3,
                          board=standard_board())
    return st


def put(st: GameState, seat: int, vertex: int, kind: BuildKind) -> None:
    """A finished building of ``kind`` on ``vertex`` with its points (by hand)."""
    st.buildings[vertex] = Building(seat, kind)
    st.players[seat].pieces_left[kind] -= 1
    bp = st.settings.victory.building_points
    st.players[seat].points += {S: bp.settlement, C: bp.city, M: bp.megacity}[kind]


def settler_of(st: GameState, seat: int) -> int:
    return st.players[seat].settler_ids[0]


def far_vertex(st: GameState, avoid: int) -> int:
    """A land vertex at least three edges away from ``avoid``."""
    b = st.board.board
    near = {avoid}
    for _ in range(3):
        near |= {n for v in near for n in b.vertex_neighbors[v]}
    return next(v for v in b.land_vertices if v not in near)


class RemovalTest(unittest.TestCase):
    def test_remove_road_returns_the_piece(self) -> None:
        st = new()
        e = chain(st, st.board.board.land_vertices[0], 1)[0]
        st.roads[e] = 1
        st.players[1].pieces_left[R] -= 1
        left = st.players[1].pieces_left[R]
        events = removal.remove_road(st, e, "raid", 5)
        self.assertNotIn(e, st.roads)
        self.assertEqual(st.players[1].pieces_left[R], left + 1)
        ev = events[0]
        self.assertIsInstance(ev, PieceRemoved)
        self.assertEqual((ev.seat, ev.kind, ev.target, ev.now_kind, ev.reason), (1, R, e, None, "raid"))

    def test_city_becomes_settlement_and_loses_its_points(self) -> None:
        st = new()
        v = st.board.board.land_vertices[0]
        put(st, 0, v, C)
        before = st.players[0].points
        s_left, c_left = st.players[0].pieces_left[S], st.players[0].pieces_left[C]
        events = removal.downgrade_building(st, v, "siege", 9)
        self.assertEqual(st.buildings[v].kind, S)
        bp = st.settings.victory.building_points
        self.assertEqual(st.players[0].points, before - (bp.city - bp.settlement))
        self.assertEqual(st.players[0].pieces_left[C], c_left + 1)
        self.assertEqual(st.players[0].pieces_left[S], s_left - 1)
        self.assertEqual(events[0].now_kind, S)
        self.assertEqual(events[0].points_after, st.players[0].points)

    def test_megacity_becomes_city(self) -> None:
        st = new()
        v = st.board.board.land_vertices[0]
        put(st, 2, v, M)
        removal.downgrade_building(st, v, "siege", 0)
        self.assertEqual(st.buildings[v].kind, C)

    def test_settlement_goes(self) -> None:
        st = new()
        v = st.board.board.land_vertices[0]
        put(st, 0, v, S)
        left = st.players[0].pieces_left[S]
        removal.downgrade_building(st, v, "siege", 0)
        self.assertNotIn(v, st.buildings)
        self.assertEqual(st.players[0].points, 0)
        self.assertEqual(st.players[0].pieces_left[S], left + 1)

    def test_city_without_a_settlement_piece_goes_altogether(self) -> None:
        st = new()
        v = st.board.board.land_vertices[0]
        put(st, 0, v, C)
        st.players[0].pieces_left[S] = 0
        events = removal.downgrade_building(st, v, "siege", 0)
        self.assertNotIn(v, st.buildings)
        self.assertIsNone(events[0].now_kind)
        self.assertEqual(st.players[0].points, 0)

    def test_city_being_built_on_a_lost_settlement_is_cancelled(self) -> None:
        st = new()
        v = st.board.board.land_vertices[0]
        put(st, 0, v, S)
        st.constructions[99] = Construction(id=99, seat=0, kind=C, target=v, builder=None, paid={},
                                            started_ms=0, done_ms=10_000)
        events = removal.downgrade_building(st, v, "siege", 0)
        self.assertNotIn(99, st.constructions)
        self.assertIn("construction_cancelled", [e.k for e in events])

    def test_lost_road_costs_the_royal_road(self) -> None:
        st = new()
        cfg = st.settings.victory.longest_road
        start = st.board.board.land_vertices[0]
        edges = chain(st, start, cfg.min)
        for e in edges:
            st.roads[e] = 0
            st.players[0].pieces_left[R] -= 1
        longest_road.recompute(st, 0)
        self.assertEqual(longest_road.holder(st), 0)
        points = st.players[0].points
        removal.remove_road(st, edges[-1], "raid", 0)
        self.assertIsNone(longest_road.holder(st))
        self.assertEqual(st.players[0].points, points - cfg.points)

    def test_codec_round_trip_after_removal(self) -> None:
        st = new()
        v = st.board.board.land_vertices[0]
        put(st, 0, v, C)
        removal.downgrade_building(st, v, "siege", 0)
        again = codec.load(codec.dump(st))
        self.assertEqual(codec.dump(again), codec.dump(st))


class ShelterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.st = new()
        self.v = self.st.board.board.land_vertices[0]
        put(self.st, 0, self.v, C)
        self.sid = settler_of(self.st, 0)
        self.st.settlers[self.sid].vertex = self.v

    def shelter(self, inside: bool = True) -> list:
        return game.apply(self.st, 0, {"a": "shelter_settler", "settler": self.sid, "inside": inside}, self.st.now_ms)

    def test_shelter_and_come_out(self) -> None:
        events = self.shelter()
        self.assertIsInstance(events[0], SettlerSheltered)
        self.assertTrue(self.st.settlers[self.sid].sheltered)
        self.assertIsNone(movement.settler_at_rest(self.st, self.sid))
        self.assertIsNone(settlers.settler_at_work(self.st, self.sid))
        self.shelter(False)
        self.assertFalse(self.st.settlers[self.sid].sheltered)

    def test_codec_keeps_the_shelter(self) -> None:
        self.shelter()
        again = codec.load(codec.dump(self.st))
        self.assertTrue(again.settlers[self.sid].sheltered)

    def test_city_room_is_two(self) -> None:
        extra = []
        for _ in range(2):
            sid = self.st.next_id("settler")
            from engine.state import Settler
            self.st.settlers[sid] = Settler(id=sid, seat=0, vertex=self.v)
            self.st.players[0].settler_ids.append(sid)
            extra.append(sid)
        self.shelter()
        game.apply(self.st, 0, {"a": "shelter_settler", "settler": extra[0]}, 0)
        with self.assertRaises(RuleError) as cm:
            game.apply(self.st, 0, {"a": "shelter_settler", "settler": extra[1]}, 0)
        self.assertEqual(cm.exception.code, "shelter.full")

    def test_settlements_give_no_room_by_default(self) -> None:
        st = self.st
        w = far_vertex(st, self.v)
        put(st, 0, w, S)
        st.settlers[self.sid].vertex = w
        with self.assertRaises(RuleError) as cm:
            self.shelter()
        self.assertEqual(cm.exception.code, "shelter.full")

    def test_not_in_a_rivals_building(self) -> None:
        st = self.st
        w = far_vertex(st, self.v)
        put(st, 1, w, C)
        st.settlers[self.sid].vertex = w
        with self.assertRaises(RuleError) as cm:
            self.shelter()
        self.assertEqual(cm.exception.code, "shelter.not_your_building")

    def test_walking_brings_it_out(self) -> None:
        self.shelter()
        b = self.st.board.board
        to = next(n for n in b.vertex_neighbors[self.v] if b.land_vertex(n))
        events = game.apply(self.st, 0, {"a": "move_settler", "settler": self.sid, "to_vertex": to}, 0)
        self.assertFalse(self.st.settlers[self.sid].sheltered)
        self.assertEqual(events[0].k, "settler_sheltered")

    def test_not_when_settlers_leave(self) -> None:
        st = new({})
        with self.assertRaises(RuleError) as cm:
            game.apply(st, 0, {"a": "shelter_settler", "settler": settler_of(st, 0)}, 0)
        self.assertEqual(cm.exception.code, "shelter.not_available")

    def test_downgrade_brings_out_who_no_longer_fits(self) -> None:
        self.shelter()
        events = removal.downgrade_building(self.st, self.v, "siege", 0)
        self.assertFalse(self.st.settlers[self.sid].sheltered)
        self.assertIn("settler_sheltered", [e.k for e in events])


class RivalBuildingTest(unittest.TestCase):
    def test_cannot_stop_on_a_rivals_building(self) -> None:
        st = new()
        sid = settler_of(st, 0)
        here = st.settlers[sid].vertex
        b = st.board.board
        w = next(n for n in b.vertex_neighbors[here] if b.land_vertex(n))
        put(st, 1, w, S)
        with self.assertRaises(RuleError) as cm:
            game.apply(st, 0, {"a": "move_settler", "settler": sid, "to_vertex": w}, 0)
        self.assertEqual(cm.exception.code, "movement.foreign_building")
        self.assertFalse(movement.can_stop(st, 0, w))
        self.assertTrue(movement.can_stop(st, 1, w))

    def test_may_walk_over_one(self) -> None:
        st = new()
        sid = settler_of(st, 0)
        here = st.settlers[sid].vertex
        b = st.board.board
        mid = next(n for n in b.vertex_neighbors[here] if b.land_vertex(n))
        beyond = next(n for n in b.vertex_neighbors[mid] if n != here and b.land_vertex(n))
        put(st, 1, mid, S)
        game.apply(st, 0, {"a": "move_settler", "settler": sid, "to_vertex": beyond}, 0)
        self.assertIsNotNone(st.settlers[sid].step)


class GuardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.st = new({"settlers": {"leave_after_setup": False, "block_robber": True}})
        self.sid = settler_of(self.st, 0)

    def test_a_settler_standing_still_guards(self) -> None:
        v = self.st.settlers[self.sid].vertex
        self.assertTrue(set(self.st.board.board.vertex_hexes[v]) <= settlers.blocked_hexes(self.st))

    def test_a_walking_settler_does_not(self) -> None:
        st = self.st
        v = st.settlers[self.sid].vertex
        to = far_vertex(st, v)
        events = game.apply(st, 0, {"a": "move_settler", "settler": self.sid, "to_vertex": to}, 0)
        mine = {h for s in st.settlers.values() if s.id != self.sid for h in st.board.board.vertex_hexes[s.vertex]}
        only_mine = set(st.board.board.vertex_hexes[v]) - mine
        self.assertFalse(only_mine & settlers.blocked_hexes(st))
        guard = [e for e in events if isinstance(e, Guard)]
        self.assertTrue(guard)
        self.assertEqual(guard[-1].hexes, sorted(settlers.blocked_hexes(st)))

    def test_a_sheltered_settler_does_not(self) -> None:
        st = self.st
        v = st.settlers[self.sid].vertex
        put(st, 0, v, C)
        game.apply(st, 0, {"a": "shelter_settler", "settler": self.sid}, 0)
        others = {h for s in st.settlers.values() if s.id != self.sid for h in st.board.board.vertex_hexes[s.vertex]}
        self.assertFalse((set(st.board.board.vertex_hexes[v]) - others) & settlers.blocked_hexes(st))

    def test_the_state_shows_the_guarded_hexes(self) -> None:
        from engine import views
        view = views.project_state(self.st, None)
        self.assertEqual(view["guard"]["hexes"], sorted(settlers.blocked_hexes(self.st)))


if __name__ == "__main__":
    unittest.main()
