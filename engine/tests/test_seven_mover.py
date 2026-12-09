"""A player places the robber on a 7 (stage 3, ``robber.move_on_seven = player``).

Fixture board (see test_robber): the robber starts on the desert, hex 9; vertex 16 touches
the land hex 0, vertex 47 touches hexes 8, 9 and 13.
"""
from __future__ import annotations

import unittest

from engine import codec, game, views
from engine.errors import RuleError
from engine.events import DiceRolled, Hand, RobberChoice, RobberMoved, RobberPlaced, RobberStole
from engine.rules import seven_mover
from engine.sim.bots import make_bot
from engine.sim.runner import Simulation
from engine.tests.fixtures import make_seats, make_settings, standard_board
from engine.tests.test_dice import INTERVAL, make_state, of_kind, place, set_hand, totals

PLAYER = {"move_on_seven": "player", "stay_pct": 0}
SEVEN = [3, 4]
WAIT = 20000


def state_with(n: int = 3, rolls: list[list[int]] | None = None, **robber: object):
    return make_state(n=n, overrides={"robber": {**PLAYER, **robber}}, rolls=rolls or [SEVEN])


class SevenMoverTest(unittest.TestCase):
    def test_the_player_with_fewest_points_chooses(self) -> None:
        s = state_with()
        s.players[0].points, s.players[1].points, s.players[2].points = 3, 1, 2
        set_hand(s, 0, lumber=10)
        set_hand(s, 1, lumber=1)
        set_hand(s, 2, lumber=1)
        events = game.advance(s, INTERVAL)
        self.assertEqual([type(e) for e in events][:4], [DiceRolled, RobberStole, Hand, RobberChoice])
        choice = of_kind(events, RobberChoice)[0]
        self.assertEqual((choice.seat, choice.until), (1, INTERVAL + WAIT))
        self.assertEqual(s.robber_hex, 9)
        self.assertEqual(views.project_state(s, 0)["robber_choice"], {"seat": 1, "until": INTERVAL + WAIT})

    def test_placing_the_robber_steals_from_a_neighbour(self) -> None:
        s = state_with(rolls=[SEVEN, [1, 1]])
        s.players[0].points = 2
        place(s, 2, 16)
        set_hand(s, 2, ore=3)
        game.advance(s, INTERVAL)
        before = totals(s)
        events = game.apply(s, 1, {"a": "move_robber", "hex": 0}, INTERVAL + 100)
        self.assertEqual([type(e) for e in events], [RobberPlaced, RobberMoved, Hand, Hand])
        placed = events[0]
        self.assertEqual((placed.seat, placed.victim, placed.stolen), (1, 2, 1))
        self.assertEqual(s.robber_hex, 0)
        self.assertEqual(s.players[2].hand_count, 2)
        self.assertEqual(s.players[1].hand["ore"], 1)
        self.assertEqual(totals(s), before)
        self.assertIsNone(seven_mover.pending(s))
        self.assertEqual(views.project_state(s, 0)["robber_choice"], {})

    def test_rejects(self) -> None:
        s = state_with()
        s.players[0].points = 2
        game.advance(s, INTERVAL)
        now = INTERVAL + 100

        def code(seat: int, **cmd: object) -> str:
            with self.assertRaises(RuleError) as ctx:
                game.apply(s, seat, {"a": "move_robber", **cmd}, now)
            return ctx.exception.code

        self.assertEqual(code(0, hex=0), "robber.no_choice")
        self.assertEqual(code(1, hex=9), "robber.bad_hex")
        self.assertEqual(code(1, hex=20), "robber.bad_hex")           # plain sea
        place(s, 0, 47)
        place(s, 2, 16)
        set_hand(s, 0, wool=1)
        set_hand(s, 2, wool=1)
        self.assertEqual(code(1, hex=8, victim=2), "robber.bad_victim")
        game.apply(s, 1, {"a": "move_robber", "hex": 8}, now)        # only seat 0 is beside hex 8
        self.assertEqual(code(1, hex=0), "robber.no_choice")

    def test_the_robber_moves_by_itself_when_time_runs_out(self) -> None:
        s = state_with(rolls=[SEVEN, [1, 1]])
        game.advance(s, INTERVAL)
        events = game.advance(s, INTERVAL + WAIT)
        moved = of_kind(events, RobberMoved)
        self.assertEqual(len(moved), 1)
        self.assertNotEqual(moved[0].to_hex, 9)
        self.assertIsNone(seven_mover.pending(s))

    def test_rotation(self) -> None:
        s = state_with(rolls=[SEVEN] * 4, seven_mover="rotation", seven_move_ms=1000)
        seats = []
        for i in range(1, 5):
            events = game.advance(s, i * INTERVAL)
            seats += [e.seat for e in of_kind(events, RobberChoice)]
        self.assertEqual(seats, [0, 1, 2, 0])

    def test_skips_resigned_and_unfinished_players(self) -> None:
        s = state_with(seven_mover="random")
        s.players[0].resigned_at = 1
        s.players[1].setup_done = False
        events = game.advance(s, INTERVAL)
        self.assertEqual(of_kind(events, RobberChoice)[0].seat, 2)

    def test_after_move_robs_the_neighbours_of_the_new_hex(self) -> None:
        s = state_with(adjacency_timing="after_move", require_adjacent=True, seven_steal=0)
        s.players[0].points = 2
        place(s, 0, 47)
        place(s, 2, 16)
        set_hand(s, 0, lumber=10)
        set_hand(s, 2, lumber=10)
        events = game.advance(s, INTERVAL)
        self.assertEqual(of_kind(events, RobberStole), [])
        events = game.apply(s, 1, {"a": "move_robber", "hex": 0}, INTERVAL + 100)
        self.assertEqual(events[0].victim, None)
        self.assertEqual([e.seat for e in of_kind(events, RobberStole)], [2])

    def test_a_new_seven_ends_the_open_choice(self) -> None:
        s = state_with(rolls=[SEVEN, SEVEN], seven_move_ms=3_600_000)
        game.advance(s, INTERVAL)
        events = game.advance(s, 2 * INTERVAL)
        self.assertEqual([type(e) for e in events], [DiceRolled, RobberMoved, RobberChoice])

    def test_codec_round_trip_with_an_open_choice(self) -> None:
        s = state_with()
        game.advance(s, INTERVAL)
        back = codec.load(codec.dump(s))
        self.assertEqual(seven_mover.pending(back), seven_mover.pending(s))

    def test_bots_place_the_robber(self) -> None:
        settings = make_settings({"robber": PLAYER, "victory": {"target": 6}})
        seen: list = []
        sim = Simulation(settings, make_seats(3), 5, [make_bot("greedy", i, 5 + i) for i in range(3)],
                         board=standard_board(), on_events=seen.extend)
        while not sim.state.finished:
            sim.step()
        self.assertTrue(of_kind(seen, RobberChoice))
        self.assertTrue(of_kind(seen, RobberPlaced))


if __name__ == "__main__":
    unittest.main()
