"""War, Raid variation (WP48): soldiers, combat, cutting roads, plunder, the raider."""
from __future__ import annotations

import unittest
from typing import Any

from engine import codec, game
from engine.errors import RuleError
from engine.rules import conflict, devcards
from engine.settings.enums import BuildKind, Resource
from engine.state import Building, GameState, Settler
from engine.tests.fixtures import make_seats, make_settings, standard_board

RAID = {"settlers": {"leave_after_setup": False}, "conflict": {"mode": "raid"}}
C, S = BuildKind.CITY, BuildKind.SETTLEMENT


def new(extra: dict[str, Any] | None = None) -> GameState:
    over = {**RAID, **(extra or {})}
    st, _ = game.new_game(make_settings(over, implemented_stage=3), make_seats(3), 3, board=standard_board())
    st.phase = "running"
    for p in st.players:
        p.setup_done = True
        for r in Resource:            # empty hands, so the tests count cards exactly
            st.bank[r] += p.hand[r]
            p.hand[r] = 0
    return st


def put(st: GameState, seat: int, vertex: int, kind: BuildKind) -> None:
    st.buildings[vertex] = Building(seat, kind)
    st.players[seat].pieces_left[kind] -= 1


def unit(st: GameState, seat: int, vertex: int, soldier: bool = False) -> int:
    sid = st.next_id("settler")
    st.settlers[sid] = Settler(id=sid, seat=seat, vertex=vertex, soldier=soldier)
    st.players[seat].settler_ids.append(sid)
    return sid


def land_neighbour(st: GameState, v: int, avoid: set[int] = frozenset()) -> int:  # type: ignore[assignment]
    b = st.board.board
    return next(n for n in b.vertex_neighbors[v] if b.land_vertex(n) and n not in avoid)


def run(st: GameState, ms: int) -> list:
    out = game.advance(st, st.now_ms + ms)
    return out


def give(st: GameState, seat: int, cost: dict[Resource, int]) -> None:
    for r, n in cost.items():
        st.bank[r] -= n
        st.players[seat].hand[r] += n


class TrainingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.st = new()
        self.v = self.st.board.board.land_vertices[0]
        put(self.st, 0, self.v, C)
        self.sid = unit(self.st, 0, self.v)
        give(self.st, 0, self.st.settings.economy.costs.soldier)

    def train(self, soldier: bool = True) -> list:
        return game.apply(self.st, 0, {"a": "train_soldier", "settler": self.sid, "soldier": soldier}, self.st.now_ms)

    def test_becomes_a_soldier_after_the_training(self) -> None:
        events = self.train()
        self.assertIn("soldier_training", [e.k for e in events])
        self.assertFalse(self.st.settlers[self.sid].soldier)
        self.assertEqual(sum(self.st.players[0].hand.values()), 0)
        run(self.st, self.st.settings.conflict.train_ms)
        self.assertTrue(self.st.settlers[self.sid].soldier)
        self.assertEqual(devcards.army(self.st)[0], 1)

    def test_and_back_for_free(self) -> None:
        self.train()
        run(self.st, self.st.settings.conflict.train_ms)
        self.train(False)
        run(self.st, self.st.settings.conflict.train_ms)
        self.assertFalse(self.st.settlers[self.sid].soldier)

    def test_walking_away_cancels_and_refunds(self) -> None:
        self.train()
        to = land_neighbour(self.st, self.v)
        events = game.apply(self.st, 0, {"a": "move_settler", "settler": self.sid, "to_vertex": to}, self.st.now_ms)
        self.assertIn("soldier_ready", [e.k for e in events])
        self.assertEqual(self.st.players[0].hand, {**{r: 0 for r in Resource}, **self.st.settings.economy.costs.soldier})
        run(self.st, self.st.settings.conflict.train_ms)
        self.assertFalse(self.st.settlers[self.sid].soldier)

    def test_needs_a_city(self) -> None:
        self.st.buildings[self.v] = Building(0, S)
        with self.assertRaises(RuleError) as cm:
            self.train()
        self.assertEqual(cm.exception.code, "conflict.not_in_city")

    def test_not_in_peace(self) -> None:
        st = new({"conflict": {"mode": "peace"}})
        st.buildings[self.v] = Building(0, C)
        sid = unit(st, 0, self.v)
        with self.assertRaises(RuleError) as cm:
            game.apply(st, 0, {"a": "train_soldier", "settler": sid}, 0)
        self.assertEqual(cm.exception.code, "conflict.peace")

    def test_army_max(self) -> None:
        st = new({"conflict": {"mode": "raid", "army_max": 1}})
        st.buildings[self.v] = Building(0, C)
        unit(st, 0, self.v, soldier=True)
        sid = unit(st, 0, self.v)
        give(st, 0, st.settings.economy.costs.soldier)
        with self.assertRaises(RuleError) as cm:
            game.apply(st, 0, {"a": "train_soldier", "settler": sid}, 0)
        self.assertEqual(cm.exception.code, "conflict.army_max")

    def test_soldiers_do_not_build(self) -> None:
        from engine.rules import settlers
        self.st.settlers[self.sid].soldier = True
        self.assertIsNone(settlers.settler_at_work(self.st, self.sid))

    def test_golden_age_with_ages(self) -> None:
        st = new({"ages": {"enabled": True}})
        st.buildings[self.v] = Building(0, C)
        sid = unit(st, 0, self.v)
        give(st, 0, st.settings.economy.costs.soldier)
        with self.assertRaises(RuleError) as cm:
            game.apply(st, 0, {"a": "train_soldier", "settler": sid}, 0)
        self.assertEqual(cm.exception.code, "conflict.too_early")


