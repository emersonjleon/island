"""The archipelago map: islands of about the same size in a ring, and separate starts."""
from __future__ import annotations

import unittest
from collections import Counter
from typing import Any

from pydantic import ValidationError

from engine import game
from engine.board import coords
from engine.board.generator import generate_board
from engine.board.topology import land_islands
from engine.events import IslandDominion
from engine.rng import Rng
from engine.rules import dominion, placement
from engine.rules.start_islands import home_island, start_island_indexes
from engine.settings import GameSettings, Terrain, load_preset, resolve_board_counts
from engine.settings.enums import BuildKind
from engine.state import Building, GameState
from engine.tests.fixtures import make_seats

SEEDS = range(40)
S = BuildKind.SETTLEMENT


def archipelago(land: int = 45, count: int = 5, preset: str = "classic", players: int | None = None,
                **islands: Any) -> GameSettings:
    over: dict[str, Any] = {"board": {"land_hexes": land,
                                      "islands": {"layout": "archipelago", "count": count, **islands}},
                            "navigation": {"enabled": True}}
    if players is not None:
        over["players"] = {"max": players}
    return load_preset(preset, over, players=players, implemented_stage=3)


def gap(b, a, c) -> int:
    return min(coords.hex_distance(b.hexes[x], b.hexes[y]) for x in a for y in c) - 1


def new_state(n: int = 4, **kw: Any) -> GameState:
    state, _ = game.new_game(archipelago(**kw), make_seats(n), seed=5)
    return state


def island_vertices(state: GameState, island: int) -> list[int]:
    b = state.board.board
    hexes = set(land_islands(b)[island])
    return sorted(v for v in b.land_vertices if any(h in hexes for h in b.vertex_hexes[v]))


