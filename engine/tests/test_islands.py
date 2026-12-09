"""Several islands (WP40): the "mother island" layout of the board generator."""
import unittest
from collections import Counter

from pydantic import ValidationError

from engine.board import coords
from engine.board.generator import generate_board
from engine.board.topology import land_islands
from engine.board.walkgraph import landing_points
from engine.rng import Rng
from engine.settings import (
    TERRAIN_RESOURCE, GameSettings, Terrain, load_preset, resolve_board_counts,
)

SEEDS = range(60)


def mother(land: int | None = 35, players: int | None = None, **islands: object) -> GameSettings:
    board: dict = {"islands": {"layout": "mother", **islands}}
    if land is not None:
        board["land_hexes"] = land
    over: dict = {"board": board}
    return load_preset("classic", over, players=players, implemented_stage=3)


def gap(b, a: tuple[int, ...], c: tuple[int, ...]) -> int:
    """Sea hexes between two islands."""
    return min(coords.hex_distance(b.hexes[x], b.hexes[y]) for x in a for y in c) - 1


class MotherIslandTest(unittest.TestCase):
    def check(self, s: GameSettings, seed: int) -> None:
        g = generate_board(s, Rng(seed))
        b = g.board
        isl = s.board.islands
        islands = land_islands(b)
        # one starting island and count islets of the right sizes
        self.assertEqual([len(i) for i in islands], [s.board.main_island_hexes] + [isl.size] * isl.count)
        home = islands[0]
        self.assertIn(b.hex_id[(0, 0)], home)
        # gaps: islets at gap_min..gap_max from home, at least gap_min from each other
        for i, islet in enumerate(islands[1:]):
            self.assertGreaterEqual(gap(b, home, islet), isl.gap_min)
            self.assertLessEqual(gap(b, home, islet), isl.gap_max)
            for other in islands[i + 2:]:
                self.assertGreaterEqual(gap(b, islet, other), isl.gap_min)
        # terrain and tokens as resolved; no desert on an islet
        counts = resolve_board_counts(s)
        self.assertEqual(Counter(t for t in g.terrain if t is not None), +Counter(counts.terrain_counts))
        for islet in islands[1:]:
            self.assertFalse(any(g.terrain[h] is Terrain.DESERT for h in islet))
        producing = [h for h in b.land_hex_ids if TERRAIN_RESOURCE[g.terrain[h]] is not None]
        self.assertEqual(sorted(g.token[h] for h in producing), sorted(counts.number_tokens))
        # fishing grounds next to some island; harbors on the starting island
        self.assertEqual(len(g.fishing), counts.fishing_count)
        for h in g.fishing:
            self.assertTrue(any(b.is_land(n) for n in b.hex_neighbors[h]))
        home_set = set(home)
        for hb in g.harbors:
            self.assertTrue(any(h in home_set for h in b.edge_hexes[hb.edge]))
        self.assertEqual(len(g.harbors), counts.harbors_total)
        # the robber starts at home (deserts are there); settlers land at home
        self.assertIn(g.robber_start, home_set)
        for v in landing_points(b, 6, Rng(seed)):
            self.assertTrue(any(h in home_set for h in b.vertex_hexes[v]))

    def test_default_layout_over_many_seeds(self) -> None:
        s = mother()
        for seed in SEEDS:
            self.check(s, seed)

    def test_other_sizes_and_gaps(self) -> None:
        cases = [
            mother(land=19, count=3, size=3),
            mother(land=50, count=6, size=5, gap_min=1, gap_max=3),
            mother(land=40, count=2, size=7, gap_min=3, gap_max=5),
            mother(land=30, count=1, size=1, gap_min=4, gap_max=4),
            mother(land=60, count=4, size=10),
        ]
        for s in cases:
            for seed in range(15):
                self.check(s, seed)

    def test_more_players_grow_the_starting_island(self) -> None:
        s = mother(land=None, players=8)  # classic's 19 hexes, doubled for 8 players
        self.assertEqual(s.board.land_hexes, 38)
        self.assertEqual(s.board.main_island_hexes, s.board.land_hexes - 16)
        for seed in range(10):
            self.check(s, seed)

    def test_deterministic(self) -> None:
        s = mother()
        a, b = generate_board(s, Rng(7)), generate_board(s, Rng(7))
        self.assertEqual(a.board.hexes, b.board.hexes)
        self.assertEqual((a.terrain, a.token, a.fishing, a.harbors), (b.terrain, b.token, b.fishing, b.harbors))
        self.assertNotEqual(generate_board(s, Rng(8)).board.hexes, a.board.hexes)

    def test_single_island_is_unchanged(self) -> None:
        classic = load_preset("classic")
        self.assertEqual(classic.board.islands.layout, "single")
        self.assertEqual(classic.board.main_island_hexes, classic.board.land_hexes)
        g = generate_board(classic, Rng(3))
        self.assertEqual(len(land_islands(g.board)), 1)


class IslandSettingsTest(unittest.TestCase):
    def test_offered_with_the_islands_preset(self) -> None:
        s = load_preset("islands")   # the lobby's implemented stage: no override needed
        self.assertEqual(s.board.islands.layout, "mother")
        self.assertEqual(s.board.main_island_hexes, 19)
        self.assertTrue(s.navigation.enabled)
        self.assertTrue(s.ages.enabled)
        self.assertEqual(s.victory.target, 16)

    def test_starting_island_too_small(self) -> None:
        for land, count, size in ((20, 4, 4), (15, 2, 7)):
            with self.assertRaises(ValidationError) as ctx:
                mother(land=land, count=count, size=size)
            self.assertIn("settings.board.islands.main_too_small", str(ctx.exception))

    def test_gaps_ordered(self) -> None:
        with self.assertRaises(ValidationError) as ctx:
            mother(gap_min=4, gap_max=2)
        self.assertIn("settings.board.islands.gap_min_gt_max", str(ctx.exception))

    def test_fishing_counts_every_coast_harbors_only_home(self) -> None:
        single = resolve_board_counts(load_preset("classic"))
        counts = resolve_board_counts(mother(land=35))
        self.assertGreater(counts.fishing_count, single.fishing_count)
        self.assertEqual(counts.harbors_generic, single.harbors_generic)  # home island of 19, as classic


if __name__ == "__main__":
    unittest.main()