class CombatTest(unittest.TestCase):
    def setUp(self) -> None:
        self.st = new()
        b = self.st.board.board
        self.a = b.land_vertices[0]
        self.b = land_neighbour(self.st, self.a)

    def test_soldiers_fight_until_one_falls(self) -> None:
        st = self.st
        mine = unit(st, 0, self.a, soldier=True)
        theirs = unit(st, 1, self.b, soldier=True)
        st.settlers[mine].soldier = True
        game.advance(st, st.now_ms)
        conflict._ensure_tick(st, st.now_ms)
        events = run(st, 1000)
        self.assertIn("combat", [e.k for e in events])
        self.assertEqual(conflict.life(st, f"u{theirs}"), 45)
        cfg = st.settings.conflict
        run(st, cfg.tick_ms * (cfg.soldier_life // cfg.soldier_attack))
        self.assertTrue(theirs not in st.settlers or mine not in st.settlers)

    def test_a_settler_is_struck_down(self) -> None:
        st = self.st
        unit(st, 0, self.a, soldier=True)
        victim = unit(st, 1, self.b)
        conflict._ensure_tick(st, st.now_ms)
        cfg = st.settings.conflict
        events: list = []
        for _ in range(cfg.settler_life // cfg.soldier_attack):
            events += run(st, cfg.tick_ms)
        self.assertNotIn(victim, st.settlers)
        self.assertIn("unit_fell", [e.k for e in events])
        self.assertNotIn(victim, st.players[1].settler_ids)

    def test_attack_up_only_spares_the_weaker(self) -> None:
        st = new({"conflict": {"mode": "raid", "attack_up_only": True}})
        st.players[0].points = 5
        unit(st, 0, self.a, soldier=True)
        victim = unit(st, 1, self.b)
        conflict._ensure_tick(st, st.now_ms)
        run(st, 10_000)
        self.assertIn(victim, st.settlers)


class RaidTest(unittest.TestCase):
    def setUp(self) -> None:
        self.st = new()
        b = self.st.board.board
        self.v = b.land_vertices[0]
        self.n = land_neighbour(self.st, self.v)
        self.edge = next(e for e, w in zip(b.vertex_edges[self.v], b.vertex_neighbors[self.v]) if w == self.n)

    def test_cut_a_road(self) -> None:
        st = self.st
        st.roads[self.edge] = 1
        st.players[1].pieces_left[BuildKind.ROAD] -= 1
        sid = unit(st, 0, self.v, soldier=True)
        events = game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "road", "target": self.edge}, 0)
        self.assertIn("soldier_orders", [e.k for e in events])
        cfg = st.settings.conflict
        out: list = []
        for _ in range(cfg.road_life // cfg.soldier_attack):
            out += run(st, cfg.tick_ms)
        kinds = [e.k for e in out]
        self.assertIn("attack_started", kinds)
        self.assertIn("piece_removed", kinds)
        self.assertNotIn(self.edge, st.roads)

    def test_road_repairs_when_left_alone(self) -> None:
        st = self.st
        st.roads[self.edge] = 1
        sid = unit(st, 0, self.v, soldier=True)
        game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "road", "target": self.edge}, 0)
        run(st, 3000)
        game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "none"}, st.now_ms)
        hurt = conflict.life(st, f"road:{self.edge}")
        self.assertLess(hurt, st.settings.conflict.road_life)
        st.dice_history.append(8)     # a roll goes by with nobody striking
        run(st, 1000)
        st.dice_history.append(6)
        run(st, 1000)
        self.assertEqual(conflict.life(st, f"road:{self.edge}"), st.settings.conflict.road_life)

    def test_plunder(self) -> None:
        st = self.st
        put(st, 1, self.n, S)
        st.players[1].hand[Resource.ORE] = 4
        sid = unit(st, 0, self.v, soldier=True)
        game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "plunder", "target": self.n}, 0)
        out = run(st, st.settings.conflict.plunder_ms + 1000)
        self.assertIn("plundered", [e.k for e in out])
        self.assertEqual(st.players[0].hand[Resource.ORE], 1)
        self.assertEqual(st.players[1].hand[Resource.ORE], 3)

    def test_not_ones_own(self) -> None:
        st = self.st
        st.roads[self.edge] = 0
        sid = unit(st, 0, self.v, soldier=True)
        with self.assertRaises(RuleError) as cm:
            game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "road", "target": self.edge}, 0)
        self.assertEqual(cm.exception.code, "conflict.not_attackable")

    def test_only_soldiers(self) -> None:
        st = self.st
        st.roads[self.edge] = 1
        sid = unit(st, 0, self.v)
        with self.assertRaises(RuleError) as cm:
            game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "road", "target": self.edge}, 0)
        self.assertEqual(cm.exception.code, "conflict.not_soldier")

    def test_codec_round_trip(self) -> None:
        st = self.st
        st.roads[self.edge] = 1
        sid = unit(st, 0, self.v, soldier=True)
        game.apply(st, 0, {"a": "soldier_target", "soldiers": [sid], "kind": "road", "target": self.edge}, 0)
        run(st, 2000)
        again = codec.load(codec.dump(st))
        self.assertEqual(codec.dump(again), codec.dump(st))
        self.assertTrue(again.settlers[sid].soldier)


class RobberTest(unittest.TestCase):
    def test_a_soldier_chases_the_raider(self) -> None:
        st = new()
        b = st.board.board
        h = st.robber_hex
        corner = b.hex_vertices[h][0]
        start = land_neighbour(st, corner, avoid=set(b.hex_vertices[h]))
        sid = unit(st, 0, start, soldier=True)
        events = game.apply(st, 0, {"a": "move_settler", "settler": sid, "to_vertex": corner}, 0)
        events += run(st, 10_000)
        moved = [e for e in events if e.k == "robber_moved"]
        self.assertTrue(moved)
        self.assertNotEqual(st.robber_hex, h)


if __name__ == "__main__":
    unittest.main()