class LayoutTest(unittest.TestCase):
    def check(self, s: GameSettings, seed: int) -> None:
        g = generate_board(s, Rng(seed))
        b = g.board
        isl = s.board.islands
        islands = land_islands(b)
        sizes = sorted((len(i) for i in islands), reverse=True)
        self.assertEqual(len(islands), isl.count)
        self.assertLessEqual(sizes[0] - sizes[-1], 1)          # about the same size
        self.assertEqual(sum(sizes), s.board.land_hexes)
        self.assertEqual(sizes[0], s.board.main_island_hexes)
        self.assertFalse(b.is_land(b.hex_id[(0, 0)]))          # the lagoon in the middle
        for i, a in enumerate(islands):
            for c in islands[i + 1:]:
                self.assertGreaterEqual(gap(b, a, c), isl.gap_min)
        # terrain: as resolved, dealt evenly (each kind differs by at most one between islands)
        counts = resolve_board_counts(s)
        self.assertEqual(Counter(t for t in g.terrain if t is not None), +Counter(counts.terrain_counts))
        for kind in Terrain:
            per = [sum(1 for h in i if g.terrain[h] is kind) for i in islands]
            self.assertLessEqual(max(per) - min(per), 1, (kind, per))
        # harbors and fishing grounds on several islands
        of = {h: k for k, i in enumerate(islands) for h in i}
        with_harbor = {of[h] for hb in g.harbors for h in b.edge_hexes[hb.edge] if h in of}
        self.assertGreater(len(with_harbor), 1)
        self.assertEqual(len(g.harbors), counts.harbors_total)
        self.assertEqual(len(g.fishing), counts.fishing_count)

    def test_default_over_many_seeds(self) -> None:
        s = archipelago()
        for seed in SEEDS:
            self.check(s, seed)

    def test_other_counts(self) -> None:
        for s in (archipelago(19, 2), archipelago(30, 3), archipelago(35, 4), archipelago(40, 8),
                  archipelago(36, 12), archipelago(50, 6, gap_min=1, gap_max=3)):
            for seed in range(10):
                self.check(s, seed)

    def test_deterministic(self) -> None:
        s = archipelago()
        a, c = generate_board(s, Rng(7)), generate_board(s, Rng(7))
        self.assertEqual((a.terrain, a.token, a.harbors), (c.terrain, c.token, c.harbors))

    def test_looks_unlike_the_mother_island(self) -> None:
        mother = load_preset("classic", {"board": {"land_hexes": 35, "islands": {"layout": "mother"}}},
                             implemented_stage=3)
        m = [len(i) for i in land_islands(generate_board(mother, Rng(1)).board)]
        a = [len(i) for i in land_islands(generate_board(archipelago(), Rng(1)).board)]
        self.assertGreater(m[0], 3 * m[1])
        self.assertLessEqual(a[0] - a[-1], 1)

    def test_too_small(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            archipelago(land=10, count=4)
        self.assertIn("settings.board.islands.archipelago_too_small", str(ctx.exception))
        with self.assertRaises(ValidationError):
            archipelago(land=20, count=1)

    def test_harbors_like_one_island_of_the_same_land(self) -> None:
        one = resolve_board_counts(load_preset("classic", {"board": {"land_hexes": 45}}))
        self.assertEqual(resolve_board_counts(archipelago()).harbors_generic, one.harbors_generic)


class StartTest(unittest.TestCase):
    def test_together_on_the_biggest_island_by_default(self) -> None:
        state = new_state()
        self.assertEqual([home_island(state, p.seat) for p in state.players], [0] * 4)
        self.assertEqual(start_island_indexes(state), frozenset({0}))
        for island in range(5):
            v = island_vertices(state, island)[0]
            err = placement.settlement_error(state, 2, v, placement.SETUP)
            self.assertEqual(err is None, island == 0, island)

    def test_each_on_their_own_island(self) -> None:
        state = new_state(separate_starts=True)
        self.assertEqual([home_island(state, p.seat) for p in state.players], [0, 1, 2, 3])
        self.assertEqual(start_island_indexes(state), frozenset({0, 1, 2, 3}))
        for seat in range(4):
            for island in range(5):
                v = island_vertices(state, island)[0]
                err = placement.settlement_error(state, seat, v, placement.SETUP)
                if island == seat:
                    self.assertIsNone(err)
                else:
                    self.assertEqual(err.code, "build.not_start_island")

    def test_more_players_than_islands_share(self) -> None:
        state, _ = game.new_game(archipelago(land=30, count=3, players=5, separate_starts=True), make_seats(5), seed=2)
        self.assertEqual([home_island(state, p.seat) for p in state.players], [0, 1, 2, 0, 1])

    def test_mother_still_starts_at_home(self) -> None:
        s = load_preset("classic", {"board": {"land_hexes": 35, "islands": {"layout": "mother"}}},
                        implemented_stage=3)
        state, _ = game.new_game(s, make_seats(3), seed=1)
        self.assertEqual({home_island(state, p.seat) for p in state.players}, {0})

    def test_settlers_land_on_their_own_island(self) -> None:
        s = archipelago(preset="settlers", separate_starts=True)
        state, _ = game.new_game(s, make_seats(4), seed=9)
        b = state.board.board
        islands = land_islands(b)
        self.assertTrue(state.settlers)
        for st in state.settlers.values():
            home = set(islands[st.seat])
            self.assertTrue(any(h in home for h in b.vertex_hexes[st.vertex]), st)

    def test_dominion_skips_only_starting_islands(self) -> None:
        state = new_state(separate_starts=True)
        state.buildings[island_vertices(state, 1)[0]] = Building(1, S)   # seat 1 at home: nothing
        state.buildings[island_vertices(state, 4)[0]] = Building(0, S)   # nobody's home: a point
        events = dominion.update_dominion(state, state.now_ms)
        self.assertEqual([(e.island, e.seat) for e in events if isinstance(e, IslandDominion)], [(4, 0)])

    def test_dominion_skips_the_shared_starting_island(self) -> None:
        state = new_state()
        state.buildings[island_vertices(state, 0)[0]] = Building(2, S)
        state.buildings[island_vertices(state, 3)[0]] = Building(1, S)
        dominion.update_dominion(state, state.now_ms)
        self.assertEqual(dominion.holders(state), {3: 1})


if __name__ == "__main__":
    unittest.main()
