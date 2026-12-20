"""Computer players at war (WP50): defence, army, attacks; seeded games finish."""
from __future__ import annotations

import unittest

from engine.ai.levels import make_level_bot
from engine.settings import load_preset
from engine.settings.enums import BuildKind
from engine.sim.bots import GreedyBot
from engine.sim.runner import Simulation
from engine.tests.fixtures import make_seats
from engine.tests.test_conflict import give, land_neighbour, put, unit
from engine.tests.test_siege import new

S, C = BuildKind.SETTLEMENT, BuildKind.CITY
EARLY = {"settlers": {"start_count": 3}, "conflict": {"attack_age": 1, "min_target_age": 1}}


class OrdersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.st = new()
        b = self.st.board.board
        self.v = b.land_vertices[0]
        self.n = land_neighbour(self.st, self.v)
        self.bot = GreedyBot(0, 1)

    def test_attacks_with_a_ready_army(self) -> None:
        st = self.st
        far = [w for w in st.board.board.land_vertices if w not in st.board.board.vertex_neighbors[self.v]]
        for w in far[-3:]:
            put(st, 1, w, S)
        ids = [unit(st, 0, self.v, soldier=True) for _ in range(self.bot.war_attack_min)]
        out, used = self.bot.war_moves(st)
        orders = [i for i in out if i["a"] == "soldier_target"]
        self.assertEqual(orders[0]["kind"], "siege")
        self.assertEqual(sorted(orders[0]["soldiers"]), ids)
        self.assertEqual(used, set(ids))

    def test_no_attack_below_the_army_size(self) -> None:
        put(self.st, 1, self.n, S)
        unit(self.st, 0, self.v, soldier=True)
        out, _ = self.bot.war_moves(self.st)
        self.assertFalse([i for i in out if i["a"] == "soldier_target"])

    def test_soldiers_meet_a_threat(self) -> None:
        st = self.st
        b = st.board.board
        home = land_neighbour(st, self.n, avoid={self.v})
        put(st, 0, home, S)
        far = max(b.land_vertices, key=lambda w: abs(w - self.v))
        mine = unit(st, 0, far, soldier=True)
        enemy = unit(st, 1, self.n, soldier=True)
        out, used = self.bot.war_moves(st)
        self.assertIn({"a": "move_settler", "settler": mine, "to_vertex": st.settlers[enemy].vertex}, out)
        self.assertIn(mine, used)

    def test_settlers_shelter_and_come_out(self) -> None:
        st = self.st
        put(st, 0, self.v, C)
        sid = unit(st, 0, self.v)
        enemy = unit(st, 1, self.n, soldier=True)
        out, _ = self.bot.war_moves(st)
        self.assertIn({"a": "shelter_settler", "settler": sid, "inside": True}, out)
        st.settlers[sid].sheltered = True
        del st.settlers[enemy]
        st.players[1].settler_ids.remove(enemy)
        out, _ = self.bot.war_moves(st)
        self.assertIn({"a": "shelter_settler", "settler": sid, "inside": False}, out)

    def test_trains_in_a_city(self) -> None:
        st = self.st
        put(st, 0, self.v, C)
        trainee = unit(st, 0, self.v)
        for w in st.board.board.land_vertices[-3:]:
            unit(st, 0, w)
        give(st, 0, st.settings.economy.costs.soldier)
        intent, used = self.bot.army_step(st, set())
        self.assertEqual(intent, {"a": "train_soldier", "settler": trainee, "soldier": True})
        self.assertEqual(used, {trainee})

    def test_keeps_its_workers(self) -> None:
        st = self.st
        put(st, 0, self.v, C)
        unit(st, 0, self.v)
        give(st, 0, st.settings.economy.costs.soldier)
        intent, _ = self.bot.army_step(st, set())
        self.assertIsNone(intent)

    def test_nothing_in_peace(self) -> None:
        st = new()
        st.settings = st.settings.model_copy(update={"conflict": st.settings.conflict.model_copy(
            update={"mode": "peace"})})
        unit(st, 0, self.v, soldier=True)
        self.assertEqual(self.bot.war_moves(st), ([], set()))

    def test_easy_almost_never_attacks(self) -> None:
        self.assertLess(make_level_bot("easy", 0, 1).war_attack_pct, make_level_bot("medium", 0, 1).war_attack_pct)
        self.assertEqual(make_level_bot("hard", 0, 1).war_attack_pct, 100)


class GamesTest(unittest.TestCase):
    def play(self, mode: str, seed: int) -> tuple[Simulation, dict[str, int]]:
        kinds: dict[str, int] = {}

        def count(batch: list) -> None:
            for e in batch:
                kinds[e.k] = kinds.get(e.k, 0) + 1
        over = {**EARLY, "conflict": {**EARLY["conflict"], "mode": mode}}
        levels = ("hard", "hard", "medium")
        sim = Simulation(load_preset("combat", over, players=3), make_seats(3), seed,
                         [make_level_bot(lvl, i, seed * 100 + i) for i, lvl in enumerate(levels)],
                         check=True, on_events=count)
        sim.run(max_ms=4 * 3600 * 1000)
        return sim, kinds

    def test_war_games_finish_with_fighting(self) -> None:
        fought = 0
        for seed in (1, 2):
            sim, kinds = self.play("war", seed)
            self.assertTrue(sim.state.finished)
            fought += kinds.get("soldier_training", 0) > 0 and kinds.get("attack_warning", 0) > 0
        self.assertGreater(fought, 0)

    def test_raid_game_finishes(self) -> None:
        sim, _ = self.play("raid", 3)
        self.assertTrue(sim.state.finished)


if __name__ == "__main__":
    unittest.main()
