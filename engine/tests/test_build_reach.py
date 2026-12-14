"""Building from a distance (stage 3, ``settlers.build_reach_edges``)."""
from __future__ import annotations

from engine.errors import RuleError
from engine.rules import construction
from engine.tests.test_placement import S, WP6Case, act, add_settler, bcmd, inner_vertices, new_state


class BuildReachTest(WP6Case):
    def test_spots_grow_one_edge_at_a_time(self) -> None:
        for reach in (0, 1, 2):
            state, _ = new_state(2, {"settlers": {"build_reach_edges": reach}})
            board = state.board.board
            v = inner_vertices(state)[0]
            spots = set(construction.builder_spots(state, S, v))
            near = {n for n in board.vertex_neighbors[v] if n in board.land_vertices}
            if reach == 0:
                self.assertEqual(spots, {v})
            elif reach == 1:
                self.assertEqual(spots, {v} | near)
            else:
                self.assertTrue({v} | near < spots)
                self.assertTrue(all(n in board.land_vertices for n in spots))

    def test_a_settler_one_edge_away_builds(self) -> None:
        state, _ = new_state(2, {"settlers": {"build_reach_edges": 1}})
        board = state.board.board
        v = inner_vertices(state)[0]
        n = next(x for x in board.vertex_neighbors[v] if x in board.land_vertices)
        sid = add_settler(state, 0, n)
        act(state, 0, bcmd(S, v), 500)
        (c,) = state.constructions.values()
        self.assertEqual((c.target, c.builder), (v, sid))

    def test_without_reach_the_settler_must_stand_there(self) -> None:
        state, _ = new_state(2)
        board = state.board.board
        v = inner_vertices(state)[0]
        n = next(x for x in board.vertex_neighbors[v] if x in board.land_vertices)
        add_settler(state, 0, n)
        with self.assertRaises(RuleError) as cm:
            act(state, 0, bcmd(S, v), 500)
        self.assertEqual(cm.exception.code, "build.need_settler")
