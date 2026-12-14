"""The game creator's pause (stage 3, ``clock.host_pause``)."""
from __future__ import annotations

import unittest
from dataclasses import replace

from engine import codec, game, views
from engine.errors import RuleError
from engine.events import GamePaused, GameResumed
from engine.rules import pause
from engine.state import GameState
from engine.tests.fixtures import make_seats, make_settings, standard_board


def state(people: int = 3, overrides: dict | None = None) -> GameState:
    seats = [replace(s, host=s.seat == 0, user_id=s.user_id if s.seat < people else None) for s in make_seats(3)]
    s, _ = game.new_game(make_settings(overrides or {}), seats, seed=1, board=standard_board())
    return s


class PauseTest(unittest.TestCase):
    def code(self, s: GameState, seat: int, intent: dict, now: int = 100) -> str:
        with self.assertRaises(RuleError) as cm:
            game.apply(s, seat, intent, now)
        return cm.exception.code

    def test_the_creator_pauses_and_resumes(self) -> None:
        s = state()
        events = game.apply(s, 0, {"a": "pause"}, 100)
        self.assertEqual(events, [GamePaused(at=100, seat=0, limit_ms=120000)])
        self.assertTrue(pause.paused(s))
        self.assertEqual(views.project_state(s, 1)["pause"],
                         {"paused": True, "by": 0, "at": 100, "limit_ms": 120000, "host": 0})
        self.assertEqual(self.code(s, 1, {"a": "move_settler", "settler": 0, "to_vertex": 1}), "game.paused")
        self.assertEqual(self.code(s, 0, {"a": "pause"}), "pause.already")
        events = game.apply(s, 0, {"a": "resume"}, 100)
        self.assertEqual(events, [GameResumed(at=100, seat=0, reason="host")])
        self.assertFalse(pause.paused(s))

    def test_only_the_creator(self) -> None:
        s = state()
        self.assertEqual(self.code(s, 1, {"a": "pause"}), "pause.not_host")
        self.assertEqual(self.code(s, 0, {"a": "resume"}), "pause.not_paused")
        self.assertEqual(self.code(state(overrides={"clock": {"host_pause": False}}), 0, {"a": "pause"}),
                         "pause.disabled")

    def test_no_limit_against_computer_players_only(self) -> None:
        s = state(people=1)
        self.assertIsNone(game.apply(s, 0, {"a": "pause"}, 100)[0].limit_ms)

    def test_the_host_ends_a_long_pause(self) -> None:
        s = state()
        game.apply(s, 0, {"a": "pause"}, 100)
        self.assertEqual(game.apply(s, 0, {"a": "resume", "auto": True}, 100)[0].reason, "time")

    def test_the_pause_ends_when_its_creator_leaves(self) -> None:
        s = state()
        game.apply(s, 0, {"a": "pause"}, 100)
        events = game.apply(s, 0, {"a": "resign"}, 100)
        self.assertEqual([e for e in events if isinstance(e, GameResumed)][0].reason, "left")
        self.assertFalse(pause.paused(s))

    def test_codec_keeps_the_host_and_the_pause(self) -> None:
        s = state()
        game.apply(s, 0, {"a": "pause"}, 100)
        back = codec.load(codec.dump(s))
        self.assertTrue(back.players[0].info.host)
        self.assertTrue(pause.paused(back))


if __name__ == "__main__":
    unittest.main()
