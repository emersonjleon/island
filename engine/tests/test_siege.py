"""War variation (WP49): sieges, the Wall, truce, protected buildings, arrows, defence from inside."""
from __future__ import annotations

import unittest
from typing import Any

from engine import codec, game
from engine.errors import RuleError
from engine.rules import conflict
from engine.settings import load_preset
from engine.settings.enums import BuildKind, ConflictMode, Resource
from engine.state import GameState
from engine.tests.fixtures import make_seats, make_settings, standard_board
from engine.tests.test_conflict import give, land_neighbour, put, unit

WAR = {"settlers": {"leave_after_setup": False}, "conflict": {"mode": "war"}}
S, C, M = BuildKind.SETTLEMENT, BuildKind.CITY, BuildKind.MEGACITY


def new(extra: dict[str, Any] | None = None) -> GameState:
    over: dict[str, Any] = {"settlers": WAR["settlers"], "conflict": {**WAR["conflict"], **(extra or {})}}
    st, _ = game.new_game(make_settings(over, implemented_stage=3), make_seats(3), 3, board=standard_board())
    st.phase = "running"
    for p in st.players:
        p.setup_done = True
        for r in Resource:
            st.bank[r] += p.hand[r]
            p.hand[r] = 0
    return st


def run(st: GameState, ms: int) -> list:
    return game.advance(st, st.now_ms + ms)


def siege(st: GameState, soldiers: list[int], v: int) -> list:
    return game.apply(st, 0, {"a": "soldier_target", "soldiers": soldiers, "kind": "siege", "target": v}, st.now_ms)


class SiegeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.st = new()
        b = self.st.board.board
        self.v = b.land_vertices[0]
        self.n = land_neighbour(self.st, self.v)
        far = [w for w in b.land_vertices if w not in b.vertex_neighbors[self.n] and w not in (self.n, self.v)]
        self.spare = far[-3:]           # other buildings of the defender, far away

    def defender(self, kind: BuildKind, others: int = 2) -> None:
        put(self.st, 1, self.n, kind)
        for w in self.spare[:others]:
            put(self.st, 1, w, S)

    def ticks(self, life: int, blow: int, soldiers: int = 1) -> int:
        return -(-life // (blow * soldiers)) * self.st.settings.conflict.tick_ms

    def test_a_settlement_is_destroyed(self) -> None:
        st = self.st
        self.defender(S)
        sid = unit(st, 0, self.v, soldier=True)
        events = siege(st, [sid], self.n)
        warn = [e for e in events if e.k == "attack_warning"]
        self.assertEqual((warn[0].seat, warn[0].kind, warn[0].target), (1, "siege", self.n))
        cfg = st.settings.conflict
        out = run(st, self.ticks(cfg.settlement_life, cfg.soldier_attack))
        removed = [e for e in out if e.k == "piece_removed"]
        self.assertEqual(removed[0].reason, "siege")
        self.assertNotIn(self.n, st.buildings)
        self.assertIn("attack_started", [e.k for e in out])

    def test_a_city_falls_a_level_with_a_truce(self) -> None:
        st = self.st
        self.defender(C)
        sid = unit(st, 0, self.v, soldier=True)
        siege(st, [sid], self.n)
        cfg = st.settings.conflict
        run(st, self.ticks(cfg.city_life, cfg.soldier_attack))
        self.assertEqual(st.buildings[self.n].kind, S)
        self.assertEqual(conflict.life(st, f"bld:{self.n}"), cfg.settlement_life)
        self.assertIsNotNone(conflict.in_truce(st, self.n, st.now_ms))
        with self.assertRaises(RuleError) as cm:
            siege(st, [sid], self.n)
        self.assertEqual(cm.exception.code, "conflict.truce")
        run(st, cfg.truce_ms)
        siege(st, [sid], self.n)

    def test_the_last_buildings_are_protected(self) -> None:
        st = self.st
        self.defender(S, others=1)
        sid = unit(st, 0, self.v, soldier=True)
        with self.assertRaises(RuleError) as cm:
            siege(st, [sid], self.n)
        self.assertEqual(cm.exception.code, "conflict.protected")

    def test_a_protected_city_still_falls_to_a_settlement(self) -> None:
        st = self.st
        self.defender(C, others=1)
        sid = unit(st, 0, self.v, soldier=True)
        siege(st, [sid], self.n)
        cfg = st.settings.conflict
        run(st, self.ticks(cfg.city_life, cfg.soldier_attack))
        self.assertEqual(st.buildings[self.n].kind, S)
        self.assertTrue(conflict.protected(st, self.n))

    def test_no_siege_in_raid(self) -> None:
        st = new()
        st.settings = st.settings.model_copy(update={"conflict": st.settings.conflict.model_copy(
            update={"mode": ConflictMode.RAID})})
        put(st, 1, self.n, S)
        sid = unit(st, 0, self.v, soldier=True)
        with self.assertRaises(RuleError) as cm:
            siege(st, [sid], self.n)
        self.assertEqual(cm.exception.code, "conflict.no_siege")

    def test_codec_round_trip(self) -> None:
        st = self.st
        self.defender(C)
        sid = unit(st, 0, self.v, soldier=True)
        siege(st, [sid], self.n)
        run(st, 3000)
        again = codec.load(codec.dump(st))
        self.assertEqual(codec.dump(again), codec.dump(st))


class WallTest(unittest.TestCase):
    def setUp(self) -> None:
        self.st = new()
        b = self.st.board.board
        self.v = b.land_vertices[0]
        self.n = land_neighbour(self.st, self.v)
        far = [w for w in b.land_vertices if w not in b.vertex_neighbors[self.n] and w not in (self.n, self.v)]
        put(self.st, 1, self.n, C)
        for w in far[-2:]:
            put(self.st, 1, w, S)

    def wall(self) -> list:
        give(self.st, 1, self.st.settings.economy.costs.wall)
        return game.apply(self.st, 1, {"a": "build_wall", "vertex": self.n}, self.st.now_ms)

    def test_a_wall_adds_life_and_armour(self) -> None:
        st = self.st
        events = self.wall()
        self.assertIn("wall_built", [e.k for e in events])
        self.assertEqual(sum(st.players[1].hand.values()), 0)
        cfg = st.settings.conflict
        self.assertEqual(conflict.life(st, f"bld:{self.n}"), cfg.city_life + cfg.wall_life)
        sid = unit(st, 0, self.v, soldier=True)
        siege(st, [sid], self.n)
        run(st, cfg.tick_ms)
        blow = cfg.soldier_attack - cfg.wall_armour
        self.assertEqual(conflict.life(st, f"bld:{self.n}"), cfg.city_life + cfg.wall_life - blow)

    def test_the_wall_falls_with_the_level(self) -> None:
        st = self.st
        self.wall()
        sid = unit(st, 0, self.v, soldier=True)
        siege(st, [sid], self.n)
        cfg = st.settings.conflict
        out = run(st, -(-(cfg.city_life + cfg.wall_life) // (cfg.soldier_attack - cfg.wall_armour)) * cfg.tick_ms)
        self.assertEqual(st.buildings[self.n].kind, S)
        self.assertFalse(conflict.has_wall(st, self.n))
        self.assertIn(False, [e.built for e in out if e.k == "wall_built"])

    def test_wall_rules(self) -> None:
        st = self.st
        with self.assertRaises(RuleError) as cm:
            game.apply(st, 0, {"a": "build_wall", "vertex": self.n}, 0)
        self.assertEqual(cm.exception.code, "conflict.not_your_building")
        with self.assertRaises(RuleError) as cm:
            game.apply(st, 1, {"a": "build_wall", "vertex": self.n}, 0)
        self.assertEqual(cm.exception.code, "conflict.wall_cannot_afford")
        self.wall()
        with self.assertRaises(RuleError) as cm:
            self.wall()
        self.assertEqual(cm.exception.code, "conflict.has_wall")


class DefenceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.st = new()
        b = self.st.board.board
        self.v = b.land_vertices[0]
        self.n = land_neighbour(self.st, self.v)

    def test_a_megacity_shoots_arrows(self) -> None:
        st = self.st
        put(st, 1, self.n, M)
        sid = unit(st, 0, self.v, soldier=True)
        conflict._ensure_tick(st, st.now_ms)        # the combat clock starts
        out = run(st, st.settings.conflict.tick_ms)
        combat = [e for e in out if e.k == "combat"]
        self.assertEqual(combat[0].arrows, {sid: self.n})
        cfg = st.settings.conflict
        self.assertEqual(conflict.life(st, f"u{sid}"), cfg.soldier_life - cfg.arrow_damage)

    def test_sheltered_soldiers_strike_from_inside(self) -> None:
        st = self.st
        put(st, 1, self.n, C)
        inside = unit(st, 1, self.n, soldier=True)
        st.settlers[inside].sheltered = True
        sid = unit(st, 0, self.v, soldier=True)
        conflict._ensure_tick(st, st.now_ms)
        run(st, st.settings.conflict.tick_ms)
        cfg = st.settings.conflict
        self.assertEqual(conflict.life(st, f"u{sid}"), cfg.soldier_life - cfg.soldier_attack)
        self.assertEqual(conflict.life(st, f"u{inside}"), cfg.soldier_life)

    def test_no_defence_when_turned_off(self) -> None:
        st = new({"shelter_defence": False})
        put(st, 1, self.n, C)
        inside = unit(st, 1, self.n, soldier=True)
        st.settlers[inside].sheltered = True
        sid = unit(st, 0, self.v, soldier=True)
        conflict._ensure_tick(st, st.now_ms)
        run(st, st.settings.conflict.tick_ms)
        self.assertEqual(conflict.life(st, f"u{sid}"), st.settings.conflict.soldier_life)


class PresetTest(unittest.TestCase):
    def test_combat_preset(self) -> None:
        s = load_preset("combat")
        self.assertIs(s.conflict.mode, ConflictMode.WAR)
        self.assertFalse(s.settlers.leave_after_setup)
        self.assertTrue(s.ages.enabled)
        default = load_preset("ages_settlers")
        self.assertLess(s.ages.age3.time_ms, default.ages.age3.time_ms)
        self.assertLess(s.ages.age3.requires.cities, default.ages.age3.requires.cities)
        self.assertGreaterEqual(s.victory.target, 20)

    def test_combat_variants(self) -> None:
        base = load_preset("combat")
        self.assertEqual(load_preset("combat_sea").conflict.attack_age, 2)
        self.assertEqual(base.conflict.attack_age, 3)
        self.assertIs(load_preset("combat_raid").conflict.mode, ConflictMode.RAID)
        quick = load_preset("combat_quick")
        self.assertLess(quick.ages.age3.cost[Resource.FISH], base.ages.age3.cost[Resource.FISH])
        self.assertEqual(quick.ages.age2.requires.cities, 0)
        for name in ("combat_sea", "combat_quick", "combat_raid"):
            self.assertGreaterEqual(load_preset(name).victory.target, 20)


if __name__ == "__main__":
    unittest.main()
