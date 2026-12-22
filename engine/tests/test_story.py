"""Story mode: the mission files, the objectives, and every mission can be won."""
from __future__ import annotations

import copy
import unittest

from engine import codec, game
from engine.errors import RuleError
from engine.events import GameOver, MissionProgress
from engine.rules import mission as rules, victory
from engine.settings.enums import Resource, Terrain
from engine.story import available_missions, build_mission, load_mission
from engine.tests.fixtures import make_seats, make_settings
from engine.tests.story_pilot import play, seats_for
from engine.views import project_state

MAP = ["    F05 H09", "  P08 G06 M10", "~04 F11 D--"]


def small(**changes):  # type: ignore[no-untyped-def]
    data = {
        "seed": 7, "map": MAP, "places": {"hill": [[0, 1]], "tip": [[0, 0, "NW"]]}, "landing": [[1, 0, "SW"]],
        "settings": {"robber": {"enabled": False}, "victory": {"target": 40}},
        "objectives": [{"id": "walk", "kind": "reach", "place": "tip"}, {"id": "cards", "kind": "collect", "count": 2}],
        "star_ms": [60000, 120000],
    }
    return build_mission("c9m1", {**data, **changes})


def begin(mission):  # type: ignore[no-untyped-def]
    state, events = game.new_game(mission.settings, seats_for(mission), mission.seed, mission=mission)
    game.apply(state, 0, {"a": "resume"}, 0)
    return state, events


class MissionFileTest(unittest.TestCase):
    def test_every_mission_loads(self) -> None:
        ids = available_missions()
        self.assertEqual(ids, [f"c1m{n}" for n in range(1, 8)])
        for mid in ids:
            with self.subTest(mid):
                m = load_mission(mid)
                self.assertEqual((m.chapter, m.number), (1, int(mid[-1])))
                self.assertFalse(m.settings.settlers.leave_after_setup, "settlers always stay in the story")
                board = m.board.board
                self.assertEqual(len(m.landing), m.settings.settlers.start_count)
                self.assertTrue(all(board.land_vertex(v) for v in m.landing))
                self.assertEqual(len({o["id"] for o in m.objectives}), len(m.objectives))
                self.assertLess(m.star_ms[0], m.star_ms[1])
                self.assertEqual(m.settings.robber.enabled, m.board.robber_start is not None)
                for o in m.objectives:
                    self.assertIn(o["kind"], rules.KINDS)
                    self.assertTrue(all(board.land_vertex(v) for v in o.get("at", [])))
                    self.assertTrue(o["kind"] not in ("reach", "settle") or o["at"])
                limit = m.settings.victory.time_limit_ms
                self.assertTrue(limit is None or limit > m.star_ms[1])

    def test_unknown_missions(self) -> None:
        for bad in ("c1m9", "c4m1", "../c1m1", ""):
            self.assertRaises(KeyError, load_mission, bad)

    def test_map(self) -> None:
        m = small(harbors=[{"at": [0, 0, "NW"], "resource": "lumber"}, {"at": [1, 2, "E"], "resource": None}])
        board = m.board.board
        self.assertEqual(board.land_hex_count, 7)
        at = {h: (m.board.terrain[i], m.board.token[i]) for h, i in board.hex_id.items()}
        self.assertEqual(at[(1, 0)], (Terrain.FOREST, 5))
        self.assertEqual(at[(0, 1)], (Terrain.PASTURE, 8))
        self.assertEqual(at[(1, 2)], (Terrain.DESERT, None))
        self.assertEqual(m.board.fishing, {board.hex_id[(-1, 2)]})
        self.assertEqual([h.ratio for h in m.board.harbors], [2, 3])
        # neighbouring tiles of the drawing are neighbours on the island
        shared = set(board.hex_vertices[board.hex_id[(1, 0)]]) & set(board.hex_vertices[board.hex_id[(0, 1)]])
        self.assertEqual(len(shared), 2)

    def test_map_off_the_grid(self) -> None:
        self.assertRaises(ValueError, small, map=["F05 H09", "F05 H09"])


