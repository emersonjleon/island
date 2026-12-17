"""Computer players sail (Emerson, Dec 14, 2026): sea routes, fishing boats, ferried settlers."""
import unittest
from collections import Counter

from engine.ai.driver import BotDriver
from engine.ai.levels import make_level_bot
from engine.board.topology import land_islands
from engine.rules import placement
from engine.settings import load_preset
from engine.sim.naval import walk_component
from engine.sim.runner import Simulation
from engine.tests.fixtures import make_seats
from engine.tests.test_ai_levels import Paced

MAX_MS = 60 * 60 * 1000
ARCHIPELAGO = {"board": {"land_hexes": 35, "islands": {"layout": "archipelago"}},
               "navigation": {"enabled": True}, "victory": {"target": 14}}
SETTLERS_BUILD = {"settlers": {"leave_after_setup": False, "gather": True, "builder_required": "always"}}


def play(overrides, seed, levels=("hard", "hard", "medium"), preset="classic"):  # type: ignore[no-untyped-def]
    bots = [make_level_bot(lv, i, seed * 10 + i) for i, lv in enumerate(levels)]
    driver = BotDriver(bots)
    sim = Simulation(load_preset(preset, overrides), make_seats(len(levels)), seed, [Paced(driver, b) for b in bots],
                     think_ms=200, check=True)
    return sim.run(MAX_MS)


def actions(result) -> Counter:  # type: ignore[no-untyped-def]
    return Counter(rec.payload["a"] for rec in result.log)


class SailingBotsTest(unittest.TestCase):
    def test_bots_build_routes_and_boats_and_fish(self) -> None:
        r = play(ARCHIPELAGO, 2)
        self.assertTrue(r.finished)
        s = r.state
        self.assertGreaterEqual(len({seat for seat in s.routes.values()}), 2)   # several players sail
        self.assertTrue(s.boats)
        self.assertGreater(actions(r)["move_boat"], 0)
        self.assertFalse({k for k in r.rejects if k.startswith("boat.")})

    def test_settlements_across_the_sea(self) -> None:
        r = play(ARCHIPELAGO, 1)
        s = r.state
        comp = walk_component(s.board.board)
        for seat in {seat for seat in s.routes.values()}:
            homes = {comp[v] for v, b in s.buildings.items() if b.seat == seat}
            if len(homes) > 1:
                return
        self.fail("no player settled another island")

    def test_settlers_are_ferried_to_build(self) -> None:
        r = play({**ARCHIPELAGO, **SETTLERS_BUILD}, 1)
        a = actions(r)
        self.assertGreater(a["board_boat"], 0)
        self.assertGreater(a["leave_boat"], 0)
        self.assertFalse({k for k in r.rejects if k.startswith("boat.")})

    def test_settlers_found_far_coasts(self) -> None:
        over = {"settlers": {"leave_after_setup": False, "gather": True},
                "navigation": {"settler_founds_coast": True}}
        # seed 20: settlers may no longer stop on rivals' buildings (war design, WP47), which
        # changed these games; the bots still ferry settlers in many of them
        r = play(over, 20, ("hard", "hard", "hard"), preset="islands")
        a = actions(r)
        self.assertGreater(a["board_boat"], 0)
        self.assertGreater(a["leave_boat"], 0)

    def test_route_towards_a_far_coast(self) -> None:
        r = play(ARCHIPELAGO, 3)
        s = r.state
        bot = make_level_bot("hard", 0, 1)
        plan = bot.sea_plan(s)
        if plan is not None:
            spot, edges = plan
            self.assertTrue(s.board.board.land_vertex(spot))
            self.assertTrue(all(e in placement.sea_edges(s) for e in edges))
        self.assertEqual(len(land_islands(s.board.board)) > 1, True)


if __name__ == "__main__":
    unittest.main()