class ObjectiveTest(unittest.TestCase):
    def test_starts_paused_where_the_mission_says(self) -> None:
        m = small()
        state, events = game.new_game(m.settings, seats_for(m), m.seed, mission=m)
        self.assertEqual([s.vertex for s in state.settlers.values()], list(m.landing))
        self.assertTrue(any(isinstance(e, MissionProgress) for e in events))
        with self.assertRaises(RuleError):
            game.apply(state, 0, {"a": "move_settler", "settler": 1, "to_vertex": m.objectives[0]["at"][0]}, 0)

    def test_ordered_objectives(self) -> None:
        m = small()
        state, _ = begin(m)
        view = project_state(state, 0)["mission"]
        self.assertEqual([o["active"] for o in view["objectives"]], [True, False])
        game.apply(state, 0, {"a": "move_settler", "settler": 1, "to_vertex": m.objectives[0]["at"][0]}, 0)
        events = game.advance(state, 60_000)
        self.assertEqual(sum(isinstance(e, MissionProgress) for e in events), 1)
        view = project_state(state, None)["mission"]
        self.assertEqual([(o["done"], o["active"]) for o in view["objectives"]], [(True, False), (False, True)])
        self.assertEqual(state.phase == "finished", False)

    def test_unordered_objectives_stay_done(self) -> None:
        state, _ = begin(small(ordered=False, objectives=[
            {"id": "hand", "kind": "hold", "resources": {"ore": 2}}, {"id": "cards", "kind": "collect", "count": 9}]))
        state.player(0).hand[Resource.ORE] = 2
        rules.update(state, 1)
        state.player(0).hand[Resource.ORE] = 0
        rules.update(state, 2)
        self.assertEqual(state.ext["mission"]["done"], [True, False])

    def test_trades_count(self) -> None:
        state, _ = begin(small(ordered=False, objectives=[
            {"id": "trade", "kind": "trade", "count": 1}, {"id": "cards", "kind": "collect", "count": 9}]))
        p = state.player(0)
        p.hand[Resource.LUMBER] = 4
        game.apply(state, 0, {"a": "bank_trade", "give": {"lumber": 4}, "get": {"ore": 1}}, 0)
        self.assertEqual(state.ext["mission"]["done"], [True, False])

    def test_time_up_loses_even_when_leading(self) -> None:
        state, _ = begin(small(settings={"victory": {"time_limit_ms": 60000}, "robber": {"enabled": False}}))
        events = game.advance(state, 60_000)
        self.assertEqual((state.phase, state.winner), ("finished", None))
        self.assertEqual(project_state(state, 0)["mission"]["result"], rules.LOST)
        over = [e for e in events if isinstance(e, GameOver)]
        self.assertEqual([(e.winner, e.reason) for e in over], [(None, "time")])

    def test_resigning_loses(self) -> None:
        state, _ = begin(small())
        game.apply(state, 0, {"a": "resign"}, 0)
        self.assertEqual((state.phase, state.winner, state.ext["mission"]["result"]), ("finished", None, rules.LOST))

    def test_stars_by_time(self) -> None:
        for at, stars in ((60_000, 3), (60_001, 2), (120_001, 1)):
            state, _ = begin(small())
            state.ext["mission"]["done"] = [True, True]
            state.now_ms = at
            rules.update(state, at)
            self.assertEqual((state.winner, state.ext["mission"]["stars"]), (0, stars))
            self.assertEqual(victory.end_reason(state), "mission")

    def test_rival_reaching_the_target_loses(self) -> None:
        state, _ = begin(load_mission("c1m7"))
        victory.finish(state, 1, 10)
        rules.update(state, 10)
        self.assertEqual((state.winner, state.ext["mission"]["result"]), (1, rules.LOST))

    def test_other_games_have_no_mission(self) -> None:
        state, _ = game.new_game(make_settings(), make_seats(2), 1)
        self.assertEqual(project_state(state, 0)["mission"], {})
        self.assertRaises(RuleError, game.new_game, make_settings(), make_seats(1), 1)


class WinnableTest(unittest.TestCase):
    """A bot of medium level that follows the objectives wins every mission in time."""

    def test_every_mission_can_be_won(self) -> None:
        for mid in available_missions():
            m = load_mission(mid)
            for seed in (1, 2, 3):
                with self.subTest(mission=mid, seed=seed):
                    r = play(m, seed, max_ms=m.star_ms[1] * 2)
                    self.assertEqual(r.state.ext["mission"]["result"], rules.WON)
                    self.assertEqual(r.state.winner, 0)
                    self.assertGreaterEqual(r.state.ext["mission"]["stars"], 2)

    def test_replay_and_snapshot(self) -> None:
        m = load_mission("c1m1")
        r = play(m)
        state, _ = begin(m)
        for i, rec in enumerate(r.log):
            game.advance(state, rec.at)
            game.apply(state, rec.seat, copy.deepcopy(rec.payload), rec.at)
            if i == len(r.log) // 2:
                state = codec.load(codec.dump(state))
        game.advance(state, r.state.now_ms)
        self.assertEqual(codec.dump(state), codec.dump(r.state))


if __name__ == "__main__":
    unittest.main()
